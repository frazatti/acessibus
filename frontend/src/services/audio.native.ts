import type { AudioSessionCallbacks, LiveAudioDriver } from './audio.types';

/**
 * Driver de áudio nativo para Android/iOS (Expo Dev Client):
 * Usará captura/reprodução PCM nativa (16 kHz entrada / 24 kHz saída) com cancelamento
 * de eco por hardware e gerenciamento nativo de AudioFocus para conviver com TalkBack/VoiceOver.
 */
export const liveAudioDriver: LiveAudioDriver = {
  async start(_wsUrl: string, callbacks?: AudioSessionCallbacks) {
    callbacks?.onStatus?.('Driver de áudio Nativo (scaffold pronto para implementação).');
  },
  beginTurn() {},
  endTurn() {},
  async stop() {},
};
