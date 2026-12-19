import { useRef } from 'react';
import type { OfficialSync } from '../hooks/useLicenseVault';
import { DownloadIcon, KeyIcon, TrashIcon, UploadIcon } from './Icons';

interface HeaderProps {
  total: number;
  official: OfficialSync;
  exportDisabled: boolean;
  clearDisabled: boolean;
  onExport: () => void;
  onImportFile: (file: File) => void;
  onClearAll: () => void;
}

function officialLabel(official: OfficialSync): string {
  switch (official.state) {
    case 'online':
      return 'Registro oficial';
    case 'connecting':
      return 'Verificando registro…';
    case 'error':
      return 'Sync pendente';
    default:
      return 'Modo local';
  }
}

function officialTitle(official: OfficialSync): string {
  if (official.state === 'online' && official.info) {
    return `Sincronizado com ${official.info.registryPath} · ${official.info.count} key(s) no registro oficial`;
  }
  if (official.state === 'error' && official.error) {
    return `Falha ao sincronizar: ${official.error}`;
  }
  if (official.state === 'offline') {
    return 'Servidor oficial offline (start-keyforge.cmd ou npm start em apps/keyforge) — as keys não liberam o Haumea até sincronizar';
  }
  return 'Conectando ao servidor oficial do KeyForge';
}

export function Header({ total, official, exportDisabled, clearDisabled, onExport, onImportFile, onClearAll }: HeaderProps) {
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  return (
    <header className="topbar">
      <div className="topbar-inner">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <KeyIcon width={24} height={24} />
          </span>
          <div className="brand-text">
            <h1 className="brand-name">
              Key<span>Forge</span>
            </h1>
            <p className="brand-tag">License Control Deck · {total.toLocaleString('pt-BR')} key(s)</p>
          </div>
        </div>

        <div className="topbar-actions">
          <span
            className={`official-pill is-${official.state}`}
            title={officialTitle(official)}
            role="status"
          >
            <span className="official-dot" aria-hidden="true" />
            <span>{officialLabel(official)}</span>
          </span>
          <button type="button" className="btn btn-ghost" onClick={onExport} disabled={exportDisabled}>
            <DownloadIcon width={17} height={17} />
            <span>Exportar backup</span>
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => fileInputRef.current?.click()}
          >
            <UploadIcon width={17} height={17} />
            <span>Importar backup</span>
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-ghost-danger"
            onClick={onClearAll}
            disabled={clearDisabled}
          >
            <TrashIcon width={17} height={17} />
            <span>Limpar cofre</span>
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".json,application/json"
            className="sr-only"
            aria-hidden="true"
            tabIndex={-1}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) onImportFile(file);
              event.target.value = '';
            }}
          />
        </div>
      </div>
    </header>
  );
}
