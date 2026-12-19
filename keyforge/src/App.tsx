import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { DurationValue, LicenseKey } from './types';
import { describeDuration } from './lib/duration';
import { DEFAULT_FILTERS, filterAndSortViews, hasActiveFilters, type KeyFilters } from './lib/filter';
import { buildBackupFilename, buildExport, parseImport } from './lib/storage';
import { useLicenseVault, type CreateKeyResult } from './hooks/useLicenseVault';
import { useNow } from './hooks/useNow';
import { ConfirmDialog } from './components/ConfirmDialog';
import { CreateKeyPanel } from './components/CreateKeyPanel';
import { FilterBar } from './components/FilterBar';
import { Header } from './components/Header';
import { AlertIcon, SearchIcon, SparkIcon, XIcon } from './components/Icons';
import { KeyTable } from './components/KeyTable';
import { Pagination } from './components/Pagination';
import { RenewDialog } from './components/RenewDialog';
import { StatsGrid } from './components/StatsGrid';
import { ToastStack, type ToastItem, type ToastKind } from './components/ToastStack';

type ConfirmState =
  | { kind: 'revoke'; key: LicenseKey }
  | { kind: 'delete'; key: LicenseKey }
  | { kind: 'clear' }
  | null;

export default function App() {
  const nowMs = useNow(1000);
  const vault = useLicenseVault(nowMs);

  const [filters, setFilters] = useState<KeyFilters>({ ...DEFAULT_FILTERS });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [recentIds, setRecentIds] = useState<ReadonlySet<string>>(() => new Set<string>());
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [renewOpenId, setRenewOpenId] = useState<string | null>(null);

  const nextToastId = useRef(1);
  const toastTimers = useRef<Map<number, number>>(new Map());
  const recentTimers = useRef<Map<string, number>>(new Map());

  useEffect(() => {
    const timers = toastTimers.current;
    const recent = recentTimers.current;
    return () => {
      timers.forEach((id) => window.clearTimeout(id));
      recent.forEach((id) => window.clearTimeout(id));
    };
  }, []);

  const pushToast = useCallback((kind: ToastKind, message: string): void => {
    const id = nextToastId.current;
    nextToastId.current += 1;
    setToasts((prev) => [...prev.slice(-3), { id, kind, message }]);
    const timer = window.setTimeout(() => {
      toastTimers.current.delete(id);
      setToasts((prev) => prev.filter((toast) => toast.id !== id));
    }, 4200);
    toastTimers.current.set(id, timer);
  }, []);

  const dismissToast = useCallback((id: number): void => {
    const timer = toastTimers.current.get(id);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      toastTimers.current.delete(id);
    }
    setToasts((prev) => prev.filter((toast) => toast.id !== id));
  }, []);

  const markRecent = useCallback((id: string): void => {
    setRecentIds((prev) => {
      const next = new Set(prev);
      next.add(id);
      return next;
    });
    const existing = recentTimers.current.get(id);
    if (existing !== undefined) window.clearTimeout(existing);
    const timer = window.setTimeout(() => {
      recentTimers.current.delete(id);
      setRecentIds((prev) => {
        if (!prev.has(id)) return prev;
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
    }, 2600);
    recentTimers.current.set(id, timer);
  }, []);

  const handleFiltersChange = useCallback((patch: Partial<KeyFilters>): void => {
    setFilters((prev) => ({ ...prev, ...patch }));
    setPage(1);
  }, []);

  const resetFilters = useCallback((): void => {
    setFilters({ ...DEFAULT_FILTERS });
    setPage(1);
  }, []);

  const handlePageSize = useCallback((size: number): void => {
    setPageSize(size);
    setPage(1);
  }, []);

  const handleCreate = useCallback(
    (label: string, duration: DurationValue): CreateKeyResult => {
      const result = vault.createKey(label, duration);
      if (result.ok && result.key) {
        setFilters({ ...DEFAULT_FILTERS });
        setPage(1);
        markRecent(result.key.id);
        pushToast(
          'success',
          `Key ${result.key.key} criada · ${describeDuration(duration)}.`,
        );
      }
      return result;
    },
    [vault, markRecent, pushToast],
  );

  const handleToggle = useCallback(
    (id: string, active: boolean): void => {
      const result = vault.setActive(id, active);
      pushToast(result.ok ? 'success' : 'error', result.message);
    },
    [vault, pushToast],
  );

  const handleConfirmRenew = useCallback(
    (id: string, duration: DurationValue): ReturnType<typeof vault.renewKey> => {
      const result = vault.renewKey(id, duration);
      if (result.ok) pushToast('success', result.message);
      return result;
    },
    [vault, pushToast],
  );

  const handleConfirm = useCallback((): void => {
    if (confirm === null) return;
    if (confirm.kind === 'revoke') {
      const result = vault.revokeKey(confirm.key.id);
      pushToast(result.ok ? 'success' : 'error', result.message);
    } else if (confirm.kind === 'delete') {
      const result = vault.deleteKey(confirm.key.id);
      pushToast(result.ok ? 'success' : 'error', result.message);
    } else {
      const result = vault.clearAll();
      pushToast(result.ok ? 'success' : 'error', result.message);
      setFilters({ ...DEFAULT_FILTERS });
      setPage(1);
    }
    setConfirm(null);
  }, [confirm, vault, pushToast]);

  const handleExport = useCallback((): void => {
    if (vault.keys.length === 0) return;
    const payload = buildExport(vault.keys);
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = buildBackupFilename();
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    pushToast('success', `Backup exportado com ${vault.keys.length} key(s).`);
  }, [vault.keys, pushToast]);

  const handleImportFile = useCallback(
    async (file: File): Promise<void> => {
      let text: string;
      try {
        text = await file.text();
      } catch {
        pushToast('error', 'Não foi possível ler o arquivo selecionado.');
        return;
      }
      const parsed = parseImport(text);
      if (!parsed.ok) {
        pushToast('error', parsed.error);
        return;
      }
      const outcome = vault.importKeys(parsed.keys);
      pushToast(outcome.ok ? 'success' : 'error', outcome.message);
      if (outcome.ok) {
        setFilters({ ...DEFAULT_FILTERS });
        setPage(1);
      }
    },
    [vault, pushToast],
  );

  const filtered = useMemo(() => filterAndSortViews(vault.views, filters), [vault.views, filters]);
  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const rangeStart = filtered.length === 0 ? 0 : (safePage - 1) * pageSize + 1;
  const rangeEnd = Math.min(safePage * pageSize, filtered.length);
  const pageItems = useMemo(
    () => filtered.slice((safePage - 1) * pageSize, safePage * pageSize),
    [filtered, safePage, pageSize],
  );

  const renewView = useMemo(
    () => (renewOpenId === null ? null : vault.views.find((view) => view.key.id === renewOpenId) ?? null),
    [renewOpenId, vault.views],
  );

  const filtersActive = hasActiveFilters(filters);

  return (
    <div className="app-shell">
      <div className="bg-layer" aria-hidden="true">
        <span className="orb orb-1" />
        <span className="orb orb-2" />
        <span className="orb orb-3" />
        <span className="grid-lines" />
      </div>

      <Header
        total={vault.counts.total}
        official={vault.official}
        exportDisabled={vault.keys.length === 0}
        clearDisabled={vault.keys.length === 0}
        onExport={handleExport}
        onImportFile={(file) => {
          void handleImportFile(file);
        }}
        onClearAll={() => setConfirm({ kind: 'clear' })}
      />

      <main className="container">
        {vault.official.state === 'offline' || vault.official.state === 'error' ? (
          <div
            className={`banner ${vault.official.state === 'error' ? 'banner-error' : 'banner-warn'}`}
            role="status"
          >
            <AlertIcon width={18} height={18} />
            <span>
              {vault.official.state === 'offline'
                ? 'Servidor oficial do KeyForge offline. As keys alteradas agora ficam só neste navegador e não liberam o Haumea até sincronizar. Inicie o servidor com start-keyforge.cmd (ou "npm start") em apps/keyforge.'
                : `Falha ao sincronizar com o registro oficial: ${vault.official.error ?? 'erro desconhecido'}. As alterações ficam pendentes e serão reenviadas automaticamente.`}
            </span>
            <button type="button" className="banner-action" onClick={vault.retrySync}>
              Tentar agora
            </button>
          </div>
        ) : null}

        {!vault.storageOk ? (
          <div className="banner banner-error" role="alert">
            <AlertIcon width={18} height={18} />
            <span>
              Não foi possível salvar no armazenamento local (localStorage). As alterações podem ser
              perdidas ao recarregar a página.
            </span>
          </div>
        ) : null}

        {vault.initWarning ? (
          <div className="banner banner-warn" role="status">
            <AlertIcon width={18} height={18} />
            <span>{vault.initWarning}</span>
            <button
              type="button"
              className="banner-close"
              onClick={vault.dismissInitWarning}
              aria-label="Fechar aviso"
            >
              <XIcon width={15} height={15} />
            </button>
          </div>
        ) : null}

        <StatsGrid counts={vault.counts} />

        <CreateKeyPanel onCreate={handleCreate} />

        <section className="vault-panel" aria-labelledby="vault-title">
          <header className="vault-head">
            <div>
              <h2 id="vault-title" className="section-title">
                Cofre de keys
              </h2>
              <p className="section-subtitle">
                Cada key só pode ser usada uma vez: ao criar uma conta no Haumea ela fica vinculada a
                essa conta e não pode ser reutilizada. Ative, desative, renove ou revogue qualquer key.
                Keys expiradas só voltam com uma nova validade e keys revogadas são permanentes.
              </p>
            </div>
          </header>

          <FilterBar
            filters={filters}
            counts={vault.counts}
            onChange={handleFiltersChange}
            onReset={resetFilters}
          />

          {pageItems.length > 0 ? (
            <KeyTable
              views={pageItems}
              nowMs={nowMs}
              recentIds={recentIds}
              onToggle={handleToggle}
              onRenew={setRenewOpenId}
              onRevoke={(id) => {
                const target = vault.keys.find((k) => k.id === id);
                if (target) setConfirm({ kind: 'revoke', key: target });
              }}
              onDelete={(id) => {
                const target = vault.keys.find((k) => k.id === id);
                if (target) setConfirm({ kind: 'delete', key: target });
              }}
            />
          ) : (
            <div className="empty-state">
              <span className="empty-icon" aria-hidden="true">
                {filtersActive ? <SearchIcon width={26} height={26} /> : <SparkIcon width={26} height={26} />}
              </span>
              {filtersActive ? (
                <>
                  <h3>Nenhuma key encontrada</h3>
                  <p>Não há keys que correspondam à busca, ao status ou ao período selecionado.</p>
                  <button type="button" className="btn btn-primary" onClick={resetFilters}>
                    Limpar filtros
                  </button>
                </>
              ) : (
                <>
                  <h3>Seu cofre está vazio</h3>
                  <p>Gere sua primeira key no painel acima ou importe um backup JSON.</p>
                </>
              )}
            </div>
          )}

          <Pagination
            page={safePage}
            totalPages={totalPages}
            totalItems={filtered.length}
            pageSize={pageSize}
            rangeStart={rangeStart}
            rangeEnd={rangeEnd}
            onPage={setPage}
            onPageSize={handlePageSize}
          />
        </section>
      </main>

      <footer className="footer">
        <span>
          <strong>KeyForge</strong> · v1.0 ·{' '}
          {vault.official.state === 'online' && vault.official.info
            ? `registro oficial sincronizado em ${vault.official.info.registryPath}`
            : 'dados salvos somente neste navegador via localStorage'}
        </span>
        <span className="footer-keys">Presets: 1 dia · 1 semana · 1 mês · 1 ano · permanente</span>
      </footer>

      <ToastStack toasts={toasts} onDismiss={dismissToast} />

      <RenewDialog
        view={renewView}
        onClose={() => setRenewOpenId(null)}
        onConfirm={handleConfirmRenew}
      />

      <ConfirmDialog
        open={confirm !== null}
        title={
          confirm?.kind === 'revoke'
            ? 'Revogar key'
            : confirm?.kind === 'delete'
              ? 'Excluir key'
              : 'Limpar cofre'
        }
        tone="danger"
        confirmLabel={
          confirm?.kind === 'revoke'
            ? 'Revogar key'
            : confirm?.kind === 'delete'
              ? 'Excluir key'
              : 'Esvaziar cofre'
        }
        message={
          confirm?.kind === 'revoke' ? (
            <>
              A key <code className="key-value inline-code">{confirm.key.key}</code> será revogada
              permanentemente e não poderá ser reativada ou renovada.
            </>
          ) : confirm?.kind === 'delete' ? (
            <>
              A key <code className="key-value inline-code">{confirm.key.key}</code> será excluída do
              cofre. Essa ação não pode ser desfeita.
            </>
          ) : (
            <>
              {vault.counts.total.toLocaleString('pt-BR')} key(s) serão removidas do cofre. Exporte um
              backup antes se quiser guardá-las.
            </>
          )
        }
        onConfirm={handleConfirm}
        onCancel={() => setConfirm(null)}
      />
    </div>
  );
}
