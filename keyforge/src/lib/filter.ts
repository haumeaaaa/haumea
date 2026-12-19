import type { LicenseKey, SortOption, StatusFilter } from '../types';
import { formatDateParts, parseLocalDateEnd, parseLocalDateStart } from './duration';
import type { KeyView } from './license';

export interface KeyFilters {
  search: string;
  status: StatusFilter;
  sort: SortOption;
  createdFrom: string;
  createdTo: string;
}

export const DEFAULT_FILTERS: KeyFilters = {
  search: '',
  status: 'all',
  sort: 'newest',
  createdFrom: '',
  createdTo: '',
};

export function hasActiveFilters(filters: KeyFilters): boolean {
  return (
    filters.search.trim() !== '' ||
    filters.status !== 'all' ||
    filters.createdFrom !== '' ||
    filters.createdTo !== ''
  );
}

function normalizeText(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase();
}

// Everything a user might type to find a key: value, UUID, label and dates
// in both dd/mm/yyyy and ISO formats, plus human remaining text.
function haystackFor(key: LicenseKey): string {
  const created = formatDateParts(key.createdAt);
  const parts = [
    key.id,
    key.key,
    key.label,
    created.date,
    created.time,
    key.createdAt.slice(0, 10),
    key.createdAt,
  ];
  if (key.expiresAt !== null) {
    const expires = formatDateParts(key.expiresAt);
    parts.push(expires.date, expires.time, key.expiresAt.slice(0, 10), key.expiresAt);
  } else {
    parts.push('permanente sem expiracao');
  }
  if (key.usedAt !== null && key.usedAt !== undefined) {
    const used = formatDateParts(key.usedAt);
    parts.push('usada', key.usedByName, key.usedBy ?? '', used.date, used.time, key.usedAt.slice(0, 10), key.usedAt);
  }
  return normalizeText(parts.join(' '));
}

export function filterAndSortViews(views: readonly KeyView[], filters: KeyFilters): KeyView[] {
  const tokens = normalizeText(filters.search).split(/\s+/).filter(Boolean);
  const fromMs = filters.createdFrom ? parseLocalDateStart(filters.createdFrom) : null;
  const toMs = filters.createdTo ? parseLocalDateEnd(filters.createdTo) : null;

  const filtered = views.filter((view) => {
    if (filters.status !== 'all' && view.status !== filters.status) return false;
    if (fromMs !== null || toMs !== null) {
      const createdMs = Date.parse(view.key.createdAt);
      if (!Number.isFinite(createdMs)) return false;
      if (fromMs !== null && createdMs < fromMs) return false;
      if (toMs !== null && createdMs > toMs) return false;
    }
    if (tokens.length > 0) {
      const haystack = haystackFor(view.key);
      for (const token of tokens) {
        if (!haystack.includes(token)) return false;
      }
    }
    return true;
  });

  const sorted = [...filtered];
  sorted.sort((a, b) => {
    switch (filters.sort) {
      case 'newest':
        return Date.parse(b.key.createdAt) - Date.parse(a.key.createdAt);
      case 'oldest':
        return Date.parse(a.key.createdAt) - Date.parse(b.key.createdAt);
      case 'expires-soon': {
        const aExp = a.key.expiresAt === null ? Number.POSITIVE_INFINITY : Date.parse(a.key.expiresAt);
        const bExp = b.key.expiresAt === null ? Number.POSITIVE_INFINITY : Date.parse(b.key.expiresAt);
        if (aExp === bExp) return Date.parse(b.key.createdAt) - Date.parse(a.key.createdAt);
        return aExp - bExp;
      }
    }
  });
  return sorted;
}
