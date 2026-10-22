# AcessiBus

**Mobilidade urbana acessível com inteligência artificial.**

O AcessiBus é um assistente de voz em tempo real que ajuda pessoas com deficiência visual a usar o ônibus com mais autonomia. O usuário diz de onde sai e para onde vai, o assistente monta a rota de transporte público e, durante a viagem, usa o GPS do celular para avisar quando o ponto de desembarque está próximo.

> Projeto de extensão universitária da UNISO (Universidade de Sorocaba), com orientação do Prof. Alex Frazatti e parceria de validação com a ASAC (Associação Sorocabana de Assistência aos Cegos).

**Status:** protótipo funcional em desenvolvimento. Projeto mantido por voluntários e validado com usuários da ASAC.


## Sumário

- [Contexto e motivação](#contexto-e-motivação)
- [Funcionalidades](#funcionalidades)
- [Stack e arquitetura](#stack-e-arquitetura)
  - [Endpoints do agente](#endpoints-do-agente)
- [Pré-requisitos e instalação](#pré-requisitos-e-instalação)
- [Uso](#uso)
- [Validação com a ASAC](#validação-com-a-asac)
- [Limitações conhecidas](#limitações-conhecidas)
- [Roadmap](#roadmap)
- [Testes](#testes)
- [Contribuição](#contribuição)
- [Vínculo institucional](#vínculo-institucional)
- [Equipe](#equipe)
- [Licença](#licença)

## Contexto e motivação

No Brasil, cerca de 7 milhões de brasileiros com 2 anos ou mais possuem deficiência visual (segundo a PNS 2019 do IBGE). Para esse público, o transporte coletivo impõe duas dúvidas básicas: no ponto, qual ônibus está chegando; a bordo, quando descer. Sem uma resposta confiável, a pessoa depende de terceiros para uma tarefa cotidiana.

Hoje, muitos passageiros cegos se orientam durante a viagem por pistas indiretas, como lombadas, subidas e o balanço do veículo. O método funciona em rotas conhecidas, mas falha em trajetos novos. O projeto se alinha aos ODS 10 (Redução das Desigualdades) e 11 (Cidades e Comunidades Sustentáveis).

O AcessiBus nasceu da união de duas ideias de projetos integradores (PI) de ADS e CDI: o PI 1, sobre dados de transporte, linhas e rotas, e o PI 2, sobre tecnologias assistivas e sensoriamento. As equipes foram combinadas em um único projeto de extensão da UNISO, em parceria com a ASAC.

<!--
## Demonstração

-   Vídeo de pitch: pasta [`docs/`](https://) (arquivo `Pitch - AcessiBus (2).mp4`).
-   Apresentação e relatório do projeto integrador: pasta [`docs/`](https://) 
-->

## Funcionalidades

-   **Modo de voz:** conversa em áudio bidirecional e em tempo real, com botão grande de "apertar e segurar para falar" (a barra de espaço também funciona no computador).
-   **Modo de chat:** o mesmo assistente em texto, com respostas em Markdown.
-   **Rota de ônibus:** o agente identifica origem, destino e horário, localiza os endereços e consulta rotas de transporte público.
-   **Alerta de proximidade:** com o GPS real ativado, o front envia a posição ao servidor, que calcula a distância até o destino e avisa o assistente quando faltam menos de 300 m e, de novo, quando faltam menos de 50 m. O assistente repete o aviso ao usuário por voz.
-   **Mock GPS (Dev Tools):** simula alertas de proximidade em intervalos configuráveis, para testar sem estar em um ônibus. Atalho: `Shift + M`.
-   **Tema claro e escuro** e histórico de cada sessão salvo em disco no servidor.

## Stack e arquitetura

| Camada | Tecnologia |
|---|---|
| Agente e API | Python 3.12, FastAPI, Google ADK, WebSocket |
| Modelo de voz | Gemini 3.1 Flash Live (`gemini-3.1-flash-live-preview`), áudio nativo |
| Modelo de texto | Gemini 2.5 Flash |
| Rotas e endereços | Google Maps (cliente Python `googlemaps`: geocoding e directions em modo `transit`) |
| Frontend | React 19, TypeScript, Vite |
| Deploy | Docker Compose, Nginx como proxy reverso e Certbot (Let's Encrypt) para HTTPS |

Fluxo resumido: o navegador abre um WebSocket (`/ws/chat/{userID}/{sessionID}`) e envia o áudio do microfone ao servidor. O servidor repassa o áudio ao modelo Gemini Live por meio do ADK. O agente chama duas ferramentas, `buscarPlaceId` e `buscarHorarios`, que consultam o Google Maps e guardam as coordenadas do destino na sessão. O navegador envia a posição a `/update-position`, e o servidor injeta os avisos de proximidade na conversa de voz. O Nginx expõe o front e encaminha `/api/` e `/ws/` ao backend, que não fica acessível diretamente de fora.

### Endpoints do agente


| Rota | Função |
|---|---|
| `POST /chat` | Resposta em texto (limite de 5 requisições por minuto por IP) |
| `WS /ws/chat/{userID}/{sessionID}` | Canal contínuo de áudio |
| `POST /update-position` | Recebe a posição real e dispara alertas de proximidade |
| `POST /mock-gps` | Injeta um alerta simulado na sessão de voz ativa |
| `POST /login` | Login de demonstração |

## Pré-requisitos e instalação

**Pré-requisitos**

-   Docker e Docker Compose (para o deploy completo) ou Python 3.12 e Node.js (para desenvolvimento local)
-   Chave de API do Google AI (Gemini) com acesso ao modelo Live
-   Chave da Google Maps Platform com Geocoding API e Directions API habilitadas
-   Para HTTPS: um domínio apontando para o servidor

**1. Clonar e configurar variáveis de ambiente**

```bash
git clone https://github.com/frazatti/acessibus.git
cd acessibus
git checkout dev
cp .env.example .env

```

Preencha o `.env`:
`GOOGLE_MAPS_KEY`: Chave do Google Maps
`GOOGLE_API_KEY`: Chave da API Gemini
`TEXT_MODEL`: Opcional. Padrão: `gemini-2.5-flash`
`AUDIO_MODEL`: Opcional. Padrão: `gemini-3.1-flash-live-preview`
`DOMAIN`: Domínio do deploy (HTTPS)
`EMAIL`: E-mail para o Let's Encrypt

**2. Criar a base de usuários de demonstração**

O login usa um arquivo `agent/users.json`, que não é versionado e precisa ser criado. A senha é guardada como hash SHA-256 em hexadecimal:

```json
{
  "users": [
    { "name": "Administrador", "username": "admin", "password_hash": "<sha256 da senha>" }
  ]
}

```

**3a. Subir com Docker Compose**

```bash
cd prototipo-front && npm ci && npm run build && cd ..
./init-letsencrypt.sh        # primeiro certificado; use a versão -staging para testar
docker compose up -d --build

```

**3b. Rodar localmente para desenvolvimento**

```bash
# Agente
cd agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000

# Frontend (outro terminal)
cd prototipo-front
npm install
npm run dev

```

Atenção: o `vite.config.ts` aponta o proxy de `/api` e `/ws` para o servidor publicado (`acessibus.org`). Para usar o agente local, troque os alvos do proxy por `http://localhost:8000` e `ws://localhost:8000`.

## Uso

1.  Entre com o usuário de demonstração.
2.  No **modo de voz**, segure o botão central (ou a barra de espaço) e diga, por exemplo, de onde sai e para onde quer ir.
3.  No **modo de chat**, digite o mesmo pedido e receba o passo a passo em texto.
4.  Para testar os avisos de chegada sem se deslocar, abra as **Dev Tools** e ative o Mock GPS (ou use `Shift + M`).

O microfone e a geolocalização exigem que o navegador conceda permissão e que a página seja servida por HTTPS (ou `localhost`).

## Validação com a ASAC

O protótipo foi testado com pessoas atendidas pela ASAC. O **alerta de proximidade** foi o recurso mais elogiado. As melhorias apontadas foram maior precisão do GPS e revisão das tags de acessibilidade para leitores de tela (TalkBack e VoiceOver). O projeto também foi apresentado no Hackathon Google, AI for Social Impact, com validação de mentores.


## Limitações conhecidas

-   **Precisão do GPS:** em áreas urbanas densas a posição oscila, o que afeta o momento do alerta.
-   **Dependência de internet:** não há modo offline nem plano de contingência para conexão instável.
-   **Áudio:** ruído externo, Bluetooth e alto-falantes prejudicam o reconhecimento de voz.
-   **Acessibilidade da interface:** a revisão de rótulos para TalkBack e VoiceOver ainda está em andamento.
-   **Autenticação de demonstração:** o login atual devolve um token fixo e usa hash SHA-256 sem sal. Serve apenas para a demonstração e não deve ser usado com dados reais de usuários.
-   **Patch no ADK:** o `agent/main.py` altera em tempo de execução a classe `GeminiLlmConnection` da biblioteca `google-adk` para enviar áudio e textos curtos pela API Live. Atualizações do ADK podem quebrar esse comportamento, por isso a versão em `requirements.txt` está fixada.
-   **Sessões em memória:** as sessões ADK ficam em memória e o histórico vai para arquivos locais, o que não escala para vários servidores.
-   **Rotas desconhecidas:** o usuário ainda não recebe orientação física sobre estar no caminho certo (subidas, descidas, curvas).

## Roadmap

-   [ ] Visão computacional para descrever o ambiente e obstáculos, com modelos que aceitem vídeo.
-   [ ] Terminal do motorista, para avisar que há passageiro com deficiência visual no próximo ponto.
-   [ ] Melhor tratamento de áudio em ambientes barulhentos.
-   [ ] Plano de contingência para conexão fraca ou ausente.
-   [ ] Maior precisão da localização e revisão de acessibilidade com TalkBack e VoiceOver.
-   [ ] Autenticação real, substituindo o login de demonstração.

## Testes

A branch `dev` ainda não tem testes automatizados. Os arquivos `agent/test_*.py` são scripts exploratórios usados durante o desenvolvimento, não uma suíte de testes. Há testes unitários e de integração (Vitest) apenas para o backend Node.js antigo, na branch `refactor/merge-projects`.

## Contribuição

Contribuições são bem-vindas, sobretudo de quem tem experiência em acessibilidade digital.

1.  Faça um fork e crie uma branch a partir de `dev`.
2.  Use o padrão [Conventional Commits](https://www.conventionalcommits.org/pt-br/) (`feat`, `fix`, `docs`, `refactor`, `style`, `chore`).
3.  Nunca versione `.env`, chaves de API ou arquivos de credenciais.
4.  Abra um pull request explicando o que mudou e por quê.

Problemas de acessibilidade podem ser relatados como _issues_ e têm prioridade.

## Vínculo institucional

-   **Instituição:** UNISO (Universidade de Sorocaba)
-   **Tipo:** projeto de extensão universitária
-   **Orientação:** Prof. Alex Frazatti
-   **Parceira de validação:** ASAC (Associação Sorocabana de Assistência aos Cegos)
-   **Origem:** projetos integradores de ADS e CDI

## Equipe 


**Contato:**  Acessibus@protonmail.com
**Orientação** - Prof. Alex Frazatti, UNISO
 **Desenvolvimento** (ordem alfabética):

| Nome | GitHub |
| --- | --- |
| Bruna Elisa Prestes de Almeida | [@elisaoho](https://github.com/elisaoho) | 
| Davi José Andrade Gonçalves | [@Davi-Andrad3](https://github.com/Davi-Andrad3) | 
| Eduardo Augusto da Silva Lima | [@Edu-Dev-12](https://github.com/Edu-Dev-12) | 
| Eduardo Monteiro Almeida | [@Bobzny](https://github.com/Bobzny) | 
| Elen Cristina da Silva | [@RenzisElen](https://github.com/RenzisElen) | 
| Gustavo Henrique Silva | [@GustaHDev](https://github.com/GustaHDev) | 
| Julia Mayumi | [@kxwori](https://github.com/kxwori) | 
| Marcelo Lucchesi Camargo | [@MarceloLucchesiCamargo](https://github.com/MarceloLucchesiCamargo) | 
| Nicollas Vieira | [@nicollas136](https://github.com/nicollas136) | 
| Pedro Cortez Missão | [@pedr0coder](https://github.com/pedr0coder)|




## Licença

Distribuído sob a licença MIT. Consulte o arquivo [LICENSE](LICENSE).


