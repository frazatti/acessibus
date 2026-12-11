import test from 'node:test';
import assert from 'node:assert/strict';
import { parseReply, speechText } from '../src/speech.ts';

test('remove marcadores Markdown preservando o texto falado da resposta', () => {
  const reply = '## Viagem\n\n- Pegue a **linha 10**\n- Desça no [terminal](/terminal).';
  assert.equal(speechText(reply), 'Viagem\nPegue a linha 10\nDesça no terminal.');
});

test('preserva links navegáveis fora do anúncio automático', () => {
  assert.deepEqual(parseReply('Abra [a rota](https://example.org/) ou [esta ação](javascript:alert%281%29).'), {
    text: 'Abra a rota ou esta ação.',
    links: [{ url: 'https://example.org/', label: 'a rota' }],
  });
});

test('mantém pontuação e conteúdo relevante', () => {
  assert.equal(speechText('Horário: **10h15** (aproximado).'), 'Horário: 10h15, aproximado.');
});
