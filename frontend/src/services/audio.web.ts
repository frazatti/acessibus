import type { AudioSessionCallbacks, LiveAudioDriver } from './audio.types';

/**
 * Driver de áudio para Web (Browser):
 * Portará a captura PCM 16 kHz (com filtro vocal 120–3800 Hz + AEC) e reprodução 24 kHz
 * com jitter buffer de 120 ms atualmente implementados em `prototipo-front/src/App.tsx`.
 */
export const liveAudioDriver: LiveAudioDriver = {
  async start(_wsUrl: string, callbacks?: AudioSessionCallbacks) {
    callbacks?.onStatus?.('Driver de áudio Web (scaffold pronto para porte).');
  },
  beginTurn() {},
  endTurn() {},
  async stop() {},
};
