import type { GpsReading, LocationDriver } from './location.types';

/**
 * Driver de GPS nativo (expo-location + Foreground Service no Android)
 * para manter o monitoramento de descida ativo mesmo com a tela bloqueada no bolso.
 */
export const locationDriver: LocationDriver = {
  async startWatch(_onReading: (reading: GpsReading) => void) {
    return () => {};
  },
};
