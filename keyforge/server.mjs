#!/usr/bin/env node
// KeyForge official license server.
// Serves the built web app (dist/) and persists the official key registry at
// %LOCALAPPDATA%\Haumea\keys.json (or $HAUMEA_HOME/keys.json), the same file
// Haumea reads to verify official keys. Each key carries an HMAC signature.

import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const OFFICIAL_SECRET =
  process.env.KEYFORGE_OFFICIAL_SECRET ||
  'haumea-keyforge-official-registry-v1::7c1f9a4e2d8b6f03a5e7c9d1b3f5a7c9';
const SIG_VERSION = 'v2';
const LEGACY_SIG_VERSION = 'v1';
const HOST = process.env.KEYFORGE_HOST || '127.0.0.1';
const PORT = Number(process.env.KEYFORGE_PORT || 4174);
const DIST_DIR = path.join(__dirname, 'dist');
const MAX_BODY_BYTES = 8 * 1024 * 1024;

function resolveHaumeaHome() {
  if (process.env.HAUMEA_HOME && process.env.HAUMEA_HOME.trim() !== '') {
    return process.env.HAUMEA_HOME.trim();
  }
  if (process.platform === 'win32' && process.env.LOCALAPPDATA) {
    return path.join(process.env.LOCALAPPDATA, 'Haumea');
  }
  return path.join(os.homedir(), '.haumea');
}

const HAUMEA_HOME = resolveHaumeaHome();
const REGISTRY_FILE = path.join(HAUMEA_HOME, 'keys.json');

const KEY_PATTERN = /^KF-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$/;
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

// ---------- Key normalization (mirrors src/lib/storage.ts) ----------

function normalizeKey(raw) {
  if (typeof raw !== 'object' || raw === null) return null;
  const { id, key, label, createdAt, expiresAt, status, revokedAt, usedAt, usedBy, usedByName } = raw;
  if (typeof id !== 'string' || !UUID_PATTERN.test(id)) return null;
  if (typeof key !== 'string') return null;
  const normalizedKey = key.trim().toUpperCase();
  if (!KEY_PATTERN.test(normalizedKey)) return null;
  if (label !== undefined && typeof label !== 'string') return null;
  if (typeof createdAt !== 'string') return null;
  const createdMs = Date.parse(createdAt);
  if (!Number.isFinite(createdMs)) return null;

  let normalizedExpiry = null;
  if (expiresAt !== null && expiresAt !== undefined) {
    if (typeof expiresAt !== 'string') return null;
    const expiresMs = Date.parse(expiresAt);
    if (!Number.isFinite(expiresMs) || expiresMs <= createdMs) return null;
    normalizedExpiry = new Date(expiresMs).toISOString();
  }
  if (status !== 'active' && status !== 'inactive' && status !== 'revoked') return null;

  let normalizedRevokedAt = null;
  if (revokedAt !== null && revokedAt !== undefined) {
    if (typeof revokedAt !== 'string') return null;
    const revokedMs = Date.parse(revokedAt);
    if (!Number.isFinite(revokedMs)) return null;
    normalizedRevokedAt = new Date(revokedMs).toISOString();
  }

  // Single-use ownership stamped when a Haumea account redeems the key.
  let normalizedUsedAt = null;
  if (usedAt !== null && usedAt !== undefined) {
    if (typeof usedAt !== 'string') return null;
    const usedMs = Date.parse(usedAt);
    if (!Number.isFinite(usedMs)) return null;
    normalizedUsedAt = new Date(usedMs).toISOString();
  }
  let normalizedUsedBy = null;
  let normalizedUsedByName = '';
  if (normalizedUsedAt !== null) {
    if (typeof usedBy !== 'string') return null;
    const owner = usedBy.trim().toLowerCase();
    if (!UUID_PATTERN.test(owner)) return null;
    if (usedByName !== undefined && usedByName !== null && typeof usedByName !== 'string') return null;
    normalizedUsedBy = owner;
    normalizedUsedByName = typeof usedByName === 'string' ? usedByName.trim().slice(0, 60) : '';
  }

  return {
    id: id.toLowerCase(),
    key: normalizedKey,
    label: typeof label === 'string' ? label.trim().slice(0, 60) : '',
    createdAt: new Date(createdMs).toISOString(),
    expiresAt: normalizedExpiry,
    status,
    revokedAt: status === 'revoked' ? normalizedRevokedAt : null,
    usedAt: normalizedUsedAt,
    usedBy: normalizedUsedBy,
    usedByName: normalizedUsedByName,
  };
}

