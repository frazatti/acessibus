import type { LiveAudioDriver } from './audio.types';

export function createAudioDriver(): LiveAudioDriver {
  return {
    async start() { throw new Error('Para conversar por voz no navegador, abra o site do AcessiBus.'); },
    async beginTurn() {},
    async endTurn() {},
    async stop() {},
    updateLocation() {},
    beep() {},
  };
}
