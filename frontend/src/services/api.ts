export const API_BASE_URL =
  process.env.EXPO_PUBLIC_API_URL ?? 'https://acessibus.org/api';

export const WS_BASE_URL =
  process.env.EXPO_PUBLIC_WS_URL ?? 'wss://acessibus.org/ws';

export interface AuthUser {
  username: string;
  name: string;
}

export interface AuthResponse {
  status: string;
  token: string;
  user: AuthUser;
}

export async function login(username: string, password: string): Promise<AuthResponse> {
  const res = await fetch(`${API_BASE_URL}/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.detail || 'Credenciais inválidas.');
  }
  return data as AuthResponse;
}