// ---------- Signing ----------
// v2 payload appends the single-use ownership fields. Records written by the
// previous v1 server/KeyForge build have no used fields and are still accepted
// (verified with the v1 payload) until the registry is rewritten as v2.

function signKeyPayload(record, version = SIG_VERSION) {
  const fields = [
    version,
    record.id,
    record.key,
    record.createdAt,
    record.expiresAt === null ? '' : record.expiresAt,
    record.status,
  ];
  if (version === SIG_VERSION) {
    fields.push(
      record.usedAt === null ? '' : record.usedAt,
      record.usedBy === null ? '' : record.usedBy,
      record.usedByName === '' ? '' : record.usedByName,
    );
  }
  return crypto.createHmac('sha256', OFFICIAL_SECRET).update(fields.join('|'), 'utf8').digest('hex');
}

function isLegacyRawRecord(entry) {
  return (
    typeof entry === 'object' &&
    entry !== null &&
    !('usedAt' in entry) &&
    !('usedBy' in entry) &&
    !('usedByName' in entry)
  );
}

function signaturesMatch(sig, expectedHex) {
  const expected = Buffer.from(expectedHex, 'hex');
  const actual = Buffer.from(sig, 'hex');
  return expected.length === actual.length && crypto.timingSafeEqual(expected, actual);
}

function signatureValid(record, sig, allowLegacy = false) {
  if (typeof sig !== 'string' || !/^[0-9a-f]{64}$/.test(sig)) return false;
  if (signaturesMatch(sig, signKeyPayload(record, SIG_VERSION))) return true;
  if (allowLegacy && signaturesMatch(sig, signKeyPayload(record, LEGACY_SIG_VERSION))) return true;
  return false;
}

function readRegistry() {
  try {
    if (!fs.existsSync(REGISTRY_FILE)) return { exists: false, keys: [], updatedAt: null };
    const raw = fs.readFileSync(REGISTRY_FILE, 'utf8');
    const parsed = JSON.parse(raw);
    if (!parsed || !Array.isArray(parsed.keys)) return { exists: false, keys: [], updatedAt: null };
    return {
      exists: true,
      keys: parsed.keys,
      updatedAt: typeof parsed.updatedAt === 'string' ? parsed.updatedAt : null,
    };
  } catch {
    return { exists: false, keys: [], updatedAt: null };
  }
}

