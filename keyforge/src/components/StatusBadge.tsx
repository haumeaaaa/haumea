import type { KeyStatus } from '../types';
import { STATUS_LABELS } from '../lib/license';

interface StatusBadgeProps {
  status: KeyStatus;
  size?: 'sm' | 'md';
}

export function StatusBadge({ status, size = 'md' }: StatusBadgeProps) {
  return (
    <span className={`status-badge status-${status} status-${size}`} data-status={status}>
      <span className="status-dot" aria-hidden="true" />
      {STATUS_LABELS[status]}
    </span>
  );
}
