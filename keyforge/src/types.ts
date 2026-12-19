export type StoredStatus = 'active' | 'inactive' | 'revoked';

export type KeyStatus = 'active' | 'inactive' | 'expired' | 'revoked' | 'used';

export type DurationUnit = 'minutes' | 'hours' | 'days' | 'months' | 'years';

export interface DurationValue {
  amount: number;
  unit: DurationUnit;
  permanent: boolean;
}

export interface LicenseKey {
  id: string;
  key: string;
  label: string;
  createdAt: string;
  expiresAt: string | null;
  status: StoredStatus;
  revokedAt?: string | null;
  usedAt: string | null;
  usedBy: string | null;
  usedByName: string;
}

export type StatusFilter = 'all' | KeyStatus;

export type SortOption = 'newest' | 'oldest' | 'expires-soon';

export interface StatusCounts {
  total: number;
  active: number;
  inactive: number;
  expired: number;
  revoked: number;
  used: number;
}

export interface ActionResult {
  ok: boolean;
  message: string;
}
