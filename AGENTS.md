# AGENTS.md: regras de desenvolvimento do AcessiBus

Regras para **qualquer pessoa ou agente de IA** (Google Antigravity, Claude Code, Codex, Cursor etc.) que mexer neste repositório.

- Este é o arquivo principal de instruções do projeto. Não crie cópias por ferramenta.
- Se uma regra daqui conflitar com o pedido explícito de alguém do time, pergunte antes de seguir.
- Se o time mudar uma regra ou arquitetura, atualize este arquivo no mesmo commit.

---

## 1. O projeto

**AcessiBus** é um assistente de voz em tempo real para autonomia de pessoas com deficiência visual no transporte público, desenvolvido como projeto de extensão universitária na **UNISO (Universidade de Sorocaba)** sob orientação do Prof. Alex Frazatti e validado com a **ASAC**.

## 2. Estrutura do repositório

```text
backend/                Backend FastAPI + Google ADK (Python 3.12) — ATIVO
  acessibus/agent.py    Definição dos agentes (voz/texto) e tools (Maps Routes v2, Places New, Urbes, GPS/bússola)
  modules/db.py         Banco SQLite unificado (WAL em sessions/acessibus.db: users, favorites, sessions, audit, telemetria)
  modules/runner.py     Execução ADK, WebSocket de áudio Live (VAD manual) e telemetria GPS/trajetória
  modules/urbes.py      Consulta com cache em disco (24h horários / 7d itinerários e plataformas) + feriados da Urbes
  modules/admin.py      Autenticação Bearer ADMIN_TOKEN, persistência de env em tempo real, usuários e auditoria
  backoffice/           Interface web estática do Backoffice (/backoffice/)
  main.py               Rotas HTTP/WS, /health, /update-position (embarque + descida sem spam) e /backoffice/
prototipo-front/        Frontend web provisório React 19 + TypeScript + Vite — ATIVO (dist/ servido pelo Nginx em produção)
frontend/               Scaffold do futuro app unificado Expo (React Native + Web: Android APK, iOS e Web)
landing-page/           Landing page institucional
deploy/                 Scripts de auto-update GitOps na VM (auto-update.sh e install-auto-update.sh)
tools/version.mjs       Sincroniza e valida a versão + abre seção no CHANGELOG.md
.githooks/pre-commit    Bloqueia commit sem bump de versão ou sem entrada preenchida no CHANGELOG.md
.github/workflows/      ci.yml (gate único `checks`) e release.yml (tag + GitHub Release na main)
start.ps1 / run-local.bat  Inicialização local leve sem Docker (Windows)
docker-compose.yml      Orquestração de produção (backend + nginx frontend + certbot)
CHANGELOG.md            Histórico de versões (obrigatório a cada commit)
```

---

## 3. Regras de Acessibilidade (CRÍTICO — nunca regredir)

O público-alvo são pessoas **cegas e com baixa visão** usando **TalkBack (Android)** e **VoiceOver (iOS)**.

- `prototipo-front/index.html` deve manter `lang="pt-BR"`.
- **Nunca use gestos de segurar (`onPointerDown`/`onPointerUp`) como único acionamento:** TalkBack intercepta toques longos. Toda ação principal (como o botão de voz) deve funcionar com `onClick` + `aria-pressed` e `aria-label` descritivo.
- **HTML semântico obrigatório:** use `<header>`, `<main>`, `<nav>`, `<button type="button">` (nunca `<div>` clicável). Todo `<svg>` decorativo deve ter `aria-hidden="true" focusable="false"`.
- **Anúncios dinâmicos:** mensagens de status usam `role="status" aria-live="polite"`; histórico de chat usa `role="log"` com prefixo `.sr-only` indicando quem falou; erros usam `role="alert"`.
- **Contraste WCAG AAA:** não use `opacity: 0.5–0.7` em textos legíveis; mantenha bordas nítidas, áreas de toque `>= 48px` e `:focus-visible` de alto contraste.

---

## 4. Regras de Geolocalização, Rotas e Alertas

