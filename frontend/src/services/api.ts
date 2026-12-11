export const API_BASE_URL =
  (process.env.EXPO_PUBLIC_API_URL ?? 'https://acessibus.org/api').replace(/\/$/, '');

export const WS_BASE_URL =
  (process.env.EXPO_PUBLIC_WS_URL ?? 'wss://acessibus.org/ws').replace(/\/$/, '');

export interface AuthUser {
  username: string;
  name: string;
}

export interface AuthResponse {
  status: string;
  token: string;
  user: AuthUser;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function request<T>(path: string, options?: RequestInit, token?: string): Promise<T> {
  const headers = new Headers(options?.headers);
  if (options?.body) headers.set('Content-Type', 'application/json');
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const controller = new AbortController();
  const abort = () => controller.abort();
  options?.signal?.addEventListener('abort', abort);
  if (options?.signal?.aborted) abort();
  const timer = setTimeout(abort, 45000);
  try {
    const response = await fetch(`${API_BASE_URL}${path}`, { ...options, headers, signal: controller.signal });
    const data = response.status === 204 ? undefined : await response.json().catch(() => undefined);
    if (!response.ok) {
      throw new ApiError(response.status, typeof data?.detail === 'string'
        ? data.detail : 'Não foi possível concluir a solicitação. Tente novamente.');
    }
    return data as T;
  } finally {
    clearTimeout(timer);
    options?.signal?.removeEventListener('abort', abort);
  }
}

export async function login(username: string, password: string): Promise<AuthResponse> {
  return request<AuthResponse>('/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
}
