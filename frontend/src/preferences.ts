import AsyncStorage from '@react-native-async-storage/async-storage';

export const sizes = { standard: 'Padrão', large: 'Grande', extraLarge: 'Extra grande' } as const;
export const defaults = {
  dark: false,
  contrast: false,
  size: 'standard' as keyof typeof sizes,
  micSound: false,
  micVibration: false,
  gps: true,
};
export type Preferences = typeof defaults;
const key = 'acessibus.preferences';

export async function readPreferences(): Promise<Preferences> {
  return { ...defaults, ...JSON.parse(await AsyncStorage.getItem(key) ?? '{}') };
}

export function writePreferences(value: Preferences) {
  return AsyncStorage.setItem(key, JSON.stringify(value));
}