function writeRegistryFile(records) {
  const updatedAt = new Date().toISOString();
  const payload = {
    version: 1,
    app: 'keyforge',
    updatedAt,
    count: records.length,
    keys: records,
  };
  fs.mkdirSync(HAUMEA_HOME, { recursive: true });
  const tmp = `${REGISTRY_FILE}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(payload, null, 2), 'utf8');
  fs.renameSync(tmp, REGISTRY_FILE);
  return { count: records.length, updatedAt };
}

function writeRegistry(records) {
  const signed = records.map((record) => ({ ...record, sig: signKeyPayload(record) }));
  return writeRegistryFile(signed);
}

function publicKey(record) {
  const { sig: _sig, ...rest } = record;
  return rest;
}

// accountId === null → strict validation for redeeming a new account: an
// already-used key is rejected. accountId given → the key is valid only while
// it belongs to that account (or is still unused, which allows self-heal).
function validateOfficialKey(rawKey, nowMs = Date.now(), accountId = null) {
  const normalized = typeof rawKey === 'string' ? rawKey.trim().toUpperCase() : '';
  if (!KEY_PATTERN.test(normalized)) {
    return { valid: false, state: 'invalid_format', message: 'Formato inválido. Use KF-XXXX-XXXX-XXXX-XXXX.' };
  }
  const registry = readRegistry();
  if (!registry.exists) {
    return {
      valid: false,
      state: 'no_registry',
      message: 'Nenhum registro oficial encontrado. Inicie o KeyForge e gere uma key.',
    };
  }
  const record = registry.keys.find(
    (entry) => entry && typeof entry.key === 'string' && entry.key === normalized,
  );
  if (!record) {
    return { valid: false, state: 'unknown', message: 'Key não reconhecida pelo sistema oficial do KeyForge.' };
  }
  const normalizedRecord = normalizeKey(record);
  if (!normalizedRecord || !signatureValid(normalizedRecord, record.sig, isLegacyRawRecord(record))) {
    return { valid: false, state: 'unknown', message: 'Key sem assinatura oficial válida.' };
  }
  if (normalizedRecord.status === 'revoked') {
    return { valid: false, state: 'revoked', message: 'Esta key foi revogada e não pode mais ser usada.' };
  }
  if (normalizedRecord.expiresAt !== null) {
    const expiresMs = Date.parse(normalizedRecord.expiresAt);
    if (!Number.isFinite(expiresMs) || expiresMs <= nowMs) {
      return { valid: false, state: 'expired', message: 'Esta key expirou.' };
    }
  }
  if (normalizedRecord.status === 'inactive') {
    return { valid: false, state: 'inactive', message: 'Esta key está desativada no KeyForge.' };
  }
  if (normalizedRecord.usedAt !== null) {
    const owner = typeof accountId === 'string' ? accountId.trim().toLowerCase() : '';
    if (owner === '' || normalizedRecord.usedBy !== owner) {
      return {
        valid: false,
        state: 'used',
        message: 'Esta key já foi usada e não pode ser reutilizada.',
        usedByName: normalizedRecord.usedByName,
      };
    }
    return {
      valid: true,
      state: 'valid',
      message: `Key oficial ativa (vinculada à conta ${normalizedRecord.usedByName || 'sem nome'}).`,
      key: normalizedRecord,
      used: true,
      usedByName: normalizedRecord.usedByName,
    };
  }
  return {
    valid: true,
    state: 'valid',
    message: 'Key oficial ativa.',
    key: normalizedRecord,
    used: false,
  };
}

// Atomically consumes a key once for an account. Existing records keep their
// own signatures; only the redeemed record is upgraded to a v2 signature.
function redeemOfficialKey(rawKey, accountId, accountName, nowMs = Date.now()) {
  const owner = typeof accountId === 'string' ? accountId.trim().toLowerCase() : '';
  const name = typeof accountName === 'string' ? accountName.trim().replace(/\s+/g, ' ').slice(0, 60) : '';
  if (!UUID_PATTERN.test(owner)) {
    return { status: 400, body: { ok: false, state: 'invalid_account', message: 'accountId inválido.' } };
  }
  if (name === '') {
    return { status: 400, body: { ok: false, state: 'invalid_account', message: 'accountName é obrigatório.' } };
  }
  const check = validateOfficialKey(rawKey, nowMs);
  if (!check.valid || !check.key) {
    return { status: 409, body: { ok: false, state: check.state, message: check.message } };
  }
  const registry = readRegistry();
  const index = registry.keys.findIndex(
    (entry) => normalizeKey(entry)?.key === check.key.key,
  );
  if (index < 0) {
    return { status: 409, body: { ok: false, state: 'unknown', message: 'Key não reconhecida pelo sistema oficial do KeyForge.' } };
  }
  const updated = {
    ...check.key,
    usedAt: new Date(nowMs).toISOString(),
    usedBy: owner,
    usedByName: name,
  };
  const signed = { ...updated, sig: signKeyPayload(updated) };
  const nextKeys = registry.keys.map((entry, i) => (i === index ? signed : entry));
  writeRegistryFile(nextKeys);
  return {
    status: 200,
    body: {
      ok: true,
      state: 'redeemed',
      message: 'Key vinculada à conta.',
      key: updated,
      usedAt: updated.usedAt,
      usedBy: updated.usedBy,
      usedByName: updated.usedByName,
    },
  };
}

// ---------- HTTP helpers ----------

function sendJson(res, status, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(body),
    'Cache-Control': 'no-store',
  });
  res.end(body);
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY_BYTES) {
        reject(Object.assign(new Error('Corpo da requisição muito grande.'), { status: 413 }));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
    req.on('error', reject);
  });
}

async function readJsonBody(req) {
  const raw = await readBody(req);
  if (raw.trim() === '') throw Object.assign(new Error('Corpo JSON vazio.'), { status: 400 });
  try {
    return JSON.parse(raw);
  } catch {
    throw Object.assign(new Error('JSON inválido.'), { status: 400 });
  }
}

// ---------- API ----------

async function handleApi(req, res, url) {
  const pathname = url.pathname;

  if (req.method === 'GET' && pathname === '/api/health') {
    const registry = readRegistry();
    sendJson(res, 200, {
      ok: true,
      app: 'keyforge',
      version: 1,
      registryPath: REGISTRY_FILE,
      count: registry.exists ? registry.keys.length : 0,
      updatedAt: registry.updatedAt,
    });
    return;
  }

  if (req.method === 'GET' && pathname === '/api/keys') {
    const registry = readRegistry();
    const keys = registry.keys
      .map((entry) => {
        const normalized = normalizeKey(entry);
        if (!normalized || !signatureValid(normalized, entry.sig, isLegacyRawRecord(entry))) return null;
        return publicKey(normalized);
      })
      .filter(Boolean);
    sendJson(res, 200, { keys, count: keys.length, updatedAt: registry.updatedAt });
    return;
  }

  if (req.method === 'PUT' && pathname === '/api/keys') {
    const body = await readJsonBody(req);
    const list = body && Array.isArray(body.keys) ? body.keys : null;
    if (list === null) {
      sendJson(res, 400, { ok: false, error: 'Formato inválido: esperado { "keys": [...] }.' });
      return;
    }
    if (list.length > 20000) {
      sendJson(res, 400, { ok: false, error: 'Limite de 20.000 keys por registro.' });
      return;
    }
    // Redemption is authoritative and irreversible: a stale browser vault that
    // still thinks a key is unused can never resurrect a consumed key.
    const existing = readRegistry();
    const usedByKey = new Map();
    for (const entry of existing.keys) {
      const normalizedEntry = normalizeKey(entry);
      if (!normalizedEntry) continue;
      if (!signatureValid(normalizedEntry, entry.sig, isLegacyRawRecord(entry))) continue;
      if (normalizedEntry.usedAt !== null) usedByKey.set(normalizedEntry.key, normalizedEntry);
    }
    const records = [];
    const ids = new Set();
    const values = new Set();
    for (let i = 0; i < list.length; i += 1) {
      const normalized = normalizeKey(list[i]);
      if (!normalized) {
        sendJson(res, 400, { ok: false, error: `Key inválida no item ${i + 1}.` });
        return;
      }
      if (ids.has(normalized.id)) {
        sendJson(res, 400, { ok: false, error: `UUID duplicado no item ${i + 1}.` });
        return;
      }
      if (values.has(normalized.key)) {
        sendJson(res, 400, { ok: false, error: `Key duplicada no item ${i + 1}.` });
        return;
      }
      const redeemed = usedByKey.get(normalized.key);
      if (redeemed) {
        normalized.usedAt = redeemed.usedAt;
        normalized.usedBy = redeemed.usedBy;
        normalized.usedByName = redeemed.usedByName;
      }
      ids.add(normalized.id);
      values.add(normalized.key);
      records.push(normalized);
    }
    if (list.length > 0 && records.length === 0) {
      sendJson(res, 400, { ok: false, error: 'Nenhuma key válida no registro.' });
      return;
    }
    const saved = writeRegistry(records);
    sendJson(res, 200, { ok: true, count: saved.count, updatedAt: saved.updatedAt });
    return;
  }

  if (req.method === 'POST' && pathname === '/api/validate') {
    const body = await readJsonBody(req);
    const accountId = body && typeof body.accountId === 'string' ? body.accountId : null;
    const result = validateOfficialKey(body && body.key, Date.now(), accountId);
    sendJson(res, 200, result);
    return;
  }

  if (req.method === 'POST' && pathname === '/api/redeem') {
    const body = await readJsonBody(req);
    const outcome = redeemOfficialKey(
      body && body.key,
      body && body.accountId,
      body && body.accountName,
    );
    sendJson(res, outcome.status, outcome.body);
    return;
  }

  sendJson(res, 404, { ok: false, error: 'Rota de API não encontrada.' });
}

// ---------- Static files ----------

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.ico': 'image/x-icon',
  '.json': 'application/json; charset=utf-8',
  '.woff2': 'font/woff2',
  '.txt': 'text/plain; charset=utf-8',
};

function serveStatic(req, res, pathname) {
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.writeHead(405, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('Method Not Allowed');
    return;
  }
  let decoded;
  try {
    decoded = decodeURIComponent(pathname);
  } catch {
    res.writeHead(400);
    res.end('Bad Request');
    return;
  }
  const relative = decoded === '/' ? 'index.html' : decoded.replace(/^\/+/, '');
  let filePath = path.resolve(DIST_DIR, relative);
  if (!filePath.startsWith(DIST_DIR + path.sep) && filePath !== DIST_DIR) {
    res.writeHead(403);
    res.end('Forbidden');
    return;
  }
  if (!fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) {
    if (path.extname(relative) === '') {
      filePath = path.join(DIST_DIR, 'index.html');
    } else {
      res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
      res.end('Not Found');
      return;
    }
  }
  if (!fs.existsSync(filePath)) {
    res.writeHead(503, { 'Content-Type': 'text/plain; charset=utf-8' });
    res.end('KeyForge: build ausente. Rode "npm run build" antes de "npm start".');
    return;
  }
  const ext = path.extname(filePath).toLowerCase();
  const data = fs.readFileSync(filePath);
  res.writeHead(200, {
    'Content-Type': MIME[ext] || 'application/octet-stream',
    'Content-Length': data.length,
    'Cache-Control': ext === '.html' ? 'no-store' : 'no-cache',
  });
  res.end(req.method === 'HEAD' ? undefined : data);
}

// ---------- Server ----------

const server = http.createServer((req, res) => {
  const url = new URL(req.url || '/', `http://${req.headers.host || '127.0.0.1'}`);
  if (url.pathname.startsWith('/api/')) {
    handleApi(req, res, url).catch((error) => {
      const status = typeof error.status === 'number' ? error.status : 500;
      if (!res.headersSent) {
        sendJson(res, status, { ok: false, error: error.message || 'Erro interno do servidor.' });
      }
    });
    return;
  }
  serveStatic(req, res, url.pathname);
});

server.on('error', (error) => {
  if (error.code === 'EADDRINUSE') {
    console.error(`[KeyForge] Porta ${PORT} em uso. Feche a outra instância ou defina KEYFORGE_PORT.`);
  } else {
    console.error('[KeyForge] Erro no servidor:', error.message);
  }
  process.exit(1);
});

server.listen(PORT, HOST, () => {
  console.log(`[KeyForge] App oficial:     http://${HOST}:${PORT}`);
  console.log(`[KeyForge] Registro oficial: ${REGISTRY_FILE}`);
  console.log(`[KeyForge] API:             /api/health · /api/keys · /api/validate · /api/redeem`);
});
