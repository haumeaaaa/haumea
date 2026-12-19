import { ChevronLeftIcon, ChevronRightIcon } from './Icons';

interface PaginationProps {
  page: number;
  totalPages: number;
  totalItems: number;
  pageSize: number;
  rangeStart: number;
  rangeEnd: number;
  onPage: (page: number) => void;
  onPageSize: (size: number) => void;
}

type PageSlot = number | 'start-ellipsis' | 'end-ellipsis';

const PAGE_SIZES = [10, 25, 50, 100] as const;

function buildSlots(page: number, totalPages: number): PageSlot[] {
  if (totalPages <= 7) {
    return Array.from({ length: totalPages }, (_, index) => index + 1);
  }
  const slots: PageSlot[] = [1];
  const start = Math.max(2, page - 1);
  const end = Math.min(totalPages - 1, page + 1);
  if (start > 2) slots.push('start-ellipsis');
  for (let p = start; p <= end; p += 1) slots.push(p);
  if (end < totalPages - 1) slots.push('end-ellipsis');
  slots.push(totalPages);
  return slots;
}

export function Pagination({
  page,
  totalPages,
  totalItems,
  pageSize,
  rangeStart,
  rangeEnd,
  onPage,
  onPageSize,
}: PaginationProps) {
  const slots = buildSlots(page, totalPages);

  return (
    <div className="pagination">
      <div className="pagination-info">
        {totalItems === 0 ? (
          <span>Nenhuma key para exibir</span>
        ) : (
          <span>
            Mostrando <strong>{rangeStart.toLocaleString('pt-BR')}–{rangeEnd.toLocaleString('pt-BR')}</strong> de{' '}
            <strong>{totalItems.toLocaleString('pt-BR')}</strong>
          </span>
        )}
        <label className="page-size-field">
          <span>Por página</span>
          <select
            className="input page-size-select"
            value={pageSize}
            onChange={(event) => onPageSize(Number(event.target.value))}
            aria-label="Keys por página"
          >
            {PAGE_SIZES.map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
        </label>
      </div>

      <nav className="pagination-nav" aria-label="Paginação">
        <button
          type="button"
          className="page-btn page-arrow"
          onClick={() => onPage(page - 1)}
          disabled={page <= 1}
          aria-label="Página anterior"
        >
          <ChevronLeftIcon width={16} height={16} />
        </button>
        {slots.map((slot) =>
          typeof slot === 'number' ? (
            <button
              key={slot}
              type="button"
              className={`page-btn${slot === page ? ' is-active' : ''}`}
              onClick={() => onPage(slot)}
              aria-current={slot === page ? 'page' : undefined}
              aria-label={`Página ${slot}`}
            >
              {slot}
            </button>
          ) : (
            <span key={slot} className="page-ellipsis" aria-hidden="true">
              …
            </span>
          ),
        )}
        <button
          type="button"
          className="page-btn page-arrow"
          onClick={() => onPage(page + 1)}
          disabled={page >= totalPages}
          aria-label="Próxima página"
        >
          <ChevronRightIcon width={16} height={16} />
        </button>
      </nav>
    </div>
  );
}
