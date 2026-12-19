import type { KeyStatus, LicenseKey, StatusCounts } from '../types';

export const STATUS_LABELS: Record<KeyStatus, string> = {
  active: 'Ativa',
  inactive: 'Inativa',
  used: 'Usada',
  expired: 'Expirada',
  revoked: 'Revogada',
};

export const STATUS_ORDER: readonly KeyStatus[] = ['active', 'inactive', 'used', 'expired', 'revoked'];

export interface KeyView {
  key: LicenseKey;
  status: KeyStatus;
}

// Expiry is derived from the clock so a key turns "expired" in real time
// even while the app stays open. Revocation is terminal. A key consumed by a
// Haumea account is "used" and can never be redeemed again; deactivating it
// shows "inactive", revoking or expiring still wins over "used".
export function effectiveStatus(key: LicenseKey, nowMs: number): KeyStatus {
  if (key.status === 'revoked') return 'revoked';
  if (key.expiresAt !== null) {
    const expiresMs = Date.parse(key.expiresAt);
    if (Number.isFinite(expiresMs) && expiresMs <= nowMs) return 'expired';
  }
  if (key.status === 'inactive') return 'inactive';
  if (key.usedAt !== null && key.usedAt !== undefined) return 'used';
  return 'active';
}

export function toKeyViews(keys: readonly LicenseKey[], nowMs: number): KeyView[] {
  return keys.map((key) => ({ key, status: effectiveStatus(key, nowMs) }));
}

export function summarize(views: readonly KeyView[]): StatusCounts {
  const counts: StatusCounts = {
    total: views.length,
    active: 0,
    inactive: 0,
    expired: 0,
    revoked: 0,
    used: 0,
  };
  for (const view of views) counts[view.status] += 1;
  return counts;
}
