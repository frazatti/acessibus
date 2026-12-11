import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

const key = 'acessibus.session';
let webToken: string | null = null;

export function readToken() {
  return Platform.OS === 'web' ? Promise.resolve(webToken) : SecureStore.getItemAsync(key);
}

export async function writeToken(token: string | null) {
  if (Platform.OS === 'web') {
    webToken = token;
  } else if (token) {
    await SecureStore.setItemAsync(key, token);
  } else {
    await SecureStore.deleteItemAsync(key);
  }
}
