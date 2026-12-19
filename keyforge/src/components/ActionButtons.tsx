import { useEffect, useRef, useState } from 'react';
import type { LicenseKey } from '../types';
import type { KeyView } from '../lib/license';
import { copyText } from '../lib/clipboard';
import { BanIcon, CheckIcon, CopyIcon, PauseIcon, PlayIcon, RenewIcon, TrashIcon } from './Icons';

interface ActionButtonsProps {
  view: KeyView;
  variant?: 'icons' | 'labeled';
  onToggle: (id: string, active: boolean) => void;
  onRenew: (id: string) => void;
  onRevoke: (id: string) => void;
  onDelete: (id: string) => void;
}

type CopyState = 'idle' | 'ok' | 'fail';

export function ActionButtons({
  view,
  variant = 'icons',
  onToggle,
  onRenew,
  onRevoke,
  onDelete,
}: ActionButtonsProps) {
  const { key, status } = view;
  const [copyState, setCopyState] = useState<CopyState>('idle');
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    };
  }, []);

  const handleCopy = async (target: LicenseKey): Promise<void> => {
    const ok = await copyText(target.key);
    setCopyState(ok ? 'ok' : 'fail');
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => setCopyState('idle'), 1600);
  };

  const labeled = variant === 'labeled';
  const copyLabel =
    copyState === 'ok' ? 'Copiado!' : copyState === 'fail' ? 'Falhou' : 'Copiar';
  const copyTooltip = copyState === 'ok' ? 'Key copiada!' : copyState === 'fail' ? 'Não foi possível copiar' : 'Copiar key';

  const copyButton = (
    <button
      type="button"
      className={`action-btn action-copy${copyState === 'ok' ? ' is-copied' : ''}${copyState === 'fail' ? ' is-failed' : ''}`}
      onClick={() => void handleCopy(key)}
      aria-label={`Copiar key ${key.key}`}
      title={labeled ? undefined : copyTooltip}
      data-tooltip={labeled ? undefined : copyTooltip}
    >
      {copyState === 'ok' ? <CheckIcon width={16} height={16} /> : <CopyIcon width={16} height={16} />}
      {labeled ? <span>{copyLabel}</span> : null}
    </button>
  );

  let toggleButton = null;
  if (status === 'active' || status === 'used') {
    toggleButton = (
      <button
        type="button"
        className="action-btn action-pause"
        onClick={() => onToggle(key.id, false)}
        aria-label={`Desativar key ${key.key}`}
        title={labeled ? undefined : 'Desativar'}
        data-tooltip={labeled ? undefined : 'Desativar'}
      >
        <PauseIcon width={16} height={16} />
        {labeled ? <span>Desativar</span> : null}
      </button>
    );
  } else if (status === 'inactive') {
    toggleButton = (
      <button
        type="button"
        className="action-btn action-activate"
        onClick={() => onToggle(key.id, true)}
        aria-label={`Ativar key ${key.key}`}
        title={labeled ? undefined : 'Ativar'}
        data-tooltip={labeled ? undefined : 'Ativar'}
      >
        <PlayIcon width={16} height={16} />
        {labeled ? <span>Ativar</span> : null}
      </button>
    );
  } else if (status === 'expired') {
    toggleButton = (
      <button
        type="button"
        className="action-btn action-renew"
        onClick={() => onRenew(key.id)}
        aria-label={`Renovar key ${key.key}`}
        title={labeled ? undefined : 'Renovar com nova validade'}
        data-tooltip={labeled ? undefined : 'Renovar'}
      >
        <RenewIcon width={16} height={16} />
        {labeled ? <span>Renovar</span> : null}
      </button>
    );
  }

  return (
    <div className={`action-group action-group-${variant}`} role="group" aria-label="Ações da key">
      {copyButton}
      {toggleButton}
      {status !== 'revoked' ? (
        <button
          type="button"
          className="action-btn action-revoke"
          onClick={() => onRevoke(key.id)}
          aria-label={`Revogar key ${key.key}`}
          title={labeled ? undefined : 'Revogar'}
          data-tooltip={labeled ? undefined : 'Revogar'}
        >
          <BanIcon width={16} height={16} />
          {labeled ? <span>Revogar</span> : null}
        </button>
      ) : null}
      <button
        type="button"
        className="action-btn action-delete"
        onClick={() => onDelete(key.id)}
        aria-label={`Excluir key ${key.key}`}
        title={labeled ? undefined : 'Excluir permanentemente'}
        data-tooltip={labeled ? undefined : 'Excluir'}
      >
        <TrashIcon width={16} height={16} />
        {labeled ? <span>Excluir</span> : null}
      </button>
    </div>
  );
}
