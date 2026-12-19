import type { StatusCounts, StatusFilter } from '../types';
import { STATUS_LABELS, STATUS_ORDER } from '../lib/license';
import { hasActiveFilters, type KeyFilters } from '../lib/filter';
import { SearchIcon, XIcon } from './Icons';

interface FilterBarProps {
  filters: KeyFilters;
  counts: StatusCounts;
  onChange: (patch: Partial<KeyFilters>) => void;
  onReset: () => void;
}

export function FilterBar({ filters, counts, onChange, onReset }: FilterBarProps) {
  const chips: { value: StatusFilter; label: string; count: number }[] = [
    { value: 'all', label: 'Todas', count: counts.total },
    ...STATUS_ORDER.map((status) => ({
      value: status as StatusFilter,
      label: STATUS_LABELS[status],
      count: counts[status],
    })),
  ];
  const active = hasActiveFilters(filters);

  return (
    <div className="filter-bar">
      <div className="filter-search-row">
        <div className="search-wrap">
          <SearchIcon width={18} height={18} className="search-icon" />
          <input
            type="search"
            className="input search-input"
            placeholder="Buscar por key, ID (UUID), rótulo, conta ou data…"
            aria-label="Buscar keys"
            value={filters.search}
            onChange={(event) => onChange({ search: event.target.value })}
          />
          {filters.search !== '' ? (
            <button
              type="button"
              className="search-clear"
              onClick={() => onChange({ search: '' })}
              aria-label="Limpar busca"
            >
              <XIcon width={15} height={15} />
            </button>
          ) : null}
        </div>

        <div className="filter-selects">
          <label className="select-field">
            <span className="sr-only">Ordenar</span>
            <select
              className="input sort-select"
              value={filters.sort}
              onChange={(event) => onChange({ sort: event.target.value as KeyFilters['sort'] })}
              aria-label="Ordenar keys"
            >
              <option value="newest">Mais recentes</option>
              <option value="oldest">Mais antigas</option>
              <option value="expires-soon">Expiram primeiro</option>
            </select>
          </label>
          <label className="date-field">
            <span className="date-field-label">Criada de</span>
            <input
              type="date"
              className="input date-input"
              value={filters.createdFrom}
              max={filters.createdTo || undefined}
              onChange={(event) => onChange({ createdFrom: event.target.value })}
            />
          </label>
          <label className="date-field">
            <span className="date-field-label">até</span>
            <input
              type="date"
              className="input date-input"
              value={filters.createdTo}
              min={filters.createdFrom || undefined}
              onChange={(event) => onChange({ createdTo: event.target.value })}
            />
          </label>
        </div>
      </div>

      <div className="filter-chips-row">
        <div className="status-chips" role="group" aria-label="Filtrar por status">
          {chips.map((chip) => {
            const selected = filters.status === chip.value;
            return (
              <button
                key={chip.value}
                type="button"
                className={`chip${selected ? ' is-active' : ''} chip-${chip.value}`}
                aria-pressed={selected}
                onClick={() => onChange({ status: chip.value })}
              >
                {chip.label}
                <span className="chip-count">{chip.count}</span>
              </button>
            );
          })}
        </div>
        {active ? (
          <button type="button" className="btn btn-ghost btn-sm reset-filters" onClick={onReset}>
            <XIcon width={14} height={14} />
            Limpar filtros
          </button>
        ) : null}
      </div>
    </div>
  );
}
