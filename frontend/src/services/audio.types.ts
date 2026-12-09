export interface AudioSessionCallbacks {
  onStatus?: (status: string) => void;
  onError?: (err: Error) => void;
}

export interface LiveAudioDriver {
  start(wsUrl: string, callbacks?: AudioSessionCallbacks): Promise<void>;
  beginTurn(): void;
  endTurn(): void;
  stop(): Promise<void>;
}
