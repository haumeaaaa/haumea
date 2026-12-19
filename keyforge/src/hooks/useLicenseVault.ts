import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ActionResult, DurationValue, LicenseKey } from '../types';
import {
  detectOfficialServer,
  fetchOfficialKeys,
  pushOfficialKeys,
  type OfficialServerInfo,
} from '../lib/api';
import { computeExpiresAt, validateDuration } from '../lib/duration';
import { generateKeyString, generateUuid } from '../lib/keygen';
import { effectiveStatus, summarize, toKeyViews, type KeyView } from '../lib/license';
import { createSeedKeys } from '../lib/seed';
import { loadKeys, normalizeLicenseKey, saveKeys } from '../lib/storage';

export interface CreateKeyResult extends ActionResult {
  key?: LicenseKey;
}

export interface ImportOutcome extends ActionResult {
  added?: number;
  skipped?: number;
}

export type OfficialState = 'connecting' | 'online' | 'offline' | 'error';

export interface OfficialSync {
  state: OfficialState;
  info: OfficialServerInfo | null;
  error: string | null;
  lastSyncAt: number | null;
}

interface VaultInit {
  keys: LicenseKey[];
  warning: string | null;
  storageOk: boolean;
}

const RETRY_INTERVAL_MS = 4000;

function seedVault(): LicenseKey[] {
  return createSeedKeys(Date.now());
}

function initVault(): VaultInit {
  const loaded = loadKeys();
  if (loaded.status === 'empty') {
    return { keys: seedVault(), warning: null, storageOk: true };
  }
  if (loaded.status === 'corrupt') {
    return {
      keys: seedVault(),
      warning: 'Os dados salvos estavam corrompidos. Um backup foi preservado e o cofre foi reiniciado com dados de exemplo.',
      storageOk: true,
    };
  }
  return {
    keys: loaded.keys,
    warning:
      loaded.dropped > 0
        ? `${loaded.dropped} registro(s) inválido(s) foram descartados ao carregar o cofre.`
        : null,
    storageOk: true,
  };
}

export interface LicenseVault {
  keys: LicenseKey[];
  views: KeyView[];
  counts: ReturnType<typeof summarize>;
  storageOk: boolean;
  initWarning: string | null;
  dismissInitWarning: () => void;
  official: OfficialSync;
  retrySync: () => void;
  createKey: (label: string, duration: DurationValue) => CreateKeyResult;
  setActive: (id: string, active: boolean) => ActionResult;
  renewKey: (id: string, duration: DurationValue) => ActionResult;
  revokeKey: (id: string) => ActionResult;
  deleteKey: (id: string) => ActionResult;
  clearAll: () => ActionResult;
  importKeys: (incoming: readonly LicenseKey[]) => ImportOutcome;
}

