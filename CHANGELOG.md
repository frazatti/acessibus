# Changelog

Todas as mudanças notáveis do projeto **AcessiBus** serão documentadas neste arquivo.

O formato segue [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o versionamento segue [SemVer](https://semver.org/lang/pt-BR/).

## [1.13.0] - 2026-12-11

### Added
- **Preferências persistentes do usuário (`backend/modules/db.py`, `backend/modules/runner.py`, `backend/acessibus/agent.py`):** nova coluna extensível `preferences_json` na tabela `users` (vazia `{}` ao criar conta, com migração automática) e tools `obterPreferenciasUsuario` e `atualizarPreferenciasUsuario` para o agente perguntar na primeira conversa e salvar o perfil de viagem (`BALANCED`, `LESS_WALKING`, `FEWER_TRANSFERS`, `FASTEST`) e a distância máxima de caminhada confortável (`distancia_max_caminhada_m`).

### Changed
- **Ranking equilibrado de rotas e comparação de trade-offs (`backend/acessibus/agent.py`):** `buscarHorarios` e `planejarVolta` passam a usar o modo equilibrado (`BALANCED`) ou a preferência salva do usuário em vez de forçar `LESS_WALKING`, pontuando rotas candidatas por horário de chegada, baldeações e caminhada excedente (com ajuste automático em caso de chuva) e sinalizando `tradeoff_relevante` na alternativa para o agente oferecer a escolha ao usuário.

## [1.12.7] - 2026-12-11

### Alterado

- Move o botão “Sair da conta” para a seção Conta, no topo de Configurações.

## [1.12.6] - 2026-12-10

### Changed
- **Captura de conteúdo das mensagens no Logfire (`backend/modules/observability.py`):** define `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true` e `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=true` por padrão quando `LOGFIRE_TOKEN` está ativo, permitindo visualizar mensagens do usuário, respostas do modelo e argumentos/retornos das tools nos spans do Google ADK no Logfire.

## [1.12.5] - 2026-12-10

### Fixed
- **Filtro de spans no Pydantic Logfire (`backend/modules/observability.py`):** adicionado *tail sampling* (`SamplingOptions(tail=...)`) e `metrics=False` para descartar spans nativos do FastAPI 0.133+ (`GET /health`, `/login`, `/session`, `/update-position`, `/backoffice/*`), enviando ao Logfire apenas traces que efetivamente acionam o Google ADK (modelos LLM, tool calls, transcrições e `llm_token_usage`).

## [1.12.4] - 2026-12-09

### Alterado

- Mantém os rótulos visíveis “Usuário” e “Senha” no login e anuncia “Digite seu usuário” e “Digite sua senha” nos campos para leitores de tela.

## [1.12.3] - 2026-12-09

### Alterado

- Amplia a área de toque e dá contexto aos rótulos de Configurações. Ajusta a leitura de Nome e Usuário e usa a rolagem da página para os gestos do TalkBack.

## [1.12.2] - 2026-12-09

### Alterado

- Prioriza o formulário de login na ordem de leitura, simplifica os rótulos e reposiciona a descrição conforme o tamanho da tela.

## [1.12.1] - 2026-12-09

### Alterado

- Adota Atkinson Hyperlegible como fonte base do aplicativo.

## [1.12.0] - 2026-12-09

### Added
- **Transcrição automática das chamadas de voz (`backend/modules/runner.py`):** captura `input_transcription` e `output_transcription` do Gemini Live, salva cada turno de voz na tabela `messages` do SQLite (integrado ao `buscarHistoricoConversa`), envia eventos `TRANSCRIPT` via WebSocket e registra no Logfire quando ativo.
- **Integração Pydantic Logfire (`backend/modules/observability.py`):** ativa automaticamente via `LOGFIRE_TOKEN` (no `.env` ou Backoffice), coletando apenas spans do Google ADK (chamadas de modelo LLM, tool calls com argumentos/retornos, transcrições de voz e uso de tokens), sem poluir com rotas HTTP comuns (`/login`, `/session`, `/update-position`).
- **Medição de uso de tokens por usuário e modelo (`token_usage` no SQLite + aba "Tokens & IA" no `/backoffice/`):** contabiliza tokens de entrada/saída/total em chat de texto, voz Live e compactação de histórico, com filtros (`24h`, `7d`, `30d`, `Tudo`) e visão agregada por usuário, por modelo e usuário × modelo em `GET /backoffice/tokens`.

## [1.11.3] - 2026-12-09

### Alterado

- Aplica o azul-marinho da paleta ao botão do microfone nos temas claro e escuro e ajusta o halo para deixar o fundo visível.
- Simplifica a instrução do assistente por voz para “Toque no microfone e diga para onde quer ir.”

## [1.11.2] - 2026-12-09

### Corrigido

- Planeja rotas por horário de chegada com antecedência opcional. Considera a caminhada final e exclui rotas e alternativas cuja chegada a tempo não pode ser confirmada.
- Converte os horários do Maps para o fuso de Sorocaba antes de repassá-los ao agente e consulta a tabela da Urbes com a data e a hora do embarque planejado.

## [1.11.1] - 2026-12-09

### Fixed
- **Fuso horário no servidor/Docker (`America/Sao_Paulo`, UTC-3):** criado `backend/modules/time_utils.py` (`now_br` / `fromtimestamp_br` com fallback UTC-3 caso `tzdata` não exista na imagem slim) e adicionado `TZ=America/Sao_Paulo` no `docker-compose.yml`, corrigindo o desvio de +3 horas (UTC) nos horários da Urbes, lembretes, telemetria e backups.

### Added
- **Nova tool `obterDataHoraAtual` (`backend/acessibus/agent.py`):** informa ao agente a hora exata, data, dia da semana, tipo de dia Urbes e eventual feriado em Sorocaba/SP/Brasil.

## [1.11.0] - 2026-12-09

### Changed
- **Otimização de desempenho do backend:**
  - **SQLite (`backend/modules/db.py`):** conexão persistente por thread (`threading.local`) com `PRAGMA synchronous=NORMAL`, `temp_store=MEMORY` e `mmap_size=64MB`, eliminando reabertura de conexão e reexecução de `PRAGMA` a cada query.
  - **Event loop sem bloqueios (`backend/main.py`):** gravações de estado e telemetria no `/update-position` movidas para `asyncio.to_thread` para nunca travar o streaming de áudio Live.
  - **Cache da Urbes em memória + pré-aquecimento (`backend/modules/urbes.py`):** mantém `urbes_cache.json` em memória com escrita atômica (*write-through* via `.tmp` + `os.replace`) e pré-carrega o índice de linhas em background no startup (`lifespan`).
  - **Uvicorn acelerado (`backend/requirements.txt`):** migrado para `uvicorn[standard]` (`uvloop` + `httptools` no Linux/Docker).

## [1.10.2] - 2026-12-09

### Corrigido

- Mantém o campo pronto para digitar após o envio e restringe a rolagem automática ao histórico do chat, incluindo quando o teclado do celular está aberto.
- Anuncia a mensagem enviada e a resposta em sequência. Mantém as instruções com negrito navegáveis por parágrafo e item de lista, com um alvo de leitura por caixa.
- Coloca “Escreva sua mensagem” dentro do campo e limita a área acessível do histórico às mensagens.

## [1.10.1] - 2026-12-09

### Alterado

- Integra os ajustes de acessibilidade do protótipo com a previsão de clima e a migração do Backoffice.
- Regenera o build do frontend com a versão integrada.

## [1.10.0] - 2026-12-08

### Added
- **Previsão de chuva e clima na rota via Open-Meteo (`backend/modules/weather.py`, grátis e sem API key):**
  - Cache geográfico de 20 minutos (~1,1 km) reutilizando o pool `httpx.AsyncClient`.
  - Nova tool de voz/texto `consultarClimaAtual` para responder sobre temperatura, vento e chuva nas próximas 3 horas.
  - Consulta silenciosa em paralelo no `buscarHorarios` anexando `alerta_clima` apenas quando estiver chovendo agora, houver chuva forte/tempestade ou probabilidade ≥ 60% nas próximas 2 horas.

### Changed
- **Painel Admin renomeado para Backoffice (`/backoffice/`):** pasta `backend/admin/` movida para `backend/backoffice/` (`backoffice.css`, `backoffice.js`), todas as rotas `/admin/*` migradas para `/backoffice/*` no FastAPI, `nginx.conf` e `vite.config.ts` (reduzindo também scans automáticos de bots em `/admin/`).

## [1.9.1] - 2026-12-08

### Alterado

- Direciona o foco para os títulos da tela inicial e de Configurações e para o campo de mensagem ao abrir o Chat.
- Nomeia o logotipo, orienta a rolagem em Configurações e anuncia automaticamente as respostas do AcessiBus no Chat.
- Move o início de uma nova conversa para o Chat e pede confirmação antes de apagar mensagens ou rascunhos ou encerrar uma chamada.
- Ajusta a identidade visual e os controles do protótipo, com layout de voz mais compacto em janelas baixas.

### Corrigido

- Evita repetir a instrução do campo de mensagem e informa quando o microfone está indisponível.

## [1.9.0] - 2026-12-08

### Added
- **Screen Wake Lock + PWA instalável (`prototipo-front/public/manifest.webmanifest` + `App.tsx`):** mantém a tela acordada automaticamente durante chamadas/viagens ativas (evitando que o celular pause GPS e WebSocket) e permite instalar o AcessiBus na tela inicial em modo *standalone* sem barra do navegador atrapalhando o TalkBack.
- **Alerta proativo de sentido contrário (`wrong_way_alert` em `backend/main.py`):** detecta logo após o embarque (`in_transit`, estágio 0) quando o ônibus se afasta continuamente `> 350 m` em relação à distância inicial do destino e avisa por voz para confirmar o sentido ou recalcular a rota.
- **Métricas de latência (Maps/Urbes), Exportação CSV de Telemetria (`GET /admin/telemetry/csv`) e `healthcheck` no `docker-compose.yml`:** KPI de latência média/p95 e botão de download `.csv` no `/admin/` para análise de precisão na extensão UNISO/ASAC.
- **Scheduler interno de lembretes de saída (`reminders` no SQLite + background loop de 15 s, custo zero de LLM):** endpoints REST (`GET/POST/DELETE /reminders/{userID}`) prontos para o futuro menu no frontend, entrega ao vivo se houver chamada de voz ativa, e 3 tools de voz/texto (`agendarLembreteSaida`, `listarLembretes`, `cancelarLembrete`) integradas aos horários oficiais da Urbes + tempo de caminhada.

### Fixed
- **Segurança do Push-to-Talk com TalkBack (`prototipo-front/src/App.tsx`):** timeout de segurança (450 ms) no `pttSuppressClickRef` para impedir que um `pointerdown` sintético sem `click` trave o toque duplo seguinte no TalkBack.

## [1.8.0] - 2026-12-08

### Changed
- **Reorganização estrutural do repositório** (histórico anterior preservado na branch `legacy`):
  - Backend ativo movido de `agent/` para `backend/` (FastAPI + ADK + SQLite WAL + `/admin/`), com atualização de `docker-compose.yml`, `.github/workflows/ci.yml`, `deploy/auto-update.sh`, `start.ps1` e `AGENTS.md`.
  - Removidas pastas legadas sem uso (`backend/` antigo Node/Prisma, `frontend/` antigo, `frontend-acessibus/` e `apresentacao/`).
  - Mantido `prototipo-front/` como versão web provisória em produção na VM.

### Added
- **Scaffold do novo `frontend/` em Expo (React Native + `react-native-web` + TypeScript):** estrutura pronta para o porte unificado (Android APK, iOS e Web) com separação de módulos por plataforma (`audio.{web,native}.ts` e `location.{web,native}.ts`).

## [1.7.5] - 2026-12-08

### Fixed
- Corrigido artefato visual de linhas cruzadas (*9-slice* de `box-shadow` no Firefox WebRender / Chromium) no botão circular do microfone, substituindo o anel em `box-shadow` por pseudo-elemento `::before` com animação GPU (`transform`/`opacity`).

### Changed
- Ajuste visual interno na camada gráfica e atualização do build de produção do frontend.

## [1.7.4] - 2026-12-08

### Fixed
- **Áudio de voz no celular (picotes, sobreposição, eco e fala espontânea):**
  - **VAD automático desabilitado no Gemini Live (`AutomaticActivityDetection(disabled=True)` em `runner.py`):** o modelo agora só escuta estritamente entre `START` e `END`, eliminando respostas disparadas por eco ou ruído de ônibus.
  - **Push-to-Talk híbrido + Half-Duplex no botão de microfone (`App.tsx`):** mantém o toque curto (`onClick`, 100% compatível com TalkBack/VoiceOver), adiciona segurar e soltar (`>= 350 ms`) para envio rápido e muta o microfone automaticamente assim que o assistente começa a responder.
  - **Filtro de faixa vocal (`120 Hz – 3800 Hz`) via `BiquadFilterNode`** + `echoCancellation`, `noiseSuppression` e `autoGainControl` nativos + *noise gate* contra ronco de motor e vento.
  - `ws.binaryType = 'arraybuffer'`, `AudioContext` na taxa nativa do celular, *jitter buffer* de `120 ms` e cancelamento imediato de buffers antigos ao interromper (`{"type": "INTERRUPTED"}`).
  - Removida injeção automática de `Content(role="user")` na abertura do WebSocket em `runner.py`.

### Changed
- Ajustes internos de renderização gráfica no frontend e atualização do build de produção.

## [1.7.3] - 2026-12-08

### Alterado
- Aumenta o espaçamento entre a logo, o título e a descrição no painel de login em telas móveis.

## [1.7.2] - 2026-12-08

### Adicionado
- Exibe a versão do protótipo no rodapé de Configurações e do login.
- Em telas largas, posiciona a versão no canto inferior esquerdo do painel de apresentação, com margem lateral.

## [1.7.1] - 2026-12-08

### Alterado
- Integra a renderização gráfica da versão 1.6.1 à navegação e às preferências de acessibilidade da versão 1.7.0.
- Regenera os arquivos estáticos de produção com as duas mudanças.

## [1.7.0] - 2026-12-08

### Alterado
- Integra a nova navegação do protótipo, a identidade visual e os controles de tema, contraste e tamanho do texto.
- Reúne conta, feedback do microfone e GPS nas configurações, com parâmetros avançados e botão de salvar.
- Preserva a sessão do navegador após recarregar e permite sair da conta, integrando a autenticação com o backend SQLite.
- Mantém a precisão do GPS e o encerramento de chamadas ociosas da versão anterior.

## [1.6.1] - 2026-12-08

### Changed
- Ajustes internos de renderização gráfica e atualização do build de produção do frontend.

## [1.6.0] - 2026-12-08

### Added
- **Alerta de chegada no ponto de embarque (`boarding` → `in_transit`)** em `/update-position`: avisa quando o passageiro chega a até 35 m do ponto de embarque e detecta automaticamente a entrada no ônibus para iniciar o monitoramento da descida.
- **Telemetria anonimizada de tempo real de viagem (`transit_telemetry` no SQLite, LGPD-safe):** registra tempos reais de trechos sem `user_id`/`session_id`/IP e estima duração com **mediana ponderada por recência (meia-vida de 14 dias)**, **filtro IQR de outliers**, **faixa P25–P75** (`tempo_real_historico` em `buscarHorarios`), **fallback por velocidade real da linha × faixa horária** e calibração empírica por linha no `statusViagem` (além de `GET /admin/telemetry`).
- **Reconexão resiliente no WebSocket de áudio (`agent/modules/runner.py`):** persiste o estado da viagem imediatamente no SQLite ao traçar rota/mudar estágio e injeta contexto silencioso ao reconectar no meio do trajeto, sem perder o destino.
- **Histórico de viagens recentes e `planejarVolta`:** tabela `recent_trips` no SQLite + tools de voz/texto `listarViagensRecentes` e `planejarVolta` para inverter automaticamente a última viagem.
- **Backup WAL-safe do SQLite e limpeza de cache no Painel Admin:** `GET /admin/backup` (via `sqlite3.Connection.backup()`), `POST /admin/cache/clear` (Urbes + Maps) e limpeza automática de sessões antigas (> 30 dias) na inicialização.
- **Proteção de conta e toggle `REQUIRE_AUTH`:** novos endpoints `GET /auth/me` e `POST /auth/change-password` protegidos por `Authorization: Bearer <token>`, além do toggle `REQUIRE_AUTH` no Painel Admin para exigir token assinado também em `/chat`, `/favorites`, `/update-position` e `/ws/chat`.

## [1.5.0] - 2026-12-08

### Added
- **Banco SQLite unificado (`agent/modules/db.py` em `sessions/acessibus.db`, modo WAL):** centraliza `users`, `favorites`, `audit_log`, `sessions` e `messages` com migração automática de `users.json` e históricos legados em JSON.
- **Cadastro real de contas e autenticação assinada:** novos endpoints `POST /register` (rate-limited, protegido por toggle), `GET /auth/config` e `POST /admin/registration`; senhas com hash `scrypt` + salt (com upgrade transparente de hashes SHA-256 legados no login) e tokens assinados `HMAC-SHA256`.
- **Toggle de cadastro de contas no Painel Admin (`/admin/`):** variável `ALLOW_REGISTRATION` (padrão `false`) controlável rapidamente nas abas **Visão Geral** e **Usuários**.
- **Feriados nacionais, SP e Sorocaba na Urbes (`agent/modules/urbes.py`):** detecção automática de feriados fixos, móveis (Sexta-feira Santa e Corpus Christi via cálculo de Páscoa) e municipal (15/08 — Aniversário de Sorocaba), aplicando tabela de `domingo` e informando o nome do feriado ao agente.
- **Rotas alternativas (Plano B) em `buscarHorarios`:** ativa `computeAlternativeRoutes: true` na Routes API v2 (mesmo custo de 1 chamada) e retorna o campo `alternativa` para o agente oferecer uma segunda opção de ônibus.

### Changed
- **Pool persistente de `httpx.AsyncClient` (`agent/acessibus/agent.py`):** reutiliza conexões HTTP/TLS (keep-alive) entre chamadas às APIs do Google Maps e encerra o pool no shutdown do FastAPI, reduzindo latência nas chamadas de voz.

## [1.4.1] - 2026-12-08

### Fixed
- Normalização de códigos de linha vindos do GTFS do Google Maps com prefixo extra (ex.: `T30` → `30` via tabela oficial da Urbes), preservando linhas que realmente usam letra (`T240`, `D210`, `A181`) e garantindo cruzamento de horários e plataforma da Urbes também para essas linhas.

## [1.4.0] - 2026-12-08

### Added
- **Raio de alerta dinâmico por velocidade do ônibus** em `/update-position` e `runner.py`: calcula a velocidade real via `gps_trail` (com suavização EMA) para garantir ~35 s de antecedência no estágio 1 (`300–900 m`) e ~10 s no estágio 2 (`50–220 m`), evitando avisos tardios em avenidas rápidas e rodovias.
- **Aba de Logs em Tempo Real no Painel Admin (`/admin/`):** endpoint `GET /admin/logs` com ring-buffer em memória (150 entradas), captura automática de erros/avisos (`gemini-live`, `ws-receive`, `chat`, `gps-alert`, `gps-transfer`) e filtros por nível (`Todos`, `Erros`, `Avisos`, `Info`).
- **Locais Favoritos com SQLite (`agent/modules/favorites.py` em `sessions/acessibus.db`):** endpoints REST (`GET/POST/DELETE /favorites/{userID}`), tools por voz (`salvarLocalFavorito`, `listarLocaisFavoritos`, `removerLocalFavorito`) e resolução automática de apelidos (ex.: *"minha casa"*) em `buscarPlaceId` com custo zero de API.

## [1.3.0] - 2026-12-08

### Added
- Alerta proativo de **"passou do ponto"** (`overshoot_alert`) no `/update-position` quando o ônibus entra na zona de aproximação e volta a se afastar `> 120 m` do ponto mínimo registrado.
- Suporte completo a **baldeação** (`transit_legs`): salva todos os trechos `TRANSIT` na sessão, avança automaticamente para o próximo ônibus após concluir o desembarque do trecho atual, e adiciona a tool `avancarProximaEtapa`.
- Janela deslizante com **compactação automática de contexto** (`conversation_summary` em lotes de 4+ turnos excedentes) no histórico do chat em `agent/modules/runner.py` (`MAX_CHAT_HISTORY_TURNS`, padrão `16`), e nova tool `buscarHistoricoConversa` (busca sem acento no histórico completo salvo em disco).

### Changed
- Todas as tools do agente em `agent/acessibus/agent.py` migradas para `async def` com `httpx.AsyncClient` e paralelismo via `asyncio.gather` (Places Nearby + Urbes horários/itinerário + Reverse Geocode executados simultaneamente sem bloquear o event loop de áudio Live).

## [1.2.0] - 2026-12-07

### Added
- Módulo `agent/modules/maps_cache.py` com cache persistente de `Place ID` (7 dias), cache geográfico por grade (~11 m) para `searchNearby` (24h) e `reverse_geocode` (10 min), skip automático de `searchNearby` quando o ponto já tem nome conhecido, e cache por sessão no `statusViagem` (< 100 m / < 45 s).
- KPI **Cache Maps (Hit Rate)** no painel `/admin/` (`GET /admin/overview`) exibindo hits, misses, taxa de acerto e Place IDs cacheados.
- Variável `ROUTES_TRAFFIC_AWARE` configurável no `/admin/` (padrão `false` = SKU Essentials da Routes API v2, ~50% mais barato).
- Auto-desconexão da sessão de áudio Live após 5 minutos de inatividade mutada no frontend, evitando consumo ocioso de créditos Gemini Live.

## [1.1.1] - 2026-12-07

### Added
- Aviso de baixa precisão de GPS (`GPS com precisão baixa` em alto contraste com `role="status"` quando `accuracy > 50 m`, mantendo os metros exatos nas configurações) e envio de `accuracy` para o backend, permitindo que `obterLocalizacaoAtual` oriente o agente a confirmar o endereço com o passageiro quando a precisão estiver acima de `80 m`.

## [1.1.0] - 2026-12-07

### Added
- Migração das rotas para **Google Maps Routes API v2** (`LESS_WALKING` / `FEWER_TRANSFERS`, `X-Goog-FieldMask` enxuto) e **Places API (New)** (`searchText` + `searchNearby` para pontos de referência conhecidos).
- Integração com a **Urbes (Sorocaba)** em `agent/modules/urbes.py` com cache em disco (24h para horários e 7d para itinerários, plataforma e ponto no terminal), cruzamento automático em `buscarHorarios` e tools `consultarHorariosUrbes` e `consultarItinerarioUrbes`.
- Novas tools de navegação: `orientarDirecaoPonto` (trajetória real de caminhada + bússola do celular) e `statusViagem` (distância real pelo trajeto das ruas com trânsito ao vivo `TRAFFIC_AWARE` + estimativa específica para ônibus).
- Painel administrativo `/admin/` protegido por `ADMIN_TOKEN` (variáveis de ambiente em tempo real, manutenção, sessões ativas, usuários e auditoria).
- Governança e versionamento automático: `AGENTS.md`, `tools/version.mjs` e `.githooks/pre-commit`, além do script leve sem Docker `run-local.bat`.

### Changed
- Atualização para `google-adk==2.16.0` e `google-genai==3.7.0`, eliminando o monkey patch de `GeminiLlmConnection` em `agent/main.py` e enxugando `agent/requirements.txt` para apenas as dependências diretas.
- Máquina de alertas de desembarque (`/update-position`) corrigida para mirar o `arrival_stop` exato do ônibus com controle de estágios sem spam, e loop de envio GPS no frontend corrigido para não resetar em movimento.
- CORS configurável via `ALLOWED_ORIGINS`, `README.md` sincronizado com `main` e atualizado, e limpeza de arquivos de log e testes exploratórios antigos.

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
