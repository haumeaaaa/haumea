import type { LicenseKey } from '../types';

export const STORAGE_KEY = 'keyforge.v1.keys';
export const CORRUPT_BACKUP_KEY = 'keyforge.v1.keys.corrupt';

const KEY_PATTERN = /^KF-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$/;
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const MAX_IMPORT_CHARS = 2_000_000;

export type LoadResult =
  | { status: 'empty' }
  | { status: 'ok'; keys: LicenseKey[]; dropped: number }
  | { status: 'corrupt' };

export function normalizeLicenseKey(raw: unknown): LicenseKey | null {
  if (typeof raw !== 'object' || raw === null) return null;
  const record = raw as Record<string, unknown>;
  const { id, key, label, createdAt, expiresAt, status, revokedAt, usedAt, usedBy, usedByName } = record;

  if (typeof id !== 'string' || !UUID_PATTERN.test(id)) return null;
  if (typeof key !== 'string') return null;
  const normalizedKey = key.trim().toUpperCase();
  if (!KEY_PATTERN.test(normalizedKey)) return null;
  if (label !== undefined && typeof label !== 'string') return null;

  if (typeof createdAt !== 'string') return null;
  const createdMs = Date.parse(createdAt);
  if (!Number.isFinite(createdMs)) return null;

  let normalizedExpiry: string | null = null;
  if (expiresAt !== null && expiresAt !== undefined) {
    if (typeof expiresAt !== 'string') return null;
    const expiresMs = Date.parse(expiresAt);
    if (!Number.isFinite(expiresMs) || expiresMs <= createdMs) return null;
    normalizedExpiry = new Date(expiresMs).toISOString();
  }

  if (status !== 'active' && status !== 'inactive' && status !== 'revoked') return null;

  let normalizedRevokedAt: string | null = null;
  if (revokedAt !== null && revokedAt !== undefined) {
    if (typeof revokedAt !== 'string') return null;
    const revokedMs = Date.parse(revokedAt);
    if (!Number.isFinite(revokedMs)) return null;
    normalizedRevokedAt = new Date(revokedMs).toISOString();
  }

  // Single-use ownership: usedAt marks the moment the key was consumed by a
  // Haumea account; usedBy is that account's UUID. Legacy records (no used
  // fields) normalize as unused.
  let normalizedUsedAt: string | null = null;
  if (usedAt !== null && usedAt !== undefined) {
    if (typeof usedAt !== 'string') return null;
    const usedMs = Date.parse(usedAt);
    if (!Number.isFinite(usedMs)) return null;
    normalizedUsedAt = new Date(usedMs).toISOString();
  }

  let normalizedUsedBy: string | null = null;
  let normalizedUsedByName = '';
  if (normalizedUsedAt !== null) {
    if (typeof usedBy !== 'string' || !UUID_PATTERN.test(usedBy.trim())) return null;
    if (usedByName !== undefined && usedByName !== null && typeof usedByName !== 'string') return null;
    normalizedUsedBy = usedBy.trim().toLowerCase();
    normalizedUsedByName = typeof usedByName === 'string' ? usedByName.trim().slice(0, 60) : '';
  }

  return {
    id: id.toLowerCase(),
    key: normalizedKey,
    label: typeof label === 'string' ? label.trim().slice(0, 60) : '',
    createdAt: new Date(createdMs).toISOString(),
    expiresAt: normalizedExpiry,
    status,
    revokedAt: status === 'revoked' ? normalizedRevokedAt : null,
    usedAt: normalizedUsedAt,
    usedBy: normalizedUsedBy,
    usedByName: normalizedUsedByName,
  };
}

function backupCorrupt(raw: string): void {
  try {
    window.localStorage.setItem(CORRUPT_BACKUP_KEY, raw);
  } catch {
    // Backup is best-effort; storage may be unavailable or full.
  }
}

export function loadKeys(): LoadResult {
  let raw: string | null;
  try {
    raw = window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return { status: 'corrupt' };
  }
  if (raw === null) return { status: 'empty' };

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    backupCorrupt(raw);
    return { status: 'corrupt' };
  }
  if (!Array.isArray(parsed)) {
    backupCorrupt(raw);
    return { status: 'corrupt' };
  }

  const keys: LicenseKey[] = [];
  const seenIds = new Set<string>();
  const seenKeys = new Set<string>();
  let dropped = 0;
  for (const item of parsed) {
    const normalized = normalizeLicenseKey(item);
    if (!normalized || seenIds.has(normalized.id) || seenKeys.has(normalized.key)) {
      dropped += 1;
      continue;
    }
    seenIds.add(normalized.id);
    seenKeys.add(normalized.key);
    keys.push(normalized);
  }

  if (parsed.length > 0 && keys.length === 0) {
    backupCorrupt(raw);
    return { status: 'corrupt' };
  }
  return { status: 'ok', keys, dropped };
}

export function saveKeys(keys: readonly LicenseKey[]): boolean {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(keys));
    return true;
  } catch {
    return false;
  }
}

export interface ExportPayload {
  app: 'keyforge';
  version: 1;
  exportedAt: string;
  count: number;
  keys: LicenseKey[];
}

export function buildExport(keys: readonly LicenseKey[]): ExportPayload {
  return {
    app: 'keyforge',
    version: 1,
    exportedAt: new Date().toISOString(),
    count: keys.length,
    keys: [...keys],
  };
}

export type ImportResult =
  | { ok: true; keys: LicenseKey[] }
  | { ok: false; error: string };

export function parseImport(text: string): ImportResult {
  if (text.length > MAX_IMPORT_CHARS) {
    return { ok: false, error: 'Arquivo muito grande (máximo de 2 MB).' };
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { ok: false, error: 'Arquivo JSON inválido.' };
  }

  let rawList: unknown[] | null = null;
  if (Array.isArray(parsed)) {
    rawList = parsed;
  } else if (typeof parsed === 'object' && parsed !== null) {
    const candidate = (parsed as { keys?: unknown }).keys;
    if (Array.isArray(candidate)) rawList = candidate;
  }
  if (rawList === null) {
    return { ok: false, error: 'Formato inválido: esperado um backup com a lista "keys".' };
  }
  if (rawList.length === 0) {
    return { ok: false, error: 'O arquivo não contém nenhuma key.' };
  }

  const keys: LicenseKey[] = [];
  const seenIds = new Set<string>();
  const seenKeys = new Set<string>();
  for (let i = 0; i < rawList.length; i += 1) {
    const normalized = normalizeLicenseKey(rawList[i]);
    if (!normalized) {
      return { ok: false, error: `Key inválida no item ${i + 1} do arquivo.` };
    }
    if (seenIds.has(normalized.id)) {
      return { ok: false, error: `UUID duplicado no item ${i + 1} do arquivo.` };
    }
    if (seenKeys.has(normalized.key)) {
      return { ok: false, error: `Key duplicada no item ${i + 1} do arquivo.` };
    }
    seenIds.add(normalized.id);
    seenKeys.add(normalized.key);
    keys.push(normalized);
  }
  return { ok: true, keys };
}

export function buildBackupFilename(date = new Date()): string {
  const pad = (n: number): string => String(n).padStart(2, '0');
  const stamp = `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}-${pad(date.getHours())}${pad(date.getMinutes())}`;
  return `keyforge-backup-${stamp}.json`;
}
