// Mantém a versão sincronizada em todos os lugares e exige atualização no CHANGELOG.md (AGENTS.md §6).
// Sem dependências externas.
//   node tools/version.mjs --check            verifica se todos os arquivos concordam (exit 1 se não)
//   node tools/version.mjs patch              1.0.0 → 1.0.1 (correções, ajustes, docs, manutenção)
//   node tools/version.mjs minor              1.0.0 → 1.1.0 (features relevantes)
//   node tools/version.mjs major              apenas quando o time pedir (ou X.Y.Z direto)
//   node tools/version.mjs --install-hook     ativa .githooks/pre-commit no repositório local
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const V = '(\\d+\\.\\d+\\.\\d+)';

const PLACES = [
  ['prototipo-front/package.json', `^(\\s*"version":\\s*")${V}(")`, 'm'],
  ['prototipo-front/package-lock.json', `^( {2}"version":\\s*")${V}(")`, 'm'],
  ['prototipo-front/package-lock.json', `(\\n {4}"":\\s*\\{\\s*"name":\\s*"[^"]*",\\s*"version":\\s*")${V}(")`, ''],
];

const fail = msg => { console.error(`✘ ${msg}`); process.exit(1); };
const file = rel => path.join(ROOT, rel);
const read = rel => fs.readFileSync(file(rel), 'utf8');
const git = (...args) => execFileSync('git', args, {
  cwd: ROOT,
  encoding: 'utf8',
  stdio: ['ignore', 'pipe', 'ignore'],
  maxBuffer: 256 << 20,
});

const versionsIn = get => PLACES.map(([rel, src, flags]) => {
  const all = [...get(rel).matchAll(new RegExp(src, `${flags}g`))];
  if (all.length !== 1) fail(`${rel}: esperado 1 ocorrência da versão, encontradas ${all.length}`);
  return { rel, re: new RegExp(src, flags), version: all[0][2] };
});
const distinct = found => [...new Set(found.map(f => f.version))];
const listing = found => found.map(f => `  ${f.version}  ${f.rel}`).join('\n');
const newer = (a, b) => {
  const x = a.split('.').map(Number);
  const y = b.split('.').map(Number);
  return x[0] - y[0] || x[1] - y[1] || x[2] - y[2];
};
const versionAt = (rev, rel) => {
  try { return JSON.parse(git('show', `${rev}:${rel}`)).version || '0.0.0'; } catch { return null; }
};

const changelogSection = (text, version) => {
  const lines = text.split(/\r?\n/);
  const start = lines.findIndex(l => l.startsWith(`## [${version}]`));
  if (start < 0) return null;
  const end = lines.findIndex((l, i) => i > start && /^## \[/.test(l));
  return lines.slice(start + 1, end < 0 ? undefined : end);
};

const args = process.argv.slice(2);

if (args.includes('--install-hook')) {
  try {
    if (!fs.existsSync(file('.git'))) throw new Error('not a git checkout');
    git('config', 'core.hooksPath', '.githooks');
    try { fs.chmodSync(file('.githooks/pre-commit'), 0o755); } catch { /* Windows */ }
    console.log('✔ git hook ativo: cada commit precisa subir a versão e preencher o CHANGELOG.md (AGENTS.md §6)');
  } catch {
    console.log('git hook não ativado (fora de um checkout git)');
  }
  process.exit(0);
}

if (args.includes('--pre-commit')) {
  const inProgress = ['MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply']
    .some(p => fs.existsSync(path.resolve(ROOT, git('rev-parse', '--git-path', p).trim())));
  const before = versionAt('HEAD', 'prototipo-front/package.json');
  if (inProgress || !before) process.exit(0);

  const staged = rel => git('show', `:${rel}`);
  const problems = [];

  const found = versionsIn(staged);
  const versions = distinct(found);
  if (versions.length !== 1) {
    problems.push(`A versão diverge entre os arquivos staged (faça git add em todos os arquivos alterados):\n${listing(found)}`);
  } else if (newer(versions[0], before) <= 0) {
    problems.push(`A versão continua em ${versions[0]} (último commit: ${before}). Rode: node tools/version.mjs patch (ou minor) e dê git add.`);
    problems.push('Se estiver fazendo --amend de um commit que já subiu a versão: git commit --amend --no-verify');
  } else {
    const body = changelogSection(staged('CHANGELOG.md'), versions[0]);
    if (!body) {
      problems.push(`CHANGELOG.md não possui a seção "## [${versions[0]}]" (node tools/version.mjs abre automaticamente).`);
    } else if (!body.some(l => l.trim() && !l.trim().startsWith('#'))) {
      problems.push(`A seção "## [${versions[0]}]" no CHANGELOG.md está vazia: descreva o que foi adicionado, alterado ou corrigido.`);
    }
  }

  if (!problems.length) process.exit(0);
  console.error(`✘ Commit bloqueado (AGENTS.md §6: todo commit sobe a versão e preenche o CHANGELOG.md).\n${problems.join('\n')}`);
  process.exit(1);
}

const level = args.find(a => !a.startsWith('--'));
if (args.includes('--check') || !level) {
  const found = versionsIn(read);
  const v = distinct(found);
  if (v.length === 1) {
    console.log(`✔ versão ${v[0]} consistente em todos os ${found.length} pontos`);
    if (!args.includes('--check')) {
      console.log('Para subir a versão: node tools/version.mjs patch | minor | major | X.Y.Z');
    }
    process.exit(0);
  }
  console.error(`✘ a versão diverge entre os arquivos:\n${listing(found)}`);
  process.exit(1);
}

const found = versionsIn(read);
const versions = distinct(found);
let next;
if (/^\d+\.\d+\.\d+$/.test(level)) {
  next = level;
} else {
  if (versions.length !== 1) {
    fail(`a versão diverge entre os arquivos; passe X.Y.Z diretamente para sincronizar:\n${listing(found)}`);
  }
  const [major, minor, patch] = versions[0].split('.').map(Number);
  next = { patch: `${major}.${minor}.${patch + 1}`, minor: `${major}.${minor + 1}.0`, major: `${major + 1}.0.0` }[level];
  if (!next) fail(`nível desconhecido "${level}": use patch, minor, major ou X.Y.Z`);
}

for (const { rel, re } of found) {
  fs.writeFileSync(file(rel), read(rel).replace(re, `$1${next}$3`));
}
console.log(`✔ versão ${versions.join(' / ')} → ${next} atualizada em:\n${found.map(f => `  ${f.rel}`).join('\n')}`);

const changelog = read('CHANGELOG.md');
const NL = changelog.includes('\r\n') ? '\r\n' : '\n';
const now = new Date();
const today = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(n => String(n).padStart(2, '0')).join('-');
if (!changelog.includes(`## [${next}]`)) {
  const at = changelog.search(/^## \[/m);
  if (at < 0) fail('CHANGELOG.md: nenhuma seção "## [X.Y.Z]" encontrada para inserir acima');
  fs.writeFileSync(file('CHANGELOG.md'), `${changelog.slice(0, at)}## [${next}] - ${today}${NL}${NL}${changelog.slice(at)}`);
  console.log(`Agora preencha o que mudou em "## [${next}] - ${today}" no CHANGELOG.md.`);
} else {
  console.log(`CHANGELOG.md já possui a seção ${next}.`);
}
