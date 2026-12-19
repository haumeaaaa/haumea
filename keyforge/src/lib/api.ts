import type { LicenseKey } from '../types';

export interface OfficialServerInfo {
  ok: boolean;
  app: string;
  version: number;
  registryPath: string;
  count: number;
  updatedAt: string | null;
}

export interface OfficialPushResult {
  ok: boolean;
  count: number;
  updatedAt: string;
}

async function requestJson<T>(url: string, init?: RequestInit, timeoutMs = 3000): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(url, {
      ...init,
      signal: controller.signal,
      headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    });
    const payload = (await response.json().catch(() => null)) as unknown;
    if (!response.ok) {
      let message = `HTTP ${response.status}`;
      if (payload && typeof payload === 'object' && 'error' in payload) {
        const raw = (payload as { error?: unknown }).error;
        if (typeof raw === 'string') message = raw;
      }
      throw new Error(message);
    }
    return payload as T;
  } finally {
    window.clearTimeout(timer);
  }
}

// The standalone static build runs without the official server; in that case
// the vault falls back to localStorage. With `npm start` the server answers
// and the registry becomes the shared source of truth with Haumea.
export async function detectOfficialServer(): Promise<OfficialServerInfo | null> {
  try {
    const info = await requestJson<OfficialServerInfo>('/api/health', { method: 'GET' }, 1500);
    if (info && info.ok === true && info.app === 'keyforge') return info;
    return null;
  } catch {
    return null;
  }
}

export async function fetchOfficialKeys(): Promise<LicenseKey[]> {
  const data = await requestJson<{ keys: LicenseKey[] }>('/api/keys', { method: 'GET' });
  return Array.isArray(data.keys) ? data.keys : [];
}

export async function pushOfficialKeys(keys: readonly LicenseKey[]): Promise<OfficialPushResult> {
  return requestJson<OfficialPushResult>(
    '/api/keys',
    { method: 'PUT', body: JSON.stringify({ keys }) },
    8000,
  );
}
