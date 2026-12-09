export interface GpsReading {
  lat: number;
  lng: number;
  accuracy: number | null;
  heading: number | null;
}

export interface LocationDriver {
  startWatch(onReading: (reading: GpsReading) => void): Promise<() => void>;
}
