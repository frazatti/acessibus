import type { GpsReading } from './location.types';

export interface AudioSessionCallbacks {
  onError?: (err: Error) => void;
}

export interface LiveAudioDriver {
  start(wsUrl: string, token: string, callbacks?: AudioSessionCallbacks): Promise<void>;
  beginTurn(): Promise<void>;
  endTurn(): Promise<void>;
  stop(): Promise<void>;
  updateLocation(reading: GpsReading): void;
  beep(started: boolean): void;
}
