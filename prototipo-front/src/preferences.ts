export const textSizes = {
  default: 'Padrão',
  large: 'Grande',
  extraLarge: 'Extra grande',
} as const;

const defaults = {
  darkMode: false,
  highContrast: false,
  textSize: 'default' as keyof typeof textSizes,
  micSound: false,
  micVibration: false,
  gps: true,
  advancedGps: { lat: -23.48152, lng: -47.40052, interval: 8, initialDelay: 30, custom: false },
};

export type Preferences = typeof defaults;
const storageKey = 'acessibus.preferences';

export function loadPreferences(): Preferences {
  try {
    const saved: Partial<Preferences> = JSON.parse(localStorage.getItem(storageKey) ?? '{}') ?? {};
    return { ...defaults, ...saved, advancedGps: { ...defaults.advancedGps, ...saved.advancedGps } };
  } catch {
    return defaults;
  }
}

export function savePreferences(preferences: Preferences) {
  try {
    localStorage.setItem(storageKey, JSON.stringify(preferences));
  } catch {
    // Preferences still apply when browser storage is unavailable.
  }
}
