import { useId, useState, type FormEvent } from 'react';
import type { DurationValue } from '../types';
import {
  DEFAULT_DURATION,
  computeExpiresAt,
  describeDuration,
  formatDateTime,
  validateDuration,
} from '../lib/duration';
import type { CreateKeyResult } from '../hooks/useLicenseVault';
import { DurationSelector } from './DurationSelector';
import { PlusIcon, SparkIcon, TagIcon } from './Icons';

interface CreateKeyPanelProps {
  onCreate: (label: string, duration: DurationValue) => CreateKeyResult;
}

export function CreateKeyPanel({ onCreate }: CreateKeyPanelProps) {
  const labelId = useId();
  const [label, setLabel] = useState('');
  const [duration, setDuration] = useState<DurationValue>({ ...DEFAULT_DURATION });
  const [error, setError] = useState<string | null>(null);
  const [pulse, setPulse] = useState(0);

  const validation = validateDuration(duration);
  let previewText = 'Informe uma duração válida para ver quando a key expira.';
  let previewTone = 'neutral';
  if (duration.permanent) {
    previewText = 'Permanente — a key nunca expira.';
    previewTone = 'perm';
  } else if (validation.valid) {
    try {
      const iso = computeExpiresAt(duration, Date.now());
      if (iso !== null) {
        previewText = `Expira em ${formatDateTime(iso)}`;
        previewTone = 'ok';
      }
    } catch {
      previewText = 'Não foi possível calcular a expiração.';
      previewTone = 'neutral';
    }
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const result = onCreate(label, duration);
    if (!result.ok) {
      setError(result.message);
      return;
    }
    setError(null);
    setLabel('');
    setPulse((value) => value + 1);
  };

  return (
    <section className="create-panel" aria-labelledby="create-panel-title">
      <div className="create-glow" aria-hidden="true" />
      <header className="create-head">
        <div className="create-title-wrap">
          <span className="create-icon" aria-hidden="true">
            <SparkIcon width={20} height={20} />
          </span>
          <div>
            <h2 id="create-panel-title" className="section-title">
              Gerar nova key
            </h2>
            <p className="section-subtitle">
              Escolha um preset ou defina qualquer duração em minutos, horas, dias, meses ou anos.
            </p>
          </div>
        </div>
        <span className="create-badge">Kuiper Vault</span>
      </header>

      <form className="create-form" onSubmit={handleSubmit} noValidate>
        <DurationSelector value={duration} onChange={setDuration} />

        <div className="create-row">
          <div className="field create-label-field">
            <label htmlFor={labelId} className="field-label">
              Rótulo <span className="field-optional">(opcional)</span>
            </label>
            <div className="label-input-wrap">
              <TagIcon width={16} height={16} className="input-icon" />
              <input
                id={labelId}
                className="input label-input"
                type="text"
                maxLength={60}
                placeholder="Ex.: Cliente VIP, teste de 2 horas…"
                value={label}
                onChange={(event) => setLabel(event.target.value)}
              />
            </div>
          </div>

          <div className="create-actions">
            <div className={`create-preview preview-${previewTone}`} aria-live="polite">
              <span className="create-preview-duration">{describeDuration(duration)}</span>
              <span className="create-preview-text">{previewText}</span>
            </div>
            <button key={pulse} type="submit" className={`btn btn-primary btn-create${pulse > 0 ? ' pulse' : ''}`}>
              <PlusIcon width={18} height={18} />
              Gerar key
            </button>
          </div>
        </div>

        {error ? (
          <p className="field-error" role="alert">
            {error}
          </p>
        ) : null}
      </form>
    </section>
  );
}
