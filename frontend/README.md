# AcessiBus Frontend (React Native + Expo + Web)

Scaffold oficial do aplicativo unificado do **AcessiBus** (Android APK, iOS e Web via `react-native-web`).

> **Nota:** A versão web provisória em produção continua em [`../prototipo-front/`](../prototipo-front/) até concluirmos o porte das telas para cá.

## Arquitetura de módulos por plataforma

O bundler Metro do Expo resolve automaticamente a implementação correta pela extensão do arquivo:

- `src/services/api.ts` — compartilhado (Login, Cadastro, Token Bearer, Chat, Favoritos)
- `src/services/audio.web.ts` / `src/services/audio.native.ts` — Web Audio API vs. PCM nativo + AudioFocus
- `src/services/location.web.ts` / `src/services/location.native.ts` — Geolocation Web vs. `expo-location` + Foreground Service

## Comandos

```bash
cd frontend
npm install
npm run web      # Roda no navegador
npm run android  # Roda no Android / emulador
npm run build:web # Gera bundle estático para o Nginx
```
