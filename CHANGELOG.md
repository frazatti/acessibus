# Changelog

Todas as mudanças notáveis do projeto **AcessiBus** serão documentadas neste arquivo.

O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o versionamento segue [SemVer](https://semver.org/lang/pt-BR/).

## [1.0.0] - 2026-12-03

### Added
- Tool `obterLocalizacaoAtual` no agente para usar a geolocalização real do dispositivo (via `reverse_geocode` e viés geográfico `bounds` em `buscarPlaceId`), evitando assumir o centro de São Paulo por padrão.
- Endpoint `GET /health` no backend FastAPI reportando status, uptime e número de sessões de áudio ativas.
- Script de inicialização local e Docker (`start.ps1`) com suporte a proxy configurável no Vite.
- Pipeline completa de CI/CD (`.github/workflows/ci.yml`, `promote-pr.yml`, `release.yml`, `dependabot.yml`) e auto-update GitOps na VM (`deploy/auto-update.sh` + `deploy/install-auto-update.sh`).

### Changed
- Compatibilidade total com TalkBack e leitores de tela no frontend: `lang="pt-BR"`, botão de voz por alternância (`onClick` + `aria-pressed`), botão explícito de encerrar chamada, landmarks semânticos (`header`, `main`, `nav`), rótulos ARIA e `role="status"` / `role="log"`.
- Paleta de cores atualizada para alto contraste (WCAG AAA) nos temas claro e escuro, com foco visual destacado (`:focus-visible`) para usuários com baixa visão.
- Otimização de build Docker no `agent/Dockerfile` usando `uv` (sem `build-essential`) e `.dockerignore` filtrando ambientes virtuais locais.
