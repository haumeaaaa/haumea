import type { KeyView } from '../lib/license';
import { formatDateParts, formatRemaining } from '../lib/duration';
import { useMediaQuery } from '../hooks/useMediaQuery';
import { ActionButtons } from './ActionButtons';
import { KeyCard } from './KeyCard';
import { StatusBadge } from './StatusBadge';

interface KeyTableProps {
  views: readonly KeyView[];
  nowMs: number;
  recentIds: ReadonlySet<string>;
  onToggle: (id: string, active: boolean) => void;
  onRenew: (id: string) => void;
  onRevoke: (id: string) => void;
  onDelete: (id: string) => void;
}

function expirySub(view: KeyView, nowMs: number): string {
  if (view.status === 'revoked') return 'acesso bloqueado';
  if (view.status === 'expired') return 'expirada';
  return formatRemaining(view.key.expiresAt, nowMs);
}

function ownerSub(view: KeyView): string | null {
  const { key } = view;
  if (key.usedAt === null || key.usedAt === undefined) return null;
  const used = formatDateParts(key.usedAt);
  const name = key.usedByName || 'conta';
  return `usada por ${name} · ${used.date}`;
}

export function KeyTable({ views, nowMs, recentIds, onToggle, onRenew, onRevoke, onDelete }: KeyTableProps) {
  const isMobile = useMediaQuery('(max-width: 940px)');

  if (isMobile) {
    return (
      <div className="key-card-list">
        {views.map((view) => (
          <KeyCard
            key={view.key.id}
            view={view}
            nowMs={nowMs}
            isNew={recentIds.has(view.key.id)}
            onToggle={onToggle}
            onRenew={onRenew}
            onRevoke={onRevoke}
            onDelete={onDelete}
          />
        ))}
      </div>
    );
  }

  return (
    <div className="table-wrap">
      <table className="key-table">
        <thead>
          <tr>
            <th scope="col">Key / ID</th>
            <th scope="col">Rótulo</th>
            <th scope="col">Status</th>
            <th scope="col">Criada em</th>
            <th scope="col">Expira em</th>
            <th scope="col" className="col-actions">
              Ações
            </th>
          </tr>
        </thead>
        <tbody>
          {views.map((view) => {
            const { key, status } = view;
            const created = formatDateParts(key.createdAt);
            const expires = key.expiresAt === null ? null : formatDateParts(key.expiresAt);
            return (
              <tr key={key.id} className={recentIds.has(key.id) ? 'is-new' : undefined}>
                <td>
                  <div className="key-cell">
                    <code className="key-value">{key.key}</code>
                    <span className="mono id-value" title={`UUID: ${key.id}`}>
                      {key.id}
                    </span>
                  </div>
                </td>
                <td>
                  {key.label ? (
                    <span className="label-chip">{key.label}</span>
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
                <td>
                  <div className="status-cell">
                    <StatusBadge status={status} size="sm" />
                    <span className={`status-sub status-sub-${status}`}>{expirySub(view, nowMs)}</span>
                    {ownerSub(view) !== null ? (
                      <span className="owner-sub" title={`Vinculada à conta ${key.usedByName || 'sem nome'}`}>
                        {ownerSub(view)}
                      </span>
                    ) : null}
                  </div>
                </td>
                <td>
                  <div className="date-cell">
                    <span>{created.date}</span>
                    <span className="date-time">{created.time}</span>
                  </div>
                </td>
                <td>
                  {expires === null ? (
                    <span className="perm-text">Permanente</span>
                  ) : (
                    <div className="date-cell">
                      <span>{expires.date}</span>
                      <span className="date-time">{expires.time}</span>
                    </div>
                  )}
                </td>
                <td>
                  <ActionButtons
                    view={view}
                    variant="icons"
                    onToggle={onToggle}
                    onRenew={onRenew}
                    onRevoke={onRevoke}
                    onDelete={onDelete}
                  />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
