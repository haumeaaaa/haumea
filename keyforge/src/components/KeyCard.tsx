import type { KeyView } from '../lib/license';
import { formatDateParts, formatRemaining } from '../lib/duration';
import { ActionButtons } from './ActionButtons';
import { StatusBadge } from './StatusBadge';

interface KeyCardProps {
  view: KeyView;
  nowMs: number;
  isNew: boolean;
  onToggle: (id: string, active: boolean) => void;
  onRenew: (id: string) => void;
  onRevoke: (id: string) => void;
  onDelete: (id: string) => void;
}

function shortDateTime(iso: string | null): { date: string; time: string } {
  if (iso === null) return { date: 'Permanente', time: '' };
  return formatDateParts(iso);
}

export function KeyCard({ view, nowMs, isNew, onToggle, onRenew, onRevoke, onDelete }: KeyCardProps) {
  const { key, status } = view;
  const created = formatDateParts(key.createdAt);
  const expires = shortDateTime(key.expiresAt);
  const used = key.usedAt !== null && key.usedAt !== undefined ? shortDateTime(key.usedAt) : null;
  const remaining =
    status === 'revoked'
      ? 'Revogada'
      : status === 'expired'
        ? 'Expirada'
        : formatRemaining(key.expiresAt, nowMs);

  return (
    <article className={`key-card${isNew ? ' is-new' : ''}`} aria-label={`Key ${key.key}`}>
      <header className="key-card-head">
        <code className="key-value">{key.key}</code>
        <StatusBadge status={status} size="sm" />
      </header>

      <p className="key-card-id">
        <span className="key-card-id-label">ID</span>
        <span className="mono id-value">{key.id}</span>
      </p>

      <dl className="key-card-meta">
        <div>
          <dt>Rótulo</dt>
          <dd>{key.label || '—'}</dd>
        </div>
        <div>
          <dt>Criada em</dt>
          <dd>
            {created.date}
            {created.time ? <span className="meta-time"> · {created.time}</span> : null}
          </dd>
        </div>
        <div>
          <dt>Expira em</dt>
          <dd>
            {key.expiresAt === null ? (
              <span className="perm-text">Permanente</span>
            ) : (
              <>
                {expires.date}
                {expires.time ? <span className="meta-time"> · {expires.time}</span> : null}
              </>
            )}
          </dd>
        </div>
        <div>
          <dt>Validade</dt>
          <dd className={`remaining remaining-${status}`}>{remaining}</dd>
        </div>
        {used !== null ? (
          <div>
            <dt>Conta</dt>
            <dd>
              {key.usedByName || '—'}
              <span className="meta-time">
                {' '}
                · {used.date}
                {used.time ? ` ${used.time}` : ''}
              </span>
            </dd>
          </div>
        ) : null}
      </dl>

      <footer className="key-card-actions">
        <ActionButtons
          view={view}
          variant="labeled"
          onToggle={onToggle}
          onRenew={onRenew}
          onRevoke={onRevoke}
          onDelete={onDelete}
        />
      </footer>
    </article>
  );
}
