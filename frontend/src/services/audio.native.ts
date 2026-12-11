import { requireOptionalNativeModule, type NativeModule } from 'expo';
import { PermissionsAndroid, Platform } from 'react-native';
import { fromByteArray, toByteArray } from 'base64-js';
import type { AudioSessionCallbacks, LiveAudioDriver } from './audio.types';

type Events = {
  pcm: (event: { data: string }) => void;
  captureError: (event: { message: string }) => void;
};
declare class PcmModule extends NativeModule<Events> {
  startCapture(): Promise<void>;
  stopCapture(): Promise<void>;
  play(chunk: string): void;
  clearPlayback(): void;
  beep(started: boolean): void;
}
const pcm = requireOptionalNativeModule<PcmModule>('AcessiBusPcm');
// React Native supports headers on its WebSocket constructor while the DOM type omits them.
const NativeWebSocket = WebSocket as typeof WebSocket & {
  new (url: string, protocols: undefined, options: { headers: Record<string, string> }): WebSocket;
};

export function createAudioDriver(): LiveAudioDriver {
  let socket: WebSocket | null = null;
  let stopEvents: (() => void) | undefined;
  let capturing = false;
  let generation = 0;

  async function stop() {
    generation++;
    capturing = false;
    const connection = socket;
    socket = null;
    connection?.close();
    stopEvents?.();
    stopEvents = undefined;
    pcm?.clearPlayback();
    await pcm?.stopCapture();
  }

  return {
    async start(url, token, callbacks?: AudioSessionCallbacks) {
      if (!pcm || Platform.OS !== 'android') throw new Error('Áudio ao vivo requer o APK Android.');
      const attempt = ++generation;
      try {
        const permission = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.RECORD_AUDIO);
        if (attempt !== generation) throw new Error('Conexão cancelada.');
        if (permission !== PermissionsAndroid.RESULTS.GRANTED) throw new Error('Permita o acesso ao microfone para conversar por voz.');
        const connection = new NativeWebSocket(url, undefined, { headers: { Authorization: 'Bearer ' + token } });
        socket = connection;
        connection.binaryType = 'arraybuffer';
        await new Promise<void>((resolve, reject) => {
          const timer = setTimeout(() => reject(new Error('Tempo de conexão excedido. Tente novamente.')), 15000);
          function finish(error?: Error) {
            clearTimeout(timer);
            if (error) reject(error);
            else resolve();
          }
          connection.onopen = () => finish();
          connection.onerror = () => finish(new Error('Não foi possível conectar ao áudio ao vivo.'));
          connection.onclose = () => finish(new Error('Conexão de áudio encerrada.'));
        });
        if (socket !== connection) throw new Error('Conexão cancelada.');
        function disconnected() {
          if (socket !== connection) return;
          void stop().catch(() => {});
          callbacks?.onError?.(new Error('Conexão de áudio encerrada. Toque para tentar novamente.'));
        }
        connection.onerror = disconnected;
        connection.onclose = disconnected;
        connection.onmessage = ({ data }) => {
          if (socket !== connection || capturing) return;
          if (data instanceof ArrayBuffer) {
            pcm.play(fromByteArray(new Uint8Array(data)));
          } else if (typeof data === 'string') {
            try { if (JSON.parse(data).type === 'INTERRUPTED') pcm.clearPlayback(); } catch { /* Other control messages. */ }
          }
        };
        const input = pcm.addListener('pcm', ({ data }) => {
          if (capturing && socket === connection && connection.readyState === WebSocket.OPEN) {
            connection.send(toByteArray(data).buffer);
          }
        });
        const errors = pcm.addListener('captureError', ({ message }) => {
          if (socket !== connection || !capturing) return;
          void stop().catch(() => {});
          callbacks?.onError?.(new Error(message));
        });
        stopEvents = () => { input.remove(); errors.remove(); };
      } catch (error) {
        if (attempt === generation) await stop();
        throw error;
      }
    },
    async beginTurn() {
      const connection = socket;
      if (!pcm || !connection || connection.readyState !== WebSocket.OPEN) throw new Error('O áudio está desconectado.');
      pcm.clearPlayback();
      await pcm.startCapture();
      if (socket !== connection || connection.readyState !== WebSocket.OPEN) {
        await pcm.stopCapture();
        throw new Error('O áudio foi desconectado.');
      }
      connection.send('START');
      capturing = true;
    },
    async endTurn() {
      capturing = false;
      if (socket?.readyState === WebSocket.OPEN) socket.send('END');
      await pcm?.stopCapture();
    },
    updateLocation(reading) {
      if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'LOCATION', ...reading }));
    },
    stop,
    beep(started) { pcm?.beep(started); },
  };
}
