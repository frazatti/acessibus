import type { Element, ElementContent, Root } from 'hast';

const speechContainers = new Set(['p', 'li', 'a', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6']);
const inlineFormatting = new Set(['strong', 'em', 'del', 'code']);

export function normalizeSpeechText(text: string) {
  return text.replace(/(^|[ \t]+)\(([^()\n]+)\)(?=\.(?:\s|$))/gm, (_, space, aside) =>
    space ? `, ${aside.trim()}` : aside.trim(),
  );
}

function inlineText(node: ElementContent): string | undefined {
  if (node.type === 'text') return node.value;
  if (node.type !== 'element' || !inlineFormatting.has(node.tagName)) return undefined;

  const parts = node.children.map(inlineText);
  return parts.includes(undefined) ? undefined : parts.join('');
}

function applyReadingBox(element: Element) {
  if (element.tagName === 'a') return false;

  const content = element.children.filter(child => child.type !== 'text' || child.value.trim());
  const paragraph = element.tagName === 'li' && content.length === 1 &&
    content[0].type === 'element' && content[0].tagName === 'p' ? content[0] : undefined;
  const parts = (paragraph?.children ?? element.children).map(inlineText);
  const label = parts.join('').trim();
  if (!label || parts.includes(undefined)) return false;

  element.properties.className = ['markdown-speech-block'];
  element.properties.tabIndex = -1;
  element.properties.ariaLabel = normalizeSpeechText(label);
  if (element.tagName === 'p') element.properties.role = 'group';

  if (paragraph) {
    paragraph.properties.ariaHidden = 'true';
  } else {
    element.children = [{
      type: 'element',
      tagName: 'span',
      properties: { ariaHidden: 'true' },
      children: element.children,
    }];
  }
  return true;
}

function mergeFormattedText(element: Element) {
  const children: ElementContent[] = [];
  let run: ElementContent[] = [];
  let runText = '';

  function flushRun() {
    const speechText = normalizeSpeechText(runText);
    if ((speechText !== runText || run.some(node => node.type === 'element')) && runText.trim()) {
      children.push({
        type: 'element',
        tagName: 'span',
        properties: { className: ['markdown-speech'] },
        children: [
          { type: 'element', tagName: 'span', properties: { ariaHidden: 'true' }, children: run },
          {
            type: 'element',
            tagName: 'span',
            properties: { className: ['sr-only'] },
            children: [{ type: 'text', value: speechText }],
          },
        ],
      });
    } else {
      children.push(...run);
    }
    run = [];
    runText = '';
  }

  for (const child of element.children) {
    const text = inlineText(child);
    if (text === undefined) {
      flushRun();
      children.push(child);
    } else {
      run.push(child);
      runText += text;
    }
  }
  flushRun();
  element.children = children;
}

export function markdownSpeech() {
  function visit(node: Root | Element) {
    const canMergeText = node.type === 'element' && speechContainers.has(node.tagName);
    if (canMergeText && applyReadingBox(node)) return;
    for (const child of node.children) {
      if (child.type === 'element') visit(child);
    }
    if (canMergeText) mergeFormattedText(node);
  }

  return visit;
}
