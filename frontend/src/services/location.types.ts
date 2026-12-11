export interface GpsReading {
  lat: number;
  lng: number;
  accuracy: number | null;
  heading: number | null;
  gpsHeading: number | null;
}
