import type { DurationUnit, DurationValue } from '../types';

export interface DurationUnitInfo {
  value: DurationUnit;
  label: string;
  singular: string;
  plural: string;
}

export const DURATION_UNITS: readonly DurationUnitInfo[] = [
  { value: 'minutes', label: 'Minutos', singular: 'minuto', plural: 'minutos' },
  { value: 'hours', label: 'Horas', singular: 'hora', plural: 'horas' },
  { value: 'days', label: 'Dias', singular: 'dia', plural: 'dias' },
  { value: 'months', label: 'Meses', singular: 'mês', plural: 'meses' },
  { value: 'years', label: 'Anos', singular: 'ano', plural: 'anos' },
];

export type PresetId = '1d' | '1w' | '1m' | '1y' | 'perm';

export interface DurationPreset {
  id: PresetId;
  label: string;
  value: DurationValue;
}

export const DURATION_PRESETS: readonly DurationPreset[] = [
  { id: '1d', label: '1 dia', value: { amount: 1, unit: 'days', permanent: false } },
  { id: '1w', label: '1 semana', value: { amount: 7, unit: 'days', permanent: false } },
  { id: '1m', label: '1 mês', value: { amount: 1, unit: 'months', permanent: false } },
  { id: '1y', label: '1 ano', value: { amount: 1, unit: 'years', permanent: false } },
  { id: 'perm', label: 'Permanente', value: { amount: 1, unit: 'days', permanent: true } },
];

export const DEFAULT_DURATION: DurationValue = { ...DURATION_PRESETS[0].value };

// Caps keep every generated expiry safely inside the representable calendar range.
export const MAX_AMOUNTS: Record<DurationUnit, number> = {
  minutes: 52_560_000,
  hours: 876_000,
  days: 36_500,
  months: 1_200,
  years: 100,
};

const UNIT_MS = {
  minutes: 60_000,
  hours: 3_600_000,
  days: 86_400_000,
} as const;

export interface DurationValidation {
  valid: boolean;
  error: string | null;
}

export function validateDuration(value: DurationValue): DurationValidation {
  if (value.permanent) return { valid: true, error: null };
  if (!DURATION_UNITS.some((u) => u.value === value.unit)) {
    return { valid: false, error: 'Unidade de duração inválida.' };
  }
  const { amount, unit } = value;
  if (!Number.isFinite(amount) || amount <= 0) {
    return { valid: false, error: 'A duração deve ser maior que zero.' };
  }
  if (!Number.isInteger(amount)) {
    return { valid: false, error: 'Use um número inteiro, sem casas decimais.' };
  }
  if (amount > MAX_AMOUNTS[unit]) {
    return { valid: false, error: 'Duração máxima permitida: 100 anos.' };
  }
  return { valid: true, error: null };
}

function addMonthsClamped(base: Date, months: number): Date {
  const result = new Date(base.getTime());
  const day = result.getDate();
  result.setDate(1);
  result.setMonth(result.getMonth() + months);
  const lastDay = new Date(result.getFullYear(), result.getMonth() + 1, 0).getDate();
  result.setDate(Math.min(day, lastDay));
  return result;
}

// Returns the ISO expiry or null for permanent keys. Throws on invalid input.
export function computeExpiresAt(value: DurationValue, fromMs: number): string | null {
  const check = validateDuration(value);
  if (!check.valid) throw new Error(check.error ?? 'Duração inválida.');
  if (value.permanent) return null;

  const base = new Date(fromMs);
  let target: Date;
  switch (value.unit) {
    case 'minutes':
      target = new Date(fromMs + value.amount * UNIT_MS.minutes);
      break;
    case 'hours':
      target = new Date(fromMs + value.amount * UNIT_MS.hours);
      break;
    case 'days':
      target = new Date(fromMs + value.amount * UNIT_MS.days);
      break;
    case 'months':
      target = addMonthsClamped(base, value.amount);
      break;
    case 'years':
      target = addMonthsClamped(base, value.amount * 12);
      break;
  }
  return target.toISOString();
}

export function describeDuration(value: DurationValue): string {
  if (value.permanent) return 'Permanente';
  const info = DURATION_UNITS.find((u) => u.value === value.unit);
  if (!info) return '—';
  if (value.unit === 'days' && value.amount === 7) return '1 semana';
  return `${value.amount} ${value.amount === 1 ? info.singular : info.plural}`;
}

export function findPresetId(value: DurationValue): PresetId | null {
  if (value.permanent) return 'perm';
  const match = DURATION_PRESETS.find(
    (preset) =>
      !preset.value.permanent &&
      preset.value.amount === value.amount &&
      preset.value.unit === value.unit,
  );
  return match ? match.id : null;
}

const pad2 = (n: number): string => String(n).padStart(2, '0');

export function formatDateParts(iso: string): { date: string; time: string } {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return { date: '—', time: '' };
  return {
    date: `${pad2(d.getDate())}/${pad2(d.getMonth() + 1)}/${d.getFullYear()}`,
    time: `${pad2(d.getHours())}:${pad2(d.getMinutes())}`,
  };
}

export function formatDateTime(iso: string): string {
  const parts = formatDateParts(iso);
  return parts.time ? `${parts.date} às ${parts.time}` : parts.date;
}

export function formatRemaining(expiresAt: string | null, nowMs: number): string {
  if (expiresAt === null) return 'Sem expiração';
  const expiresMs = Date.parse(expiresAt);
  if (!Number.isFinite(expiresMs)) return '—';
  const diff = expiresMs - nowMs;
  if (diff <= 0) return 'expirada';
  if (diff < 60_000) return 'em menos de 1 min';
  if (diff < 3_600_000) return `em ${Math.ceil(diff / 60_000)} min`;
  if (diff < 86_400_000) {
    const hours = Math.floor(diff / 3_600_000);
    const minutes = Math.floor((diff % 3_600_000) / 60_000);
    return minutes > 0 ? `em ${hours}h ${minutes}min` : `em ${hours}h`;
  }
  const days = Math.floor(diff / 86_400_000);
  return days === 1 ? 'em 1 dia' : `em ${days} dias`;
}

// Parses yyyy-mm-dd from <input type="date"> as a local calendar day.
function parseLocalDate(value: string, endOfDay: boolean): number | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const date = endOfDay
    ? new Date(year, month - 1, day, 23, 59, 59, 999)
    : new Date(year, month - 1, day, 0, 0, 0, 0);
  if (
    date.getFullYear() !== year ||
    date.getMonth() !== month - 1 ||
    date.getDate() !== day
  ) {
    return null;
  }
  return date.getTime();
}

export function parseLocalDateStart(value: string): number | null {
  return parseLocalDate(value, false);
}

export function parseLocalDateEnd(value: string): number | null {
  return parseLocalDate(value, true);
}
