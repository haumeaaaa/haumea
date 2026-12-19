import { useState, type FormEvent } from 'react';
import type { ActionResult, DurationValue } from '../types';
import type { KeyView } from '../lib/license';
import {
  DEFAULT_DURATION,
  computeExpiresAt,
  describeDuration,
  formatDateTime,
  formatRemaining,
  validateDuration,
} from '../lib/duration';
import { DurationSelector } from './DurationSelector';
import { Modal } from './Modal';

interface RenewDialogProps {
  view: KeyView | null;
  onClose: () => void;
  onConfirm: (id: string, duration: DurationValue) => ActionResult;
}

interface RenewFormProps {
  view: KeyView;
  onCancel: () => void;
  onConfirm: (id: string, duration: DurationValue) => ActionResult;
}

function RenewForm({ view, onCancel, onConfirm }: RenewFormProps) {
  const [duration, setDuration] = useState<DurationValue>({ ...DEFAULT_DURATION });
  const [error, setError] = useState<string | null>(null);
  const { key } = view;

  const checked = validateDuration(duration);
  let preview = 'Informe uma duração válida.';
  if (duration.permanent) {
    preview = 'Permanente — sem data de expiração.';
  } else if (checked.valid) {
    try {
      const iso = computeExpiresAt(duration, Date.now());
      if (iso !== null) {
        preview = `Novo vencimento: ${formatDateTime(iso)} (${formatRemaining(iso, Date.now())})`;
      }
    } catch {
      preview = 'Não foi possível calcular a nova expiração.';
    }
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const result = onConfirm(key.id, duration);
    if (!result.ok) {
      setError(result.message);
      return;
    }
    onCancel();
  };

  return (
    <form className="renew-form" onSubmit={handleSubmit} noValidate>
      <div className="renew-target">
        <span className="renew-target-label">Key selecionada</span>
        <code className="key-value">{key.key}</code>
        <span className="renew-target-info">
          {key.label ? `${key.label} · ` : ''}
          {key.expiresAt !== null
            ? `expirou em ${formatDateTime(key.expiresAt)}`
            : 'sem expiração anterior'}
        </span>
      </div>

      <p className="renew-hint">
        Keys expiradas não podem ser reativadas com a validade antiga. Escolha uma nova validade
        para renovar — a contagem começa agora e a key volta a ficar ativa.
      </p>

      <DurationSelector value={duration} onChange={setDuration} label="Nova validade" />

      <p className="renew-preview">
        <span className="renew-preview-label">Resumo:</span> {describeDuration(duration)} · {preview}
      </p>

      {error ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : null}

      <footer className="modal-actions">
        <button type="button" className="btn btn-ghost" onClick={onCancel}>
          Cancelar
        </button>
        <button type="submit" className="btn btn-primary">
          Renovar e ativar
        </button>
      </footer>
    </form>
  );
}

export function RenewDialog({ view, onClose, onConfirm }: RenewDialogProps) {
  return (
    <Modal
      open={view !== null}
      title="Renovar key expirada"
      subtitle="Defina uma nova validade para reativar esta key."
      onClose={onClose}
    >
      {view !== null ? (
        <RenewForm key={view.key.id} view={view} onCancel={onClose} onConfirm={onConfirm} />
      ) : null}
    </Modal>
  );
}
