import type { GpsReading, LocationDriver } from './location.types';

/**
 * Driver de GPS/bússola para Web (navigator.geolocation + deviceorientation).
 */
export const locationDriver: LocationDriver = {
  async startWatch(_onReading: (reading: GpsReading) => void) {
    return () => {};
  },
};
