import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Location from 'expo-location';
import * as TaskManager from 'expo-task-manager';
import { Platform } from 'react-native';
import { request } from './api';
import { readToken } from './session';
import type { GpsReading } from './location.types';

type Trip = { userID: string; sessionID: string };
const task = 'acessibus-trip-position';
const key = 'acessibus.trip';
let trip: Trip | null = null;
let heading: number | null = null;
let watch: Location.LocationSubscription | undefined;
let compass: Location.LocationSubscription | undefined;
let listener: ((reading: GpsReading) => void) | undefined;
let lastSend = 0;
let pendingUpdate: AbortController | undefined;
let operation = Promise.resolve();

function reading(point: Location.LocationObject): GpsReading {
  return {
    lat: point.coords.latitude, lng: point.coords.longitude, accuracy: point.coords.accuracy, heading,
    gpsHeading: point.coords.heading !== null && point.coords.heading >= 0 ? point.coords.heading : null,
  };
}

export async function lastPosition() {
  try {
    let permission = await Location.getForegroundPermissionsAsync();
    if (!permission.granted && permission.canAskAgain) {
      permission = await Location.requestForegroundPermissionsAsync();
    }
    if (!permission.granted) return undefined;
    const known = await Location.getLastKnownPositionAsync({ maxAge: 30000, requiredAccuracy: 150 });
    if (known) return reading(known);
    let cancelTimeout = () => {};
    try {
      const current = await Promise.race([
        Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced }),
        new Promise<undefined>(resolve => {
          const timer = setTimeout(resolve, 4000);
          cancelTimeout = () => clearTimeout(timer);
        }),
      ]);
      return current ? reading(current) : undefined;
    } finally {
      cancelTimeout();
    }
  } catch {
    return undefined;
  }
}

async function publish(position: GpsReading, activeTrip: Trip, onFailure?: (message: string) => void) {
  if (trip !== activeTrip || pendingUpdate || Date.now() - lastSend < 5000) return;
  const update = new AbortController();
  pendingUpdate = update;
  lastSend = Date.now();
  try {
    const token = await readToken();
    if (token && !update.signal.aborted) {
      await request('/update-position', {
        method: 'POST', body: JSON.stringify({ ...activeTrip, ...position }), signal: update.signal,
      }, token);
    }
  } catch {
    if (!update.signal.aborted) onFailure?.('A localização foi obtida, mas não pôde ser enviada.');
  } finally {
    if (pendingUpdate === update) pendingUpdate = undefined;
  }
}

if (Platform.OS === 'android') {
  TaskManager.defineTask<{ locations: Location.LocationObject[] }>(task, async ({ data, error }) => {
    const point = data?.locations.at(-1);
    if (error || !point) return;
    const activeTrip = trip;
    if (activeTrip) {
      const position = reading(point);
      listener?.(position);
      await publish(position, activeTrip);
    } else if (await AsyncStorage.getItem(key)) {
      // A closed process no longer has the live audio socket needed for audible alerts.
      await stopTrip();
    }
  });
}

async function cleanup() {
  trip = null;
  pendingUpdate?.abort();
  pendingUpdate = undefined;
  listener = undefined;
  heading = null;
  watch?.remove();
  compass?.remove();
  watch = undefined;
  compass = undefined;
  if (Platform.OS === 'android') {
    await AsyncStorage.removeItem(key);
    if (await Location.hasStartedLocationUpdatesAsync(task)) await Location.stopLocationUpdatesAsync(task);
  }
}

export function stopTrip() {
  operation = operation.catch(() => {}).then(cleanup);
  return operation;
}

export async function enableBackgroundLocation() {
  if (Platform.OS !== 'android') return 'O acompanhamento em segundo plano está disponível no Android.';
  if (!(await Location.requestForegroundPermissionsAsync()).granted) {
    return 'Permita o acesso à localização para acompanhar a viagem.';
  }
  return (await Location.requestBackgroundPermissionsAsync()).granted
    ? 'Localização em segundo plano autorizada. A permissão será usada na próxima sessão de voz.'
    : 'A localização em segundo plano continua desativada.';
}

export function startTrip(activeTrip: Trip, onReading: (position: GpsReading) => void, onStatus: (message: string) => void) {
  operation = operation.catch(() => {}).then(async () => {
    await cleanup();
    if (Platform.OS !== 'android') return;
    if (!(await Location.getForegroundPermissionsAsync()).granted) {
      onStatus('Localização desativada. Permita o GPS para receber alertas de viagem.');
      return;
    }
    trip = activeTrip;
    listener = onReading;
    lastSend = 0;
    compass = await Location.watchHeadingAsync(value => {
      heading = value.trueHeading >= 0 ? value.trueHeading : value.magHeading;
    }).catch(() => undefined);
    const options = { accuracy: Location.Accuracy.High, timeInterval: 5000, distanceInterval: 5 };
    try {
      const background = await Location.getBackgroundPermissionsAsync();
      if (background.granted) {
        await AsyncStorage.setItem(key, JSON.stringify(activeTrip));
        await Location.startLocationUpdatesAsync(task, {
          ...options, foregroundService: {
            notificationTitle: 'AcessiBus acompanha sua viagem',
            notificationBody: 'O GPS está ativo para avisar sobre o embarque e a descida.',
            killServiceOnDestroy: true,
          },
        });
        onStatus('Localização ativa durante a viagem.');
        return;
      }
    } catch {
      // Continue in the foreground if the service could not start.
    }
    watch = await Location.watchPositionAsync(options, point => {
      const position = reading(point);
      onReading(position);
      void publish(position, activeTrip, onStatus);
    });
    onStatus('GPS ativo com o aplicativo aberto. Autorize a localização em segundo plano para usar com a tela bloqueada.');
  }).catch(() => onStatus('Não foi possível iniciar o GPS. Confira as permissões e tente novamente.'));
  return operation;
}