export function useLicenseVault(nowMs: number): LicenseVault {
  const [initial] = useState<VaultInit>(initVault);
  const [keys, setKeys] = useState<LicenseKey[]>(initial.keys);
  const [storageOk, setStorageOk] = useState<boolean>(initial.storageOk);
  const [initWarning, setInitWarning] = useState<string | null>(initial.warning);
  const [official, setOfficial] = useState<OfficialSync>({
    state: 'connecting',
    info: null,
    error: null,
    lastSyncAt: null,
  });
  const keysRef = useRef<LicenseKey[]>(keys);
  const officialStateRef = useRef<OfficialState>('connecting');
  officialStateRef.current = official.state;

  // Sync bookkeeping. The official server is the shared registry Haumea reads;
  // localStorage stays as an offline cache so the UI never blocks on the network.
  const aliveRef = useRef(true);
  const suppressPushRef = useRef(false);
  const firstKeysEffectRef = useRef(true);
  const localDirtyRef = useRef(false);
  const dirtyCounterRef = useRef(0);
  const pushingRef = useRef(false);
  const pushAgainRef = useRef(false);
  const pullingRef = useRef(false);

  useEffect(() => {
    const ok = saveKeys(keys);
    setStorageOk((prev) => (prev === ok ? prev : ok));
  }, [keys]);

  const commit = useCallback((next: LicenseKey[], dirty = true): void => {
    keysRef.current = next;
    if (dirty) {
      dirtyCounterRef.current += 1;
      localDirtyRef.current = true;
    } else {
      localDirtyRef.current = false;
      dirtyCounterRef.current = 0;
    }
    setKeys(next);
  }, []);

  const pushLatest = useCallback(async (): Promise<void> => {
    if (!aliveRef.current) return;
    if (pushingRef.current) {
      pushAgainRef.current = true;
      return;
    }
    pushingRef.current = true;
    try {
      let keepPushing = true;
      while (keepPushing) {
        keepPushing = false;
        const targetSeq = dirtyCounterRef.current;
        try {
          const result = await pushOfficialKeys(keysRef.current);
          if (!aliveRef.current) return;
          if (dirtyCounterRef.current === targetSeq) {
            localDirtyRef.current = false;
          }
          setOfficial((prev) => ({
            state: 'online',
            info: prev.info
              ? { ...prev.info, count: result.count, updatedAt: result.updatedAt }
              : prev.info,
            error: null,
            lastSyncAt: Date.now(),
          }));
          if (pushAgainRef.current || dirtyCounterRef.current !== targetSeq) {
            pushAgainRef.current = false;
            keepPushing = true;
          }
        } catch (error) {
          if (!aliveRef.current) return;
          localDirtyRef.current = true;
          const message =
            error instanceof Error ? error.message : 'Falha ao sincronizar com o registro oficial.';
          setOfficial((prev) => ({ ...prev, state: 'error', error: message }));
          return;
        }
      }
    } finally {
      pushingRef.current = false;
    }
  }, []);

  // While online and clean, poll the registry so key state changed elsewhere
  // (for example a key consumed by a Haumea account) shows up live.
  const pullLatest = useCallback(async (): Promise<void> => {
    if (!aliveRef.current || pullingRef.current || pushingRef.current) return;
    if (localDirtyRef.current) return;
    pullingRef.current = true;
    try {
      const remote = await fetchOfficialKeys();
      if (!aliveRef.current) return;
      if (localDirtyRef.current || pushingRef.current) return;
      const normalized = remote
        .map((item) => normalizeLicenseKey(item))
        .filter((item): item is LicenseKey => item !== null);
      // An empty registry is never allowed to wipe the local vault; same rule
      // as the initial handshake (local vault gets published instead).
      if (normalized.length === 0) return;
      if (JSON.stringify(normalized) === JSON.stringify(keysRef.current)) return;
      suppressPushRef.current = true;
      commit(normalized, false);
      setOfficial((prev) => ({ ...prev, state: 'online', error: null, lastSyncAt: Date.now() }));
    } catch {
      if (!aliveRef.current) return;
      setOfficial((prev) => (prev.state === 'online' ? { ...prev, state: 'offline', error: null } : prev));
    } finally {
      pullingRef.current = false;
    }
  }, [commit]);

  const connect = useCallback(async (): Promise<void> => {
    if (!aliveRef.current) return;
    try {
      const info = await detectOfficialServer();
      if (!aliveRef.current) return;
      if (!info) {
        setOfficial((prev) => ({ ...prev, state: 'offline', error: null }));
        return;
      }
      if (localDirtyRef.current) {
        setOfficial((prev) => ({ ...prev, state: 'online', info, error: null }));
        await pushLatest();
        return;
      }
      const remote = await fetchOfficialKeys();
      if (!aliveRef.current) return;
      // Local edits made while the request was in flight win over the pull.
      if (localDirtyRef.current) {
        setOfficial({ state: 'online', info, error: null, lastSyncAt: Date.now() });
        await pushLatest();
        return;
      }
      const normalized = remote
        .map((item) => normalizeLicenseKey(item))
        .filter((item): item is LicenseKey => item !== null);
      if (normalized.length > 0) {
        suppressPushRef.current = true;
        commit(normalized, false);
        setOfficial({ state: 'online', info, error: null, lastSyncAt: Date.now() });
        return;
      }
      // First run: the registry is still empty, so publish the local vault.
      setOfficial({ state: 'online', info, error: null, lastSyncAt: Date.now() });
      await pushLatest();
    } catch (error) {
      if (!aliveRef.current) return;
      const message =
        error instanceof Error ? error.message : 'Falha ao conectar ao registro oficial.';
      setOfficial((prev) => ({
        ...prev,
        state: prev.info ? 'error' : 'offline',
        error: prev.info ? message : null,
      }));
    }
  }, [commit, pushLatest]);

  useEffect(() => {
    aliveRef.current = true;
    void connect();
    const timer = window.setInterval(() => {
      if (officialStateRef.current !== 'online') {
        void connect();
      } else if (localDirtyRef.current) {
        void pushLatest();
      } else {
        void pullLatest();
      }
    }, RETRY_INTERVAL_MS);
    return () => {
      aliveRef.current = false;
      window.clearInterval(timer);
    };
  }, [connect, pushLatest, pullLatest]);

  useEffect(() => {
    if (firstKeysEffectRef.current) {
      firstKeysEffectRef.current = false;
      return;
    }
    if (suppressPushRef.current) {
      suppressPushRef.current = false;
      return;
    }
    if (localDirtyRef.current && officialStateRef.current === 'online') {
      void pushLatest();
    }
  }, [keys, pushLatest]);

  const retrySync = useCallback((): void => {
    void connect();
  }, [connect]);

  const createKey = useCallback(
    (label: string, duration: DurationValue): CreateKeyResult => {
      const check = validateDuration(duration);
      if (!check.valid) {
        return { ok: false, message: check.error ?? 'Duração inválida.' };
      }
      const now = Date.now();
      let expiresAt: string | null;
      try {
        expiresAt = computeExpiresAt(duration, now);
      } catch (error) {
        return {
          ok: false,
          message: error instanceof Error ? error.message : 'Não foi possível calcular a expiração.',
        };
      }

      const existing = new Set(keysRef.current.map((k) => k.key));
      let keyString = generateKeyString();
      let attempts = 0;
      while (existing.has(keyString) && attempts < 32) {
        keyString = generateKeyString();
        attempts += 1;
      }
      if (existing.has(keyString)) {
        return { ok: false, message: 'Não foi possível gerar uma key única. Tente novamente.' };
      }

      const license: LicenseKey = {
        id: generateUuid(),
        key: keyString,
        label: label.trim().slice(0, 60),
        createdAt: new Date(now).toISOString(),
        expiresAt,
        status: 'active',
        revokedAt: null,
        usedAt: null,
        usedBy: null,
        usedByName: '',
      };
      commit([license, ...keysRef.current]);
      return {
        ok: true,
        message: expiresAt === null ? 'Key permanente criada.' : 'Key criada.',
        key: license,
      };
    },
    [commit],
  );

  const setActive = useCallback(
    (id: string, active: boolean): ActionResult => {
      const current = keysRef.current.find((k) => k.id === id);
      if (!current) return { ok: false, message: 'Key não encontrada.' };
      const status = effectiveStatus(current, Date.now());
      if (status === 'revoked') {
        return { ok: false, message: 'Keys revogadas não podem ser reativadas.' };
      }
      if (status === 'expired') {
        return {
          ok: false,
          message: active
            ? 'Key expirada: defina uma nova validade para reativar.'
            : 'Key expirada: renove ou revogue.',
        };
      }
      if (active && current.status === 'active') {
        return { ok: false, message: 'A key já está ativa.' };
      }
      if (!active && current.status === 'inactive') {
        return { ok: false, message: 'A key já está inativa.' };
      }
      const nextStatus = active ? 'active' : 'inactive';
      commit(keysRef.current.map((k) => (k.id === id ? { ...k, status: nextStatus } : k)));
      return { ok: true, message: active ? 'Key ativada.' : 'Key desativada.' };
    },
    [commit],
  );

  const renewKey = useCallback(
    (id: string, duration: DurationValue): ActionResult => {
      const current = keysRef.current.find((k) => k.id === id);
      if (!current) return { ok: false, message: 'Key não encontrada.' };
      const status = effectiveStatus(current, Date.now());
      if (status === 'revoked') {
        return { ok: false, message: 'Keys revogadas não podem ser renovadas.' };
      }
      const check = validateDuration(duration);
      if (!check.valid) {
        return { ok: false, message: check.error ?? 'Duração inválida.' };
      }
      let expiresAt: string | null;
      try {
        expiresAt = computeExpiresAt(duration, Date.now());
      } catch (error) {
        return {
          ok: false,
          message: error instanceof Error ? error.message : 'Não foi possível calcular a expiração.',
        };
      }
      commit(
        keysRef.current.map((k) =>
          k.id === id ? { ...k, expiresAt, status: 'active', revokedAt: null } : k,
        ),
      );
      return {
        ok: true,
        message: expiresAt === null ? 'Key renovada por tempo indeterminado.' : 'Key renovada e reativada.',
      };
    },
    [commit],
  );

  const revokeKey = useCallback(
    (id: string): ActionResult => {
      const current = keysRef.current.find((k) => k.id === id);
      if (!current) return { ok: false, message: 'Key não encontrada.' };
      if (effectiveStatus(current, Date.now()) === 'revoked') {
        return { ok: false, message: 'A key já está revogada.' };
      }
      const revokedAt = new Date().toISOString();
      commit(
        keysRef.current.map((k) => (k.id === id ? { ...k, status: 'revoked', revokedAt } : k)),
      );
      return { ok: true, message: 'Key revogada permanentemente.' };
    },
    [commit],
  );

  const deleteKey = useCallback(
    (id: string): ActionResult => {
      if (!keysRef.current.some((k) => k.id === id)) {
        return { ok: false, message: 'Key não encontrada.' };
      }
      commit(keysRef.current.filter((k) => k.id !== id));
      return { ok: true, message: 'Key excluída.' };
    },
    [commit],
  );

  const clearAll = useCallback((): ActionResult => {
    if (keysRef.current.length === 0) return { ok: false, message: 'O cofre já está vazio.' };
    commit([]);
    return { ok: true, message: 'Cofre esvaziado.' };
  }, [commit]);

  const importKeys = useCallback(
    (incoming: readonly LicenseKey[]): ImportOutcome => {
      const ids = new Set(keysRef.current.map((k) => k.id));
      const values = new Set(keysRef.current.map((k) => k.key));
      const added: LicenseKey[] = [];
      let skipped = 0;
      for (const item of incoming) {
        if (ids.has(item.id) || values.has(item.key)) {
          skipped += 1;
          continue;
        }
        ids.add(item.id);
        values.add(item.key);
        added.push(item);
      }
      if (added.length > 0) commit([...added, ...keysRef.current]);
      return {
        ok: true,
        added: added.length,
        skipped,
        message:
          added.length === 0
            ? 'Nenhuma key nova importada (todas já existiam).'
            : `${added.length} key(s) importada(s)${skipped > 0 ? `, ${skipped} duplicada(s) ignorada(s)` : ''}.`,
      };
    },
    [commit],
  );

  const views = useMemo(() => toKeyViews(keys, nowMs), [keys, nowMs]);
  const counts = useMemo(() => summarize(views), [views]);

  const dismissInitWarning = useCallback(() => setInitWarning(null), []);

  return {
    keys,
    views,
    counts,
    storageOk,
    initWarning,
    dismissInitWarning,
    official,
    retrySync,
    createKey,
    setActive,
    renewKey,
    revokeKey,
    deleteKey,
    clearAll,
    importKeys,
  };
}