- **Nunca assuma localização padrão (ex.: São Paulo):** quando o usuário não informar a origem, o agente deve chamar `obterLocalizacaoAtual` e passar `coordenadas_origem` (`"lat,lng"`) direto para `buscarHorarios` (sem converter novamente com `buscarPlaceId`).
- **Rotas:** usar **Routes API v2** (`LESS_WALKING` / `FEWER_TRANSFERS`) com `X-Goog-FieldMask` enxuto (fallback automático para Directions Legacy) e cruzar automaticamente com a tabela oficial e plataforma/ponto da **Urbes** (`modules/urbes.py`, sempre respeitando o cache em disco para não sobrecarregar o site).
- **Pontos de referência (`_buscar_referencia_proxima`):** raio máximo de `50 m` na localização atual do usuário, `60 m` para marcos gerais e `150 m` apenas para terminais/estações.
- **Alerta de desembarque (`/update-position`):** deve mirar o **`arrival_stop`** do trecho de ônibus (não o destino final a pé) e respeitar a máquina de estágios (`alert_stage` 0 → 1 → 2) para avisar **apenas 1 vez** por faixa, sem spam.
- **Orientação (`orientarDirecaoPonto`):** priorizar `movement_bearing` (trajetória real de deslocamento) quando recente, usando a bússola (`user_heading`) como fallback quando parado.

---

## 5. Backend, Segurança e Deploy

- **Sem monkey patch no ADK:** mantenha `google-adk >= 2.16.0` e `google-genai >= 3.7.0`, que suportam `send_realtime_input` nativamente para `gemini-3.1-flash-live-preview`.
- **Segredos:** nunca versione `.env`, chaves de API ou `users.json`. Variáveis alteradas no Backoffice (`/backoffice/`) ficam em `backend/sessions/runtime_env.json` (gitignored e persistido no volume Docker).
- **CORS:** configurável via `ALLOWED_ORIGINS` em `backend/main.py`.
- **Auto-update na VM:** `deploy/auto-update.sh` (rodando a cada 1 min via `acessibus-update.timer`) só faz `--build` quando `backend/Dockerfile` ou `backend/requirements.txt` mudam, e aguarda chamadas de voz ativas (`/health`) encerrarem antes de reiniciar o backend.
- **Sem arquivos de teste exploratórios soltos** ou logs (`.log`) versionados no repositório.

---

## 6. Git, Versionamento e Changelog

- **Branch de trabalho:** o desenvolvimento acontece em `dev`. A migração do frontend em `frontend/` para React Native com Expo e a preparação do APK Android acontecem em `feat/react-native-android`. Só faça commit ou push quando o time solicitar.
- **Versão (`MAJOR.MINOR.PATCH`) a cada commit:** antes de commitar, suba a versão com:
  - `node tools/version.mjs patch` (correções, ajustes, docs, manutenção — ex.: `1.0.0` → `1.0.1`)
  - `node tools/version.mjs minor` (features relevantes — ex.: `1.0.1` → `1.1.0`)
  - `node tools/version.mjs major` (apenas quando o time pedir)
- **Changelog obrigatório:** o `tools/version.mjs` abre automaticamente `## [X.Y.Z] - YYYY-MM-DD` no topo de [CHANGELOG.md](CHANGELOG.md). Preencha o que foi adicionado, alterado ou corrigido nessa seção antes do commit.
- **Hook de pré-commit (`.githooks/pre-commit`):** ativado com `node tools/version.mjs --install-hook` (ou automaticamente no `npm install` em `prototipo-front/`). Bloqueia commits que não subiram a versão ou deixaram a seção do `CHANGELOG.md` vazia.
- **Commits:** siga Conventional Commits (`feat:`, `fix:`, `a11y:`, `ci:`, `docs:`, `refactor:`, `chore:`).
- **Build do frontend:** sempre que alterar `prototipo-front/src/`, rode `npm run lint` e `npm run build` em `prototipo-front/` para manter `prototipo-front/dist/` atualizado (montado pelo Nginx em produção).

---

## 7. Comandos Úteis

| Ação | Comando |
|---|---|
| Rodar local sem Docker (Windows) | `.\run-local.bat` ou `.\start.ps1` |
| Conferir consistência de versão | `node tools/version.mjs --check` |
| Subir versão e abrir seção no CHANGELOG | `node tools/version.mjs patch` (ou `minor`) |
| Ativar hook de pré-commit | `node tools/version.mjs --install-hook` |
| Lint + build do frontend | `cd prototipo-front && npm run lint && npm run build` |
| Instalar auto-update na VM | `BRANCH=dev sudo -E bash deploy/install-auto-update.sh` |
| Ver logs do auto-update na VM | `journalctl -u acessibus-update -f` |
