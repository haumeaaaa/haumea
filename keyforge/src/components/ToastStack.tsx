import { AlertIcon, CheckIcon, SparkIcon, XIcon } from './Icons';

export type ToastKind = 'success' | 'error' | 'info';

export interface ToastItem {
  id: number;
  kind: ToastKind;
  message: string;
}

interface ToastStackProps {
  toasts: readonly ToastItem[];
  onDismiss: (id: number) => void;
}

export function ToastStack({ toasts, onDismiss }: ToastStackProps) {
  return (
    <div className="toast-stack" aria-live="polite" aria-atomic="false">
      {toasts.map((toast) => (
        <div key={toast.id} className={`toast toast-${toast.kind}`} role={toast.kind === 'error' ? 'alert' : 'status'}>
          <span className="toast-icon" aria-hidden="true">
            {toast.kind === 'success' ? (
              <CheckIcon width={16} height={16} />
            ) : toast.kind === 'error' ? (
              <AlertIcon width={16} height={16} />
            ) : (
              <SparkIcon width={16} height={16} />
            )}
          </span>
          <span className="toast-message">{toast.message}</span>
          <button
            type="button"
            className="toast-close"
            onClick={() => onDismiss(toast.id)}
            aria-label="Fechar aviso"
          >
            <XIcon width={14} height={14} />
          </button>
        </div>
      ))}
    </div>
  );
}
