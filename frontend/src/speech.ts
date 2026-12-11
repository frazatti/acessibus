import { fromMarkdown } from 'mdast-util-from-markdown';

interface Node {
  type: string;
  value?: string;
  alt?: string | null;
  url?: string;
  children?: Node[];
}

const blocks = new Set(['root', 'list', 'listItem', 'blockquote']);

function read(node: Node): string {
  if (node.type === 'html' || node.type === 'definition') return '';
  if (node.type === 'image') return node.alt ?? '';
  if (node.value !== undefined) return node.value;
  return node.children?.map(read).filter(Boolean).join(blocks.has(node.type) ? '\n' : '') ?? '';
}

export function speechText(markdown: string) {
  return parseReply(markdown).text;
}

export function parseReply(markdown: string) {
  const document = fromMarkdown(markdown);
  const links = new Map<string, string>();
  function visit(node: Node) {
    if (node.type === 'link' && node.url && /^https?:\/\//i.test(node.url)) {
      links.set(node.url, read(node) || node.url);
    }
    node.children?.forEach(visit);
  }
  visit(document);
  const text = read(document)
    .replace(/(^|[ \t]+)\(([^()\n]+)\)(?=\.(?:\s|$))/gm, (_, space, aside) =>
      space ? ', ' + aside.trim() : aside.trim(),
    ).trim();
  return { text, links: [...links].map(([url, label]) => ({ url, label })) };
}
