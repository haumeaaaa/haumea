import type { LicenseKey } from '../types';
import { generateKeyString, generateUuid } from './keygen';

const HOUR = 3_600_000;
const DAY = 86_400_000;

function iso(ms: number): string {
  return new Date(ms).toISOString();
}

// First-run demo dataset so every dashboard state is visible right away.
// After the user clears the vault, nothing is re-seeded.
export function createSeedKeys(nowMs: number): LicenseKey[] {
  return [
    {
      id: generateUuid(),
      key: generateKeyString(),
      label: 'Teste rápido',
      createdAt: iso(nowMs - HOUR),
      expiresAt: iso(nowMs + 5 * HOUR),
      status: 'active',
      revokedAt: null,
      usedAt: null,
      usedBy: null,
      usedByName: '',
    },
    {
      id: generateUuid(),
      key: generateKeyString(),
      label: 'Servidor principal',
      createdAt: iso(nowMs - 2 * DAY),
      expiresAt: iso(nowMs + 28 * DAY),
      status: 'active',
      revokedAt: null,
      usedAt: null,
      usedBy: null,
      usedByName: '',
    },
    {
      id: generateUuid(),
      key: generateKeyString(),
      label: 'Conta pausada',
      createdAt: iso(nowMs - 5 * DAY),
      expiresAt: iso(nowMs + 9 * DAY),
      status: 'inactive',
      revokedAt: null,
      usedAt: null,
      usedBy: null,
      usedByName: '',
    },
    {
      id: generateUuid(),
      key: generateKeyString(),
      label: 'Chargeback',
      createdAt: iso(nowMs - 12 * DAY),
      expiresAt: iso(nowMs + 20 * DAY),
      status: 'revoked',
      revokedAt: iso(nowMs - 3 * DAY),
      usedAt: null,
      usedBy: null,
      usedByName: '',
    },
    {
      id: generateUuid(),
      key: generateKeyString(),
      label: 'Licença antiga',
      createdAt: iso(nowMs - 40 * DAY),
      expiresAt: iso(nowMs - 10 * DAY),
      status: 'active',
      revokedAt: null,
      usedAt: null,
      usedBy: null,
      usedByName: '',
    },
    {
      id: generateUuid(),
      key: generateKeyString(),
      label: 'Cliente VIP',
      createdAt: iso(nowMs - 45 * DAY),
      expiresAt: null,
      status: 'active',
      revokedAt: null,
      usedAt: iso(nowMs - 20 * DAY),
      usedBy: '4f0c2d2e-6a1b-4c3d-8e9f-0a1b2c3d4e5f',
      usedByName: 'maria',
    },
  ];
}
