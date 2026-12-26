# Haumea compat layer - resolves executor-style HTTP / loadstring calls before
# the Luau compiler sees the script. Injected scripts run inside Roblox's own
# sandbox where game:HttpGet and friends do not exist, so literal (or statically
# resolvable) HTTP calls are fetched here on the host and inlined as Lua values.
import base64
import gzip
import hashlib
import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

# Most script hosts (LuaProtect CDN, etc.) only answer requests that look like
# they come from the Roblox client, which is what executor HTTP calls send.
UA = "Roblox/WinInet"
UA_FALLBACK = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
MAX_BYTES = 32 * 1024 * 1024
FETCH_TIMEOUT = 12.0
# Script CDNs reset connections fairly often; each Roblox profile gets several
# attempts before falling back to the next one.
RETRY_ATTEMPTS = 4

_ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
_LUAU_COMPILE = os.path.join(_ENGINE_DIR, "tools", "luau-compile.exe")
_LUAU_CHECK_CACHE = {}


def is_valid_luau(source):
    """True when the bundled Luau compiler parses `source` as a chunk.

    Loadstring payloads are inlined as raw code inside the generated wrapper.
    A non-Lua body (HTTP 404 text, HTML error page, probe URL) must not be
    pasted there: it would blow up as a SyntaxError in the temp wrapper instead
    of a catchable runtime error.
    """
    if not isinstance(source, str):
        return False
    if not source.strip():
        return True
    key = hashlib.sha256(source.encode("utf-8", "replace")).digest()
    cached = _LUAU_CHECK_CACHE.get(key)
    if cached is not None:
        return cached
    ok = True
    if os.path.isfile(_LUAU_COMPILE):
        fd, path = tempfile.mkstemp(prefix="haumea_syntax_", suffix=".luau")
        os.close(fd)
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(source)
            r = subprocess.run([_LUAU_COMPILE, "--binary", "-g0", "-O0", path],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=60)
            ok = (r.returncode == 0)
        except Exception:
            ok = True
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
    _LUAU_CHECK_CACHE[key] = ok
    return ok


class Tok:
    __slots__ = ("kind", "text", "start", "end")

    def __init__(self, kind, text, start, end):
        self.kind = kind
        self.text = text
        self.start = start
        self.end = end

    def __repr__(self):
        return "Tok(%s,%r)" % (self.kind, self.text)


_LONG_OPEN = re.compile(r"\[(=*)\[")
_NUM = re.compile(r"0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_OPS = ("...", "..=", "==", "~=", "<=", ">=", "->", "::", "//=", "+=", "-=", "*=",
        "/=", "%=", "^=", "..", "//", "&&", "||")


def tokenize(src):
    toks = []
    i = 0
    n = len(src)
    while i < n:
        c = src[i]
        if c in " \t\r\n":
            j = i + 1
            while j < n and src[j] in " \t\r\n":
                j += 1
            toks.append(Tok("ws", src[i:j], i, j))
            i = j
            continue
        if src.startswith("--", i):
            m = _LONG_OPEN.match(src, i + 2)
            if m:
                close = "]" + m.group(1) + "]"
                j = src.find(close, m.end())
                j = n if j < 0 else j + len(close)
            else:
                j = src.find("\n", i)
                j = n if j < 0 else j
            toks.append(Tok("comment", src[i:j], i, j))
            i = j
            continue
        if c in "\"'":
            j = i + 1
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == c:
                    j += 1
                    break
                j += 1
            toks.append(Tok("string", src[i:j], i, j))
            i = j
            continue
        if c == "[":
            m = _LONG_OPEN.match(src, i)
            if m:
                close = "]" + m.group(1) + "]"
                j = src.find(close, m.end())
                j = n if j < 0 else j + len(close)
                toks.append(Tok("string", src[i:j], i, j))
                i = j
                continue
        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            m = _NUM.match(src, i)
            if m and m.end() > i:
                toks.append(Tok("number", m.group(0), i, m.end()))
                i = m.end()
                continue
        m = _NAME.match(src, i)
        if m:
            toks.append(Tok("name", m.group(0), i, m.end()))
            i = m.end()
            continue
        for op in _OPS:
            if src.startswith(op, i):
                toks.append(Tok("op", op, i, i + len(op)))
                i += len(op)
                break
        else:
            toks.append(Tok("op", c, i, i + 1))
            i += 1
    return toks


_ESC = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t",
        "v": "\v", "\\": "\\", '"': '"', "'": "'", "\n": "\n"}


def decode_short(raw):
    body = raw[1:-1] if len(raw) >= 2 and raw[-1] == raw[0] else raw[1:]
    out = []
    i = 0
    while i < len(body):
        c = body[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        i += 1
        if i >= len(body):
            break
        e = body[i]
        if e in _ESC:
            out.append(_ESC[e])
            i += 1
        elif e == "x":
            hx = body[i + 1:i + 3]
            try:
                out.append(chr(int(hx, 16)))
                i += 3
            except ValueError:
                i += 1
        elif e.isdigit():
            j = i
            while j < len(body) and j < i + 3 and body[j].isdigit():
                j += 1
            out.append(chr(int(body[i:j]) & 0xFF))
            i = j
        elif e == "z":
            i += 1
            while i < len(body) and body[i] in " \t\r\n":
                i += 1
        elif e == "u" and i + 1 < len(body) and body[i + 1] == "{":
            j = body.find("}", i + 2)
            if j > 0:
                try:
                    out.append(chr(int(body[i + 2:j], 16)))
                except ValueError:
                    pass
                i = j + 1
            else:
                out.append("u")
                i += 1
        else:
            out.append(e)
            i += 1
    return "".join(out)


def decode_lua_string(raw):
    if raw.startswith("["):
        m = _LONG_OPEN.match(raw)
        if m:
            level = len(m.group(1))
            close = "]" + "=" * level + "]"
            body = raw[m.end():len(raw) - len(close)]
            if body.startswith("\r\n"):
                body = body[2:]
            elif body.startswith("\n") or body.startswith("\r"):
                body = body[1:]
            return body
    if raw[:1] in "\"'":
        return decode_short(raw)
    return None


def lua_string(value):
    """Render arbitrary text as a safe Luau string literal."""
    s = value.replace("\r\n", "\n").replace("\r", "\n")
    if "\x00" in s:
        # Luau rejects NUL bytes inside long strings; fall back to an escaped short string.
        out = []
        for ch in s:
            o = ord(ch)
            if ch == "\\":
                out.append("\\\\")
            elif ch == '"':
                out.append('\\"')
            elif ch == "\n":
                out.append("\\n")
            elif ch == "\r":
                out.append("\\r")
            elif o < 0x20 or o == 0x7F:
                out.append("\\x%02x" % o)
            else:
                out.append(ch)
        return '"' + "".join(out) + '"'
    level = 0
    while True:
        close = "]" + "=" * level + "]"
        if close not in s:
            break
        level += 1
    opening = "[" + "=" * level + "["
    prefix = "\n" if s.startswith("\n") else ""
    return opening + prefix + s + close


_URL_TEMPLATE_RE = re.compile(r"%[0-9.]*[sdifgexX]")
_PREFETCH_URL_RE = re.compile(r"https?://[^\s\"'<>\\^`{}|]+")
_PREFETCH_LIMIT = 32


def _is_fetchable_url(url):
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return False
    return not _URL_TEMPLATE_RE.search(url)


def _prefetch_urls(source):
    """Warm the fetch cache for literal URLs in parallel while the rewriter walks the source."""
    scan = re.sub(r"--[^\n]*", "", source)
    urls = []
    seen = set()
    for m in _PREFETCH_URL_RE.finditer(scan):
        u = m.group(0).rstrip(".,;:)]}")
        if not _is_fetchable_url(u) or len(u) > 600 or u in seen:
            continue
        seen.add(u)
        urls.append(u)
        if len(urls) >= _PREFETCH_LIMIT:
            break
    if not urls:
        return

    def one(url, key, ev):
        try:
            use_disk = _http_cacheable(url)
            if use_disk:
                cached = _http_disk_get(url)
                if cached is not None:
                    _FETCH_MEMO[key] = ("ok", cached)
                    return
            try:
                resp = _http_fetch_raw(url)
            except Exception as ex:
                _FETCH_MEMO[key] = ("err", str(ex))
            else:
                _FETCH_MEMO[key] = ("ok", resp)
                if use_disk:
                    _http_disk_put(url, resp)
        finally:
            ev.set()
            with _FETCH_LOCK:
                _FETCH_INFLIGHT.pop(key, None)

    for u in urls:
        key = ("GET", u, None, ())
        with _FETCH_LOCK:
            if key in _FETCH_MEMO or key in _FETCH_INFLIGHT:
                continue
            ev = threading.Event()
            _FETCH_INFLIGHT[key] = ev
        threading.Thread(target=one, args=(u, key, ev), daemon=True).start()


def lua_quote(value):
    s = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return '"' + s + '"'


class FetchError(Exception):
    pass


_FETCH_MEMO = {}
_FETCH_INFLIGHT = {}
_FETCH_LOCK = threading.Lock()

# Disk cache for literal GET URLs (script hosts, CDNs). Each HUD Execute spawns a
# fresh Python process, so the in-memory memo never survives between runs; this
# cache does, and cuts the 4-5s of host fetch on repeated launches of the same
# script. Only successful GETs are stored; POSTs (key/session handshakes) never.
_HTTP_DISK_TTL = 180.0
_HTTP_DISK_MAX_BYTES = 4 * 1024 * 1024


def _http_disk_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "Haumea", "cache", "http")
    os.makedirs(d, exist_ok=True)
    return d


def _http_disk_path(url):
    return os.path.join(_http_disk_dir(), hashlib.sha1(url.encode("utf-8", "replace")).hexdigest() + ".json")


def _http_disk_get(url):
    try:
        with open(_http_disk_path(url), "r", encoding="utf-8") as f:
            data = json.load(f)
        if time.time() - float(data.get("ts", 0)) > _HTTP_DISK_TTL:
            return None
        resp = data.get("resp")
        if isinstance(resp, dict) and resp.get("body") is not None:
            return resp
    except Exception:
        pass
    return None


def _http_disk_put(url, resp):
    try:
        if not isinstance(resp, dict):
            return
        body = resp.get("body") or ""
        if len(body) > _HTTP_DISK_MAX_BYTES:
            return
        path = _http_disk_path(url)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "url": url[:400], "resp": resp}, f)
        os.replace(tmp, path)
    except Exception:
        pass


def _is_loopback_url(url):
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return host in _LOOPBACK_HOSTS


_HTTP_STATIC_HOSTS = ("raw.githubusercontent.com", "games.roblox.com")
_HEX_IN_PATH_RE = re.compile(r"[0-9a-fA-F]{32,}")


def _http_cacheable(url):
    """Only static GETs go to disk: content-addressed URLs and known static hosts.

    Session-bound loader URLs (e.g. keyed chunk endpoints) change with every
    handshake; replaying an old body breaks their integrity check, so they are
    always fetched fresh.
    """
    if _is_loopback_url(url):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
        path = parts.path or ""
    except ValueError:
        return False
    if host in _HTTP_STATIC_HOSTS:
        return True
    return bool(_HEX_IN_PATH_RE.search(path))


def http_fetch(url, method="GET", headers=None, body=None, timeout=FETCH_TIMEOUT):
    if not isinstance(url, str) or not url:
        raise FetchError("empty URL")
    low = url.lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        raise FetchError("unsupported URL scheme")
    url = url.replace(" ", "%20")
    hkey = tuple(sorted((str(k), str(v)) for k, v in (headers or {}).items() if v is not None))
    mkey = ((method or "GET").upper(), url, body if isinstance(body, str) else None, hkey)
    if mkey in _FETCH_MEMO:
        kind, val = _FETCH_MEMO[mkey]
        if kind == "ok":
            return val
        raise FetchError(val)
    with _FETCH_LOCK:
        ev = _FETCH_INFLIGHT.get(mkey)
    if ev is not None:
        ev.wait(min(timeout, 10.0))
        if mkey in _FETCH_MEMO:
            kind, val = _FETCH_MEMO[mkey]
            if kind == "ok":
                return val
            raise FetchError(val)
    use_disk = mkey[0] == "GET" and _http_cacheable(url)
    if use_disk:
        cached = _http_disk_get(url)
        if cached is not None:
            _FETCH_MEMO[mkey] = ("ok", cached)
            return cached
    try:
        resp = _http_fetch_raw(url, method=method, headers=headers, body=body, timeout=timeout)
    except FetchError as ex:
        _FETCH_MEMO[mkey] = ("err", str(ex))
        raise
    _FETCH_MEMO[mkey] = ("ok", resp)
    if use_disk:
        _http_disk_put(url, resp)
    return resp


_LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "::1", "[::1]")


def _check_loopback(url):
    """Script telemetry often points at a local executor API that is not running.

    Windows drops loopback connects to closed ports until timeout, so probe with
    a short socket connect instead of burning retries x FETCH_TIMEOUT.
    """
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
        if host not in _LOOPBACK_HOSTS:
            return
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return
    try:
        with socket.create_connection((host, port), timeout=0.25):
            return
    except OSError:
        raise FetchError("loopback endpoint unreachable: %s:%s" % (host, port))


def _http_fetch_raw(url, method="GET", headers=None, body=None, timeout=FETCH_TIMEOUT):
    _check_loopback(url)
    custom = {}
    if headers:
        for k, v in headers.items():
            if isinstance(k, str) and v is not None:
                custom[str(k)] = str(v)
    has_ua = any(k.lower() == "user-agent" for k in custom)
    if has_ua:
        profiles = [None]
    elif UA:
        profiles = [UA, UA, UA_FALLBACK]
    else:
        profiles = [UA_FALLBACK]
    import time as _time
    data = body.encode("utf-8", "replace") if isinstance(body, str) else None
    method = (method or "GET").upper()
    last_exc = None
    last_resp = None
    for pi, ua in enumerate(profiles):
        hdrs = {}
        if ua and not has_ua:
            hdrs["User-Agent"] = ua
        if not any(k.lower() == "accept" for k in custom):
            hdrs["Accept"] = "*/*"
        if not any(k.lower() == "accept-encoding" for k in custom):
            hdrs["Accept-Encoding"] = "identity"
        # LuaProtect's CDN answers only when the request carries Roblox client
        # headers; the second Roblox profile sends the UA without them as well.
        if pi == 0 and not has_ua and not any(k.lower().startswith("roblox-") for k in custom):
            hdrs["Roblox-Place-Id"] = "0"
            hdrs["Roblox-Game-Id"] = "0"
        for k, v in custom.items():
            if ua and not has_ua and k.lower() == "user-agent":
                continue
            if ua == UA and k.lower() == "user-agent" and has_ua:
                continue
            hdrs[k] = v
        attempts = RETRY_ATTEMPTS if (ua == UA or ua is None) else 2
        for attempt in range(attempts):
            req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    content = r.read(MAX_BYTES + 1)
                    if len(content) > MAX_BYTES:
                        raise FetchError("response exceeds %d bytes" % MAX_BYTES)
                    headers_lc = {str(k).lower(): str(v) for k, v in r.headers.items()}
                    if headers_lc.get("content-encoding", "").lower() == "gzip" and content[:2] == b"\x1f\x8b":
                        try:
                            content = gzip.decompress(content)
                        except Exception:
                            pass
                    return {
                        "status": r.status,
                        "reason": str(r.reason or ""),
                        "headers": headers_lc,
                        "body": content.decode("utf-8", "replace"),
                    }
            except urllib.error.HTTPError as e:
                try:
                    content = e.read(MAX_BYTES + 1) or b""
                except Exception:
                    content = b""
                resp = {
                    "status": e.code,
                    "reason": str(e.reason or ""),
                    "headers": {str(k).lower(): str(v) for k, v in (e.headers or {}).items()},
                    "body": content.decode("utf-8", "replace"),
                }
                if e.code in (403, 406, 429, 500, 502, 503, 504) and pi + 1 < len(profiles):
                    last_resp = resp
                    break
                return resp
            except FetchError:
                raise
            except Exception as e:
                last_exc = e
                if attempt + 1 < attempts:
                    _time.sleep(0.35 * (attempt + 1))
                    continue
                break
    if last_resp is not None:
        return last_resp
    raise FetchError(str(last_exc) or "request failed")


class _GameSentinel:
    def __repr__(self):
        return "GAME"


class _RequestSentinel:
    def __repr__(self):
        return "REQUEST"


class _Multi:
    __slots__ = ("values",)

    def __init__(self, values):
        self.values = tuple(values)


GAME = _GameSentinel()
REQUEST = _RequestSentinel()
MAX_SPEC_BODY = 120000
_SPEC_TRIGGER = re.compile(
    r"\bloadstring\b|\bHttpGet\w*\b|\bHttpPost\b|\bhttp_request\b|\bsyn\.request\b"
    r"|\bhttp\.request\b|\brequest\s*\(|pcall\s*\(\s*game\s*\.")


class Rewriter:
    def __init__(self, source, depth=0, func_defs=None, spec_stack=None, track_returns=False):
        self.src = source
        self.depth = depth
        self.is_root = func_defs is None
        self.toks = tokenize(source)
        self.sig = [t for t in self.toks if t.kind not in ("ws", "comment")]
        self.fn_depth_at = self._compute_fn_depth()
        self.block_depth_at = self._compute_block_depth()
        self.func_defs = func_defs if func_defs is not None else self._collect_functions()
        self.spec_stack = tuple(spec_stack or ())
        self.track_returns = track_returns
        self.returns = []
        self.edits = {}          # (start, end) -> replacement
        self.fetch_cache = {}    # (start, end) -> ("ok", value) | ("err", msg) | ("soft", None)
        self.env = {"game": GAME}
        self.notes = []
        self.errors = []
        self.fetches = 0
        self.failed = 0
        self.soft_urls = set()
        self.unresolved = set()
        self.needs_game_proxy = False
        self.user_defs = self._find_user_defs()

    def _find_user_defs(self):
        defs = set()
        s = self.sig
        for i, t in enumerate(s):
            if t.kind == "name" and t.text == "function" and i + 1 < len(s) and s[i + 1].kind == "name":
                defs.add(s[i + 1].text)
            if (t.kind == "name" and t.text == "local" and i + 3 < len(s)
                    and s[i + 1].text == "function" and s[i + 2].kind == "name"):
                defs.add(s[i + 2].text)
        return defs

    # ---------- script function collection ----------

    def _compute_fn_depth(self):
        """Nesting depth of `function` blocks per significant token (closures > 0)."""
        s = self.sig
        out = [0] * len(s)
        stack = []
        fn = 0
        pending_do = False
        for i, t in enumerate(s):
            out[i] = fn
            if t.kind != "name":
                continue
            w = t.text
            if w in ("for", "while"):
                stack.append("loop")
                pending_do = True
            elif w == "do":
                if pending_do:
                    pending_do = False
                else:
                    stack.append("do")
            elif w == "if":
                stack.append("if")
            elif w == "function":
                stack.append("function")
                fn += 1
            elif w == "end":
                if stack:
                    if stack.pop() == "function":
                        fn -= 1
        return out

    def _compute_block_depth(self):
        """Nesting depth of conditional/loop blocks per token (function closures don't count).

        Only depth-0 bindings are safe to record: an assignment inside an `if` branch
        is conditional at runtime, so treating it as unconditional clobbers the value
        fetched earlier (e.g. an error fallback overwriting a real HTTP response).
        """
        s = self.sig
        out = [0] * len(s)
        stack = []
        cond = 0
        pending_do = False
        for i, t in enumerate(s):
            out[i] = cond
            if t.kind != "name":
                continue
            w = t.text
            if w in ("for", "while"):
                stack.append("control")
                cond += 1
                pending_do = True
            elif w == "do":
                if pending_do:
                    pending_do = False
                else:
                    stack.append("control")
                    cond += 1
            elif w == "if":
                stack.append("control")
                cond += 1
            elif w == "repeat":
                stack.append("repeat")
                cond += 1
            elif w == "until":
                if stack and stack[-1] == "repeat":
                    stack.pop()
                    cond -= 1
                    out[i] = cond
            elif w == "function":
                stack.append("fn")
            elif w == "end":
                if stack:
                    if stack.pop() == "control":
                        cond -= 1
        return out

    def _function_end(self, start_i):
        """Given sig index of a `function` keyword, return index of its closing `end`."""
        s = self.sig
        depth = 1
        pending_do = False
        for j in range(start_i + 1, len(s)):
            t = s[j]
            if t.kind != "name":
                continue
            w = t.text
            if w in ("for", "while"):
                depth += 1
                pending_do = True
            elif w == "do":
                if pending_do:
                    pending_do = False
                else:
                    depth += 1
            elif w in ("if", "function"):
                depth += 1
            elif w == "end":
                depth -= 1
                if depth == 0:
                    return j
        return None

    def _collect_functions(self):
        """Top-level (non-closure) named functions defined in this chunk."""
        s = self.sig
        n = len(s)
        defs = {}
        for i, t in enumerate(s):
            if t.kind != "name" or t.text != "function" or self.fn_depth_at[i] != 0:
                continue
            name = None
            paren = None
            prev = s[i - 1] if i > 0 else None
            if i + 2 < n and s[i + 1].kind == "name" and s[i + 2].text == "(":
                # `function Name(`, `local function Name(`, or `x = function Name(` is not Lua; ok
                if prev is None or not (prev.kind == "op" and prev.text in (".", ":")):
                    name = s[i + 1].text
                    paren = i + 2
            elif (i + 1 < n and s[i + 1].text == "(" and prev is not None
                  and prev.kind == "op" and prev.text == "=" and i >= 2
                  and s[i - 2].kind == "name"
                  and not (i >= 3 and s[i - 3].kind == "op" and s[i - 3].text in (".", ":"))):
                name = s[i - 2].text
                paren = i + 1
            if not name or paren is None or paren >= n:
                continue
            close = self._match(paren)
            if close is None:
                continue
            params = []
            vararg = False
            ok = True
            for k in range(paren + 1, close):
                tk = s[k]
                if tk.kind == "name":
                    params.append(tk.text)
                elif tk.kind == "op" and tk.text == ",":
                    continue
                elif tk.kind == "op" and tk.text == "...":
                    vararg = True
                else:
                    ok = False
                    break
            if not ok:
                continue
            end_i = self._function_end(i)
            if end_i is None:
                continue
            body = self.src[s[close].end:s[end_i].start]
            if len(body) > MAX_SPEC_BODY:
                continue
            defs[name] = {
                "params": params,
                "vararg": vararg,
                "body": body,
                "pos": t.start,
                "interesting": bool(_SPEC_TRIGGER.search(body)),
            }
        return defs

    def _merge_meta(self, meta, include_unresolved=True):
        self.fetches += meta.get("fetches", 0)
        self.failed += meta.get("failed", 0)
        self.notes.extend(meta.get("notes", []))
        self.errors.extend(meta.get("errors", []))
        if include_unresolved:
            self.unresolved.update(meta.get("unresolved", []))
        if meta.get("needs_game_proxy"):
            self.needs_game_proxy = True

    def _run_script_function(self, name, argvals):
        """Rewrite a copy of a script function body with literal params bound."""
        fdef = self.func_defs.get(name)
        if not fdef or fdef.get("vararg") or name in self.spec_stack:
            return None
        stack = self.spec_stack + (name,)
        child = Rewriter(fdef["body"], depth=self.depth, func_defs=self.func_defs,
                         spec_stack=stack, track_returns=True)
        child.env.update(self.env)
        for p in fdef["params"]:
            child.env.pop(p, None)
        for p, v in zip(fdef["params"], argvals):
            child.env[p] = v
        try:
            out, meta = child.run()
        except Exception:
            return None
        self._merge_meta(meta)
        return out, meta, list(child.returns)

    def _call_argvals(self, open_i, close_i):
        args = self._split_args(open_i, close_i)
        vals = []
        srcs = []
        for arg in args:
            if not arg:
                vals.append(None)
                srcs.append("nil")
                continue
            val, nxt = self.eval_expr(arg[0], arg[-1] + 1)
            if not isinstance(val, (str, int, float)) or isinstance(val, bool) or nxt != arg[-1] + 1:
                return None
            vals.append(val)
            srcs.append(self.src[self.sig[arg[0]].start:self.sig[arg[-1]].end])
        return vals, srcs

    def _eval_pcall_closure(self, arg):
        """Evaluate `pcall(function() ... end)` bodies that fetch a literal URL."""
        s = self.sig
        fn_i = arg[0]
        end_i = self._function_end(fn_i)
        if end_i is None or s[fn_i + 1].text != "(":
            return None
        pclose = self._match(fn_i + 1)
        if pclose is None or s[pclose + 1].text == ".":
            return None
        if any(s[k].kind == "name" for k in range(fn_i + 2, pclose)):
            return None
        body = self.src[s[pclose].end:s[end_i].start]
        child = Rewriter(body, depth=self.depth, func_defs=self.func_defs,
                         spec_stack=self.spec_stack, track_returns=True)
        child.env.update(self.env)
        try:
            _out, meta = child.run()
        except Exception:
            return None
        self._merge_meta(meta, include_unresolved=False)
        if child.returns:
            return (True, child.returns[-1])
        if meta.get("errors"):
            return (False, meta["errors"][-1])
        return None

    def _specialize_call(self, name, open_i, close_i):
        if name in self.spec_stack or len(self.spec_stack) >= 8:
            return None
        fdef = self.func_defs.get(name)
        if not fdef or fdef.get("vararg") or not fdef.get("interesting"):
            return None
        if self.is_root and self.sig[open_i - 1].start < fdef["pos"]:
            return None
        got = self._call_argvals(open_i, close_i)
        if got is None:
            return None
        vals, srcs = got
        res = self._run_script_function(name, vals)
        if res is None:
            return None
        out, _meta, _returns = res
        params_src = ", ".join(fdef["params"])
        return "(function(" + params_src + ")\n" + out + "\nend)(" + ", ".join(srcs) + ")"

    def _eval_script_call(self, name, open_i, close_i):
        if self.depth > 4 or name in self.spec_stack:
            return None
        fdef = self.func_defs.get(name)
        if not fdef or fdef.get("vararg"):
            return None
        if self.is_root and self.sig[open_i - 1].start < fdef["pos"]:
            return None
        got = self._call_argvals(open_i, close_i)
        if got is None:
            return None
        vals, _srcs = got
        res = self._run_script_function(name, vals)
        if res is None:
            return None
        _out, _meta, returns = res
        for val in reversed(returns):
            if isinstance(val, str):
                return val
        return None

    # ---------- token helpers ----------

    def _match(self, i, opening="(", closing=")"):
        if i >= len(self.sig) or self.sig[i].text != opening:
            return None
        pairs = {"(": ")", "{": "}", "[": "]"}
        stack = []
        for j in range(i, len(self.sig)):
            t = self.sig[j]
            if t.kind == "op" and t.text in pairs:
                stack.append(pairs[t.text])
            elif t.kind == "op" and t.text in (")", "}", "]"):
                if not stack or stack[-1] != t.text:
                    return None
                stack.pop()
                if not stack:
                    return j
        return None

    def _split_args(self, open_i, close_i):
        args = []
        cur = []
        depth = 0
        for j in range(open_i + 1, close_i):
            t = self.sig[j]
            if t.kind == "op" and t.text in ("(", "{", "["):
                depth += 1
            elif t.kind == "op" and t.text in (")", "}", "]"):
                depth -= 1
            if depth == 0 and t.kind == "op" and t.text == ",":
                args.append(cur)
                cur = []
            else:
                cur.append(j)
        if cur or args:
            args.append(cur)
        return args

    def _newline_before(self, i):
        if i <= 0:
            return True
        a = self.sig[i - 1].end
        b = self.sig[i].start
        return "\n" in self.src[a:b]

    def _stmt_start(self, i):
        if i == 0:
            return True
        prev = self.sig[i - 1]
        if prev.kind == "op" and prev.text in (";", ")", "}", "]"):
            return True
        if prev.kind == "name" and prev.text in ("then", "do", "else", "end", "repeat"):
            return True
        return self._newline_before(i)

    def _function_header_paren(self, close_i):
        # True when sig[close_i] closes a `function name(...)` / `function(...)` header.
        if close_i >= len(self.sig) or self.sig[close_i].text != ")":
            return False
        depth = 0
        open_i = None
        for j in range(close_i, -1, -1):
            t = self.sig[j]
            if t.kind == "op" and t.text == ")":
                depth += 1
            elif t.kind == "op" and t.text == "(":
                depth -= 1
                if depth == 0:
                    open_i = j
                    break
        if open_i is None:
            return False
        j = open_i - 1
        keywords = ("function", "local", "if", "while", "for", "return", "and", "or", "not",
                    "then", "do", "else", "elseif", "end", "in", "repeat", "until")
        while j >= 0 and self.sig[j].kind == "name" and self.sig[j].text not in keywords:
            j -= 1
            if j >= 0 and self.sig[j].kind == "op" and self.sig[j].text in (".", ":"):
                j -= 1
        return j >= 0 and self.sig[j].kind == "name" and self.sig[j].text == "function"

    def _needs_semi(self, i):
        # A statement beginning with `(` needs a leading `;` only when the previous
        # statement could otherwise be parsed as its callee. Never at block/chunk start.
        if i == 0:
            return False
        prev = self.sig[i - 1]
        if prev.kind == "op" and prev.text == ";":
            return False
        if not self._newline_before(i) and prev.text != ";":
            return False
        if prev.kind == "name":
            if prev.text in ("then", "do", "else", "repeat", "end", "true", "false", "nil",
                             "return", "local", "and", "or", "not", "function", "in", "until",
                             "if", "elseif", "while", "for"):
                if prev.text in ("then", "do", "else", "repeat"):
                    return False
                return prev.text in ("end", "true", "false", "nil")
            return True
        if prev.kind == "op":
            if prev.text in (")", "]", "}"):
                if prev.text == ")" and self._function_header_paren(i - 1):
                    return False
                return True
            if prev.text == "...":
                return True
            return False
        return prev.kind in ("number", "string")

    def _stmt_expr_end(self, j, hard_limit):
        """Index right after a simple expression: stops at top-level comma, ; or newline."""
        depth = 0
        k = j
        while k < hard_limit:
            t = self.sig[k]
            if t.kind == "op" and t.text in ("(", "{", "["):
                depth += 1
            elif t.kind == "op" and t.text in (")", "}", "]"):
                if depth == 0:
                    break
                depth -= 1
            if depth == 0:
                if t.kind == "op" and t.text in (",", ";"):
                    break
                if k > j and self._newline_before(k):
                    prev = self.sig[k - 1]
                    cont_prev = (prev.kind == "op" and prev.text not in (")", "]", "}"))
                    cont_prev = cont_prev or (prev.kind == "name" and prev.text in ("and", "or", "not"))
                    cont_next = (t.kind == "op" and t.text in ("..", "+", "-", "*", "/", "%", "^",
                                                               "==", "~=", "<", ">", "<=", ">=", "&", "|"))
                    cont_next = cont_next or (t.kind == "name" and t.text in ("and", "or"))
                    if not cont_prev and not cont_next:
                        break
            k += 1
        return k

    def _rhs_alias(self, j, hard_limit):
        """Detect request/http_request aliases like `local req = request`."""
        end = self._stmt_expr_end(j, hard_limit)
        last = end - 1
        if last < j or self.sig[last].kind != "name":
            return None
        name = self.sig[last].text
        if last - 2 >= j and self.sig[last - 1].text == "." and self.sig[last - 2].kind == "name":
            chain = self.sig[last - 2].text + "." + name
            return REQUEST if chain in ("syn.request", "http.request") else None
        if name in ("request", "http_request") or self.env.get(name) is REQUEST:
            return REQUEST
        return None

    # ---------- expression evaluator ----------

    def eval_expr(self, i, limit=None):
        """Evaluate a static string/table expression at sig index i."""
        if limit is None:
            limit = len(self.sig)
        parts = []
        j = i
        while True:
            val, j2 = self._eval_operand(j, limit)
            if val is None:
                # `unknown or <fallback>`: globals that are nil at runtime, such as
                # `(_ca920af6193 or "")` cache-busters in loader URLs.
                if j2 < limit and self.sig[j2].kind == "name" and self.sig[j2].text == "or":
                    val, j2 = self._eval_operand(j2 + 1, limit)
                    if val is None:
                        return None, j2
                else:
                    return None, j2
            parts.append(val)
            if j2 < limit and self.sig[j2].kind == "op" and self.sig[j2].text == "..":
                if not isinstance(parts[0], str):
                    return None, j2
                j = j2 + 1
                continue
            break
        if not parts:
            return None, j
        if len(parts) == 1:
            return parts[0], j2
        if all(isinstance(p, str) for p in parts):
            return "".join(parts), j2
        return None, j2

    def _eval_operand(self, j, limit):
        if j >= limit:
            return None, j
        t = self.sig[j]
        if t.kind == "string":
            return decode_lua_string(t.text), j + 1
        if t.kind == "number":
            return t.text, j + 1
        if t.kind == "op" and t.text == "{":
            tbl, nxt = self._parse_table(j)
            if tbl is None:
                return None, j + 1
            return tbl, nxt
        if t.kind == "op" and t.text == "(":
            c = self._match(j)
            if c is None or c >= limit:
                return None, j
            val, nxt = self.eval_expr(j + 1, c)
            if val is None or nxt != c:
                return None, c + 1
            return val, c + 1
        if t.kind != "name":
            return None, j + 1

        name = t.text
        nxt = self.sig[j + 1] if j + 1 < limit else None
        if nxt is not None and nxt.text == "(":
            c = self._match(j + 1)
            if c is None or c >= limit:
                return None, j + 1
            # A function defined in this chunk shadows executor globals such as HttpGet.
            if name in self.func_defs and self._prev_not_method(j):
                val = self._eval_script_call(name, j + 1, c)
                if val is not None:
                    return val, c + 1
                return None, c + 1
            if name in ("HttpGet", "HttpGetAsync") and name not in self.user_defs and self._prev_not_method(j):
                return self._handle_http_get(j, j + 1, c, False), c + 1
            if name == "HttpPost" and name not in self.user_defs and self._prev_not_method(j):
                return self._handle_http_post(j, j + 1, c, False), c + 1
            if (name in ("request", "http_request") or self.env.get(name) is REQUEST) \
                    and name not in self.user_defs and self._prev_not_method(j):
                return self._handle_request(j, j + 1, c, name), c + 1
            if name == "pcall" and name not in self.user_defs and self._prev_not_method(j):
                args = self._split_args(j + 1, c)
                if args and len(args[0]) == 3:
                    a0 = args[0]
                    if (self.env.get(self.sig[a0[0]].text) is GAME and self.sig[a0[1]].text == "."
                            and self.sig[a0[2]].text in ("HttpGet", "HttpGetAsync", "HttpPost")):
                        method = self.sig[a0[2]].text
                        url_idx = 2 if (len(args) > 2 and self._arg_is_game(args[1])) else 1
                        body_idx = (url_idx + 1) if method == "HttpPost" else None
                        kind, value = self._pcall_http_result(j, j + 1, c, method, url_idx, body_idx)
                        if kind == "ok":
                            return _Multi((True, value)), c + 1
                        if kind == "err":
                            return _Multi((False, value)), c + 1
                        return None, c + 1
                if args and self.sig[args[0][0]].text == "function":
                    got = self._eval_pcall_closure(args[0])
                    if got is not None:
                        return _Multi(got), c + 1
                return None, c + 1
            if name == "tostring":
                val, nx = self.eval_expr(j + 2, c)
                if isinstance(val, (str, int, float)) and nx == c:
                    return str(val), c + 1
                return None, c + 1
        if (name in ("syn", "http") and j + 3 < limit and self.sig[j + 1].text == "."
                and self.sig[j + 2].text == "request" and self.sig[j + 3].text == "("):
            c = self._match(j + 3)
            if c is not None and c < limit:
                return self._handle_request(j, j + 3, c, name), c + 1
        if (self.env.get(name) is GAME and j + 3 < limit and self.sig[j + 1].text in (":", ".")
                and self.sig[j + 2].text in ("HttpGet", "HttpGetAsync", "HttpPost")
                and self.sig[j + 3].text == "("):
            c = self._match(j + 3)
            if c is not None and c < limit:
                method = self.sig[j + 2].text
                if self.sig[j + 1].text == ".":
                    args = self._split_args(j + 3, c)
                    has_game = len(args) > 1 and self._arg_is_game(args[0])
                    if method == "HttpPost":
                        return self._handle_http_post(j, j + 3, c, True, 1 if has_game else 0, 2 if has_game else 1), c + 1
                    return self._handle_http_get(j, j + 3, c, True, 1 if has_game else 0), c + 1
                if method == "HttpPost":
                    return self._handle_http_post(j, j + 3, c, True), c + 1
                return self._handle_http_get(j, j + 3, c, True), c + 1

        val = self.env.get(name)
        jj = j + 1
        while jj < limit and self.sig[jj].kind == "op":
            if self.sig[jj].text == "." and jj + 1 < limit and self.sig[jj + 1].kind == "name":
                key = self.sig[jj + 1].text
                val = val.get(key) if isinstance(val, dict) else None
                jj += 2
                continue
            if (self.sig[jj].text == "[" and jj + 2 < limit and self.sig[jj + 1].kind == "string"
                    and self.sig[jj + 2].text == "]"):
                key = decode_lua_string(self.sig[jj + 1].text)
                val = val.get(key) if isinstance(val, dict) else None
                jj += 3
                continue
            break
        if val is GAME:
            return None, jj
        return val, jj

    def _prev_not_method(self, j):
        if j == 0:
            return True
        p = self.sig[j - 1]
        return not (p.kind == "op" and p.text in (".", ":"))

    # ---------- compat handlers ----------

    def _is_stmt_position(self, i):
        """True when sig[i] starts a statement, i.e. its expression value is discarded."""
        if i == 0:
            return True
        prev = self.sig[i - 1]
        if prev.kind == "op":
            if prev.text in (";", ")", "}", "]"):
                return True
            return False
        if prev.kind == "name":
            if prev.text in ("then", "do", "else", "end", "repeat"):
                return True
            if prev.text in ("and", "or", "not", "return", "local", "function",
                             "if", "elseif", "while", "for", "until", "in"):
                return False
        return self._newline_before(i)

    def _record_edit(self, start_i, close_i, replacement):
        # A literal table/string cannot be indexed or called without parens:
        # `request({...}).Body` -> `{...}.Body` is a Luau syntax error, so wrap
        # the replacement when a suffix (`.x`, `:m()`, `[k]`) follows the call.
        nxt = self.sig[close_i + 1] if close_i + 1 < len(self.sig) else None
        if (nxt is not None and nxt.kind == "op" and nxt.text in (".", ":", "[")
                and replacement.lstrip()[:1] in ('"', "'", "[", "{")):
            replacement = "(" + replacement + ")"
        # A bare string / table / function literal is not a Lua statement, so a
        # rewritten standalone call (`request{...}`) gets a harmless local.
        if self._is_stmt_position(start_i) and replacement.lstrip()[:1] in ('"', "'", "[", "{", "("):
            replacement = "local _ = " + replacement
        self.edits[(self.sig[start_i].start, self.sig[close_i].end)] = replacement

    def _mark_unresolved(self, is_method, what):
        if is_method:
            self.needs_game_proxy = True
        else:
            self.unresolved.add(what)

    def _eval_url_prefix(self, i, limit):
        """Leading static part of an URL concat whose tail is dynamic.

        `"https://host/loader?fresh=1" .. "&nonce=" .. nonce` yields
        `https://host/loader?fresh=1`; trailing `&name=` fragments are trimmed.
        """
        parts = []
        j = i
        while j < limit:
            val, j2 = self._eval_operand(j, limit)
            if val is None and j2 < limit and self.sig[j2].kind == "name" and self.sig[j2].text == "or":
                val, j2 = self._eval_operand(j2 + 1, limit)
            if not isinstance(val, str):
                break
            parts.append(val)
            j = j2
            if j < limit and self.sig[j].kind == "op" and self.sig[j].text == "..":
                j += 1
                continue
            break
        if not parts:
            return None
        url = "".join(parts)
        if not (url.startswith("http://") or url.startswith("https://")):
            return None
        url = re.sub(r"[?&][A-Za-z0-9_%.-]*=$", "", url)
        return url

    def _resolve_url(self, arg, soft_allowed=True):
        start = arg[0]
        limit = arg[-1] + 1
        url, nxt = self.eval_expr(start, limit)
        if isinstance(url, str) and nxt == limit:
            # A format template ("...%s...") or relative path is not a final URL:
            # leave the call unresolved so the script builds it at runtime.
            return (url, False) if _is_fetchable_url(url) else (None, False)
        if soft_allowed:
            prefix = self._eval_url_prefix(start, limit)
            if prefix and _is_fetchable_url(prefix):
                self.soft_urls.add(prefix)
                return prefix, True
        return None, False

    def _handle_http_get(self, start_i, paren_i, close_i, is_method, url_index=0):
        key = (self.sig[start_i].start, self.sig[close_i].end)
        if key in self.fetch_cache:
            kind, val = self.fetch_cache[key]
            return val if kind == "ok" else None
        args = self._split_args(paren_i, close_i)
        if len(args) <= url_index or not args[url_index]:
            self._mark_unresolved(is_method, "HttpGet")
            return None
        url, soft = self._resolve_url(args[url_index])
        if not isinstance(url, str):
            self._mark_unresolved(is_method, "HttpGet")
            return None
        return self._do_fetch(key, start_i, close_i, url, "GET", None, None, True,
                              soft=soft, is_method=is_method, what="HttpGet")

    def _handle_http_post(self, start_i, paren_i, close_i, is_method, url_index=0, body_index=1):
        key = (self.sig[start_i].start, self.sig[close_i].end)
        if key in self.fetch_cache:
            kind, val = self.fetch_cache[key]
            return val if kind == "ok" else None
        args = self._split_args(paren_i, close_i)
        if len(args) <= url_index or not args[url_index]:
            self._mark_unresolved(is_method, "HttpPost")
            return None
        url, soft = self._resolve_url(args[url_index])
        body = None
        if len(args) > body_index and args[body_index]:
            bval, _ = self.eval_expr(args[body_index][0], args[body_index][-1] + 1)
            if isinstance(bval, str):
                body = bval
        if not isinstance(url, str):
            self._mark_unresolved(is_method, "HttpPost")
            return None
        headers = None
        if isinstance(body, str) and body.lstrip()[:1] in ("{", "["):
            headers = {"Content-Type": "application/json"}
        return self._do_fetch(key, start_i, close_i, url, "POST", headers, body, True,
                              soft=soft, is_method=is_method, what="HttpPost")

    def _arg_is_game(self, arg):
        if len(arg) != 1:
            return False
        tok = self.sig[arg[0]]
        return tok.kind == "name" and self.env.get(tok.text) is GAME

    def _pcall_http_result(self, start_i, paren_i, close_i, method_name, url_index, body_index=None):
        """Fetch for `pcall(game.HttpGet, game, url)`; returns (kind, value)."""
        key = (self.sig[start_i].start, self.sig[close_i].end)
        if key in self.fetch_cache:
            kind, val = self.fetch_cache[key]
            return kind, val
        args = self._split_args(paren_i, close_i)
        if len(args) <= url_index or not args[url_index]:
            self._mark_unresolved(False, method_name)
            return "soft", None
        url, soft = self._resolve_url(args[url_index])
        if not isinstance(url, str):
            self._mark_unresolved(False, method_name)
            return "soft", None
        method = "POST" if method_name == "HttpPost" else "GET"
        body = None
        if method == "POST" and body_index is not None and len(args) > body_index and args[body_index]:
            bval, _ = self.eval_expr(args[body_index][0], args[body_index][-1] + 1)
            if isinstance(bval, str):
                body = bval
        try:
            resp = http_fetch(url, method=method, headers=None, body=body)
        except FetchError as ex:
            if soft:
                self._mark_unresolved(False, method_name)
                self.fetch_cache[key] = ("soft", None)
                return "soft", None
            self.failed += 1
            msg = "%s(%s) failed: %s" % (method, url, ex)
            self.errors.append(msg)
            self.notes.append("ERR " + msg)
            self.fetch_cache[key] = ("err", msg)
            return "err", msg
        if resp["status"] >= 400:
            if soft:
                self._mark_unresolved(False, method_name)
                self.fetch_cache[key] = ("soft", None)
                return "soft", None
            self.failed += 1
            msg = "%s(%s) failed: HTTP %d" % (method, url, resp["status"])
            self.errors.append(msg)
            self.notes.append("ERR " + msg)
            self.fetch_cache[key] = ("err", msg)
            return "err", msg
        self.fetches += 1
        self.notes.append("%s %s -> %d (%d bytes)" % (method, url, resp["status"], len(resp["body"])))
        self.fetch_cache[key] = ("ok", resp["body"])
        return "ok", resp["body"]

    def _handle_pcall_http(self, start_i, paren_i, close_i, method_name, url_index, body_index=None):
        """Resolve pcall(game.HttpGet, game, url) / pcall(game.HttpPost, game, url, body)."""
        kind, value = self._pcall_http_result(start_i, paren_i, close_i, method_name, url_index, body_index)
        if kind == "ok":
            self._record_edit(start_i, close_i, "(function() return true, %s end)()" % lua_string(value))
            return True
        if kind == "err":
            self._record_edit(start_i, close_i, "(function() return false, %s end)()" % lua_quote(value))
            return True
        return False

    def _parse_table(self, idx_a):
        """Parse a Lua table constructor at sig index idx_a (must be '{')."""
        if idx_a >= len(self.sig) or self.sig[idx_a].text != "{":
            return None, idx_a
        close = self._match(idx_a, "{", "}")
        if close is None:
            return None, idx_a
        out = {}
        j = idx_a + 1
        while j < close:
            t = self.sig[j]
            if t.kind == "op" and t.text in (",", ";"):
                j += 1
                continue
            key = None
            if (t.kind == "op" and t.text == "[" and j + 3 < close and self.sig[j + 1].kind == "string"
                    and self.sig[j + 2].text == "]" and self.sig[j + 3].text == "="):
                key = decode_lua_string(self.sig[j + 1].text)
                j += 4
            elif t.kind == "name" and j + 1 < close and self.sig[j + 1].text == "=":
                key = t.text
                j += 2
            if j < close and self.sig[j].text == "{":
                sub, _ = self._parse_table(j)
                val = sub
                c2 = self._match(j, "{", "}")
                j = (c2 + 1) if c2 is not None else close
            else:
                k = j
                depth = 0
                while k < close:
                    tx = self.sig[k]
                    if tx.kind == "op" and tx.text in ("(", "{", "["):
                        depth += 1
                    elif tx.kind == "op" and tx.text in (")", "}", "]"):
                        depth -= 1
                    elif depth == 0 and tx.kind == "op" and tx.text in (",", ";"):
                        break
                    k += 1
                if k == j:
                    j += 1
                    continue
                val, _ = self.eval_expr(j, k)
                if val is None:
                    prefix = self._eval_url_prefix(j, k)
                    if prefix:
                        self.soft_urls.add(prefix)
                        val = prefix
                j = k
            if key is not None:
                out[key] = val
        return out, close + 1

    def _handle_request(self, start_i, paren_i, close_i, call_name):
        key = (self.sig[start_i].start, self.sig[close_i].end)
        if key in self.fetch_cache:
            kind, val = self.fetch_cache[key]
            return val if kind == "ok" else None
        args = self._split_args(paren_i, close_i)
        if not args or not args[0] or self.sig[args[0][0]].text != "{":
            self._mark_unresolved(False, call_name)
            return None
        tbl, _ = self._parse_table(args[0][0])
        if not isinstance(tbl, dict):
            self._mark_unresolved(False, call_name)
            return None
        url = None
        for k in ("Url", "url", "URL"):
            if isinstance(tbl.get(k), str):
                url = tbl[k]
                break
        if not isinstance(url, str) or not _is_fetchable_url(url):
            self._mark_unresolved(False, call_name)
            return None
        method = "GET"
        for k in ("Method", "method"):
            if isinstance(tbl.get(k), str):
                method = tbl[k]
                break
        body = None
        for k in ("Body", "body"):
            if isinstance(tbl.get(k), str):
                body = tbl[k]
                break
        headers = {}
        for k in ("Headers", "headers"):
            hv = tbl.get(k)
            if isinstance(hv, dict):
                for hk, hvv in hv.items():
                    if isinstance(hvv, str):
                        headers[str(hk)] = hvv
        soft = url in self.soft_urls
        try:
            resp = http_fetch(url, method=method, headers=headers, body=body)
        except FetchError as ex:
            if soft:
                self._mark_unresolved(False, call_name)
                return None
            self.failed += 1
            msg = "%s(%s) failed: %s" % (call_name, url, ex)
            self.fetch_cache[key] = ("err", msg)
            self.errors.append(msg)
            self._record_edit(start_i, close_i, "__haumea_raise(%s)" % lua_quote(msg))
            self.notes.append("ERR " + msg)
            return None
        if soft and resp["status"] >= 400:
            self._mark_unresolved(False, call_name)
            return None
        self.fetches += 1
        result = {
            "StatusCode": resp["status"],
            "StatusMessage": resp["reason"],
            "Body": resp["body"],
            "Headers": resp["headers"],
            "Success": 200 <= resp["status"] < 400,
        }
        self.fetch_cache[key] = ("ok", result)
        self._record_edit(start_i, close_i, self._render_response_table(result))
        self.notes.append("%s %s -> %d (%d bytes)" % (method, url, resp["status"], len(resp["body"])))
        return result

    @staticmethod
    def _render_response_table(result):
        hdrs = ",".join("[%s]=%s" % (lua_quote(k), lua_quote(v)) for k, v in result["Headers"].items())
        return ("{StatusCode=%d,StatusMessage=%s,Success=%s,Headers={%s},Body=%s}"
                % (result["StatusCode"], lua_quote(result["StatusMessage"]),
                   "true" if result["Success"] else "false", hdrs,
                   lua_string(result["Body"])))

    def _do_fetch(self, key, start_i, close_i, url, method, headers, body, raise_on_status,
                  soft=False, is_method=False, what="HttpGet"):
        try:
            resp = http_fetch(url, method=method, headers=headers, body=body)
        except FetchError as ex:
            if soft:
                self._mark_unresolved(is_method, what)
                return None
            self.failed += 1
            msg = "%s(%s) failed: %s" % (method, url, ex)
            self.fetch_cache[key] = ("err", msg)
            self.errors.append(msg)
            self._record_edit(start_i, close_i, "__haumea_raise(%s)" % lua_quote(msg))
            self.notes.append("ERR " + msg)
            return None
        if raise_on_status and resp["status"] >= 400:
            if soft:
                self._mark_unresolved(is_method, what)
                return None
            self.failed += 1
            msg = "%s(%s) failed: HTTP %d" % (method, url, resp["status"])
            self.fetch_cache[key] = ("err", msg)
            self.errors.append(msg)
            self._record_edit(start_i, close_i, "__haumea_raise(%s)" % lua_quote(msg))
            self.notes.append("ERR " + msg)
            return None
        self.fetches += 1
        self.fetch_cache[key] = ("ok", resp["body"])
        self._record_edit(start_i, close_i, lua_string(resp["body"]))
        self.notes.append("%s %s -> %d (%d bytes)" % (method, url, resp["status"], len(resp["body"])))
        return resp["body"]

    def _handle_loadstring(self, start_i, paren_i, close_i):
        args = self._split_args(paren_i, close_i)
        if not args or not args[0]:
            self.unresolved.add("loadstring")
            return
        code, nxt = self.eval_expr(args[0][0], args[0][-1] + 1)
        if not isinstance(code, str) or nxt != args[0][-1] + 1:
            self.unresolved.add("loadstring")
            return
        code = code.lstrip("\ufeff")
        if not is_valid_luau(code):
            self.notes.append("loadstring source is not valid Luau (%d bytes); not inlined" % len(code))
            self.unresolved.add("loadstring")
            return
        if self.depth < 4:
            inner, meta = preprocess(code, self.depth + 1)
            self.fetches += meta["fetches"]
            self.failed += meta["failed"]
            self.errors.extend(meta["errors"])
            self.notes.extend(meta["notes"])
            self.unresolved.update(meta["unresolved"])
            if meta["needs_game_proxy"]:
                self.needs_game_proxy = True
            code = inner
        self.notes.append("loadstring inlined (%d bytes)" % len(code))
        # Lua loadstring chunks are vararg functions: `...` at chunk top level is legal.
        body = "(function(...)\n" + code + "\nend)"
        if self._is_stmt_position(start_i):
            replacement = "local _ = " + body
        else:
            replacement = (";" if self._needs_semi(start_i) else "") + body
        self._record_edit(start_i, close_i, replacement)

    # ---------- scanner ----------

    def _bind_env(self, name, val):
        if isinstance(val, (str, dict, int, float)) or val is GAME or val is REQUEST:
            self.env[name] = val
        else:
            self.env.pop(name, None)

    def _eval_rhs(self, j, n):
        if j >= n:
            return None, j
        alias = self._rhs_alias(j, n)
        if alias is not None:
            return alias, self._stmt_expr_end(j, n)
        tok = self.sig[j]
        tok2 = self.sig[j + 1] if j + 1 < n else None
        if (tok.kind == "name" and self.env.get(tok.text) is GAME
                and (tok2 is None or not (tok2.kind == "op" and tok2.text in (".", ":", "(", "[")))):
            return GAME, j + 1
        return self.eval_expr(j, n)

    def _track_local(self, i):
        s = self.sig
        n = len(s)
        if i + 1 >= n or s[i + 1].kind != "name":
            return
        j = i + 1
        names = []
        while j < n and s[j].kind == "name":
            names.append(s[j].text)
            j += 1
            if j < n and s[j].text == ",":
                j += 1
                continue
            break
        if j < n and s[j].text == "=":
            j += 1
            k = 0
            while k < len(names):
                val, nxt = self._eval_rhs(j, n)
                if isinstance(val, _Multi):
                    for m, v in enumerate(val.values):
                        if k + m < len(names):
                            self._bind_env(names[k + m], v)
                    k += max(1, len(val.values))
                else:
                    self._bind_env(names[k], val)
                    k += 1
                if nxt <= j:
                    break
                j = nxt
                if k < len(names) and j < n and s[j].text == ",":
                    j += 1
                    continue
                break
            while k < len(names):
                self.env.pop(names[k], None)
                k += 1
        else:
            for nm in names:
                self.env.pop(nm, None)

    def run(self):
        s = self.sig
        n = len(s)
        i = 0
        while i < n:
            t = s[i]
            if t.kind != "name":
                i += 1
                continue

            if t.text == "local":
                if self.block_depth_at[i] == 0:
                    self._track_local(i)
                else:
                    # Declared inside a conditional/loop block: not a stable value.
                    j = i + 1
                    while j < n and s[j].kind == "name":
                        self.env.pop(s[j].text, None)
                        j += 1
                        if j < n and s[j].text == ",":
                            j += 1
                            continue
                        break
                i += 1
                continue

            if t.text == "return" and self.track_returns and self.fn_depth_at[i] == 0 and i + 1 < n:
                val, _nx = self.eval_expr(i + 1, n)
                if isinstance(val, str):
                    self.returns.append(val)

            prev = s[i - 1] if i > 0 else None
            nxt = s[i + 1] if i + 1 < n else None
            nxt2 = s[i + 2] if i + 2 < n else None
            prev_dot = prev is not None and prev.kind == "op" and prev.text in (".", ":")
            prev_fn = prev is not None and prev.kind == "name" and prev.text == "function"

            # call to a script-defined wrapper with literal args: inline a specialized copy
            if (t.text in self.func_defs and not prev_dot and not prev_fn
                    and nxt is not None and nxt.text == "(" and t.text not in self.spec_stack):
                c = self._match(i + 1)
                if c is not None:
                    rep = self._specialize_call(t.text, i + 1, c)
                    if rep is not None:
                        self._record_edit(i, c, rep)
                        i = c + 1
                        continue

            # plain assignment at statement level: env tracking / game alias
            if nxt is not None and nxt.kind == "op" and nxt.text == "=" and self._stmt_start(i):
                if self.block_depth_at[i] == 0:
                    val, _nxt = self._eval_rhs(i + 2, n)
                    self._bind_env(t.text, val)
                else:
                    self.env.pop(t.text, None)

            # loadstring(...)
            if (t.text == "loadstring" and not prev_dot and not prev_fn and nxt is not None
                    and nxt.text == "(" and "loadstring" not in self.user_defs):
                c = self._match(i + 1)
                if c is not None:
                    self._handle_loadstring(i, i + 1, c)
                    i = c + 1
                    continue

            # pcall(game.HttpGet, game, url) / pcall(game.HttpGetAsync, game, url)
            if (t.text == "pcall" and not prev_dot and not prev_fn and nxt is not None
                    and nxt.text == "(" and "pcall" not in self.user_defs
                    and "pcall" not in self.func_defs):
                c = self._match(i + 1)
                if c is not None:
                    args = self._split_args(i + 1, c)
                    if args and len(args[0]) == 3:
                        a0 = args[0]
                        if (self.env.get(s[a0[0]].text) is GAME and s[a0[1]].text == "."
                                and s[a0[2]].text in ("HttpGet", "HttpGetAsync", "HttpPost")):
                            method = s[a0[2]].text
                            url_idx = 2 if (len(args) > 2 and self._arg_is_game(args[1])) else 1
                            body_idx = (url_idx + 1) if method == "HttpPost" else None
                            if self._handle_pcall_http(i, i + 1, c, method, url_idx, body_idx):
                                i = c + 1
                                continue

            # aliased request/http_request call, e.g. `local req = request; req({...})`
            if (self.env.get(t.text) is REQUEST and not prev_dot and not prev_fn
                    and nxt is not None and nxt.text == "(" and t.text not in self.user_defs):
                c = self._match(i + 1)
                if c is not None:
                    self._handle_request(i, i + 1, c, t.text)
                    i = c + 1
                    continue

            # global HttpGet / HttpGetAsync / HttpPost / request / http_request
            if (t.text in ("HttpGet", "HttpGetAsync", "HttpPost", "request", "http_request")
                    and not prev_dot and not prev_fn and nxt is not None and nxt.text == "("
                    and t.text not in self.user_defs and t.text not in self.func_defs):
                c = self._match(i + 1)
                if c is not None:
                    if t.text in ("HttpGet", "HttpGetAsync"):
                        self._handle_http_get(i, i + 1, c, False)
                    elif t.text == "HttpPost":
                        self._handle_http_post(i, i + 1, c, False)
                    else:
                        self._handle_request(i, i + 1, c, t.text)
                    i = c + 1
                    continue

            # syn.request(...) / http.request(...)
            if (t.text in ("syn", "http") and not prev_dot and nxt is not None and nxt.text == "."
                    and nxt2 is not None and nxt2.text == "request" and i + 3 < n
                    and s[i + 3].text == "(" and "request" not in self.user_defs):
                c = self._match(i + 3)
                if c is not None:
                    self._handle_request(i, i + 3, c, t.text)
                    i = c + 1
                    continue

            # <gameAlias>:HttpGet(...) / game.HttpGet(game, ...) / :HttpPost(...)
            if (self.env.get(t.text) is GAME and nxt is not None and nxt.kind == "op"
                    and nxt.text in (":", ".") and nxt2 is not None
                    and nxt2.text in ("HttpGet", "HttpGetAsync", "HttpPost") and i + 3 < n
                    and s[i + 3].text == "("):
                c = self._match(i + 3)
                if c is not None:
                    if nxt.text == ".":
                        args = self._split_args(i + 3, c)
                        has_game = len(args) > 1 and self._arg_is_game(args[0])
                        if nxt2.text == "HttpPost":
                            self._handle_http_post(i, i + 3, c, True, 1 if has_game else 0, 2 if has_game else 1)
                        else:
                            self._handle_http_get(i, i + 3, c, True, 1 if has_game else 0)
                    elif nxt2.text == "HttpPost":
                        self._handle_http_post(i, i + 3, c, True)
                    else:
                        self._handle_http_get(i, i + 3, c, True)
                    i = c + 1
                    continue

            i += 1
        return self._finish()

    def _finish(self):
        spans = sorted(self.edits.items(), key=lambda kv: -(kv[0][1] - kv[0][0]))
        accepted = []
        for (a, b), rep in spans:
            if any(not (b <= x or a >= y) for (x, y), _r in accepted):
                continue
            accepted.append(((a, b), rep))
        accepted.sort(key=lambda kv: kv[0][0])
        out = []
        pos = 0
        for (a, b), rep in accepted:
            out.append(self.src[pos:a])
            out.append(rep)
            pos = b
        out.append(self.src[pos:])
        meta = {
            "fetches": self.fetches,
            "failed": self.failed,
            "errors": self.errors,
            "unresolved": sorted(self.unresolved),
            "needs_game_proxy": self.needs_game_proxy,
            "notes": self.notes,
        }
        return "".join(out), meta


def _lp_config_literal(source):
    m = re.search(r"local\s+_LP_CONFIG\s*=\s*\{", source)
    if not m:
        return None
    start = source.find("{", m.start())
    depth = 0
    quote = None
    i = start
    n = len(source)
    while i < n:
        ch = source[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[start:i + 1]
        i += 1
    return None


def _luaprotect_preprocess(source):
    """Report unsupported LuaProtect loaders clearly instead of inlining a broken runner."""
    if ("_LP_CONFIG" not in source or "_LP_RUNNER_CONFIG" not in source
            or "loadstring(_s)" not in source or "game.HttpGet, game," not in source):
        return None
    hm = re.search(r'local\s+_h\s*,\s*_n\s*=\s*"([0-9a-fA-F]+)"\s*,\s*(\d+)', source)
    if not hm:
        return None
    prompt = bool(re.search(r'RUNNER_KEY_PROMPT\s*=\s*"?1"?', source))
    placeholder = bool(re.search(r'script_key\s*=\s*["\'](?:KEY_HERE|YOUR_KEY_HERE|)$' , source, re.M))
    if prompt or placeholder:
        msg = ("[LuaProtect] this hub is key-protected and needs a valid LuaProtect key "
               "(script_key) plus runtime network access; Haumea cannot fetch keys at runtime. "
               "Use a keyless version of the script.")
    else:
        msg = ("[LuaProtect] protected runner needs runtime HTTP/WebSocket and dynamic loadstring "
               "which are not available in Roblox; use a keyless unprotected version.")
    return "__haumea_raise(%s)\n" % lua_quote(msg), {
        "fetches": 0, "failed": 0, "errors": [], "unresolved": [],
        "needs_game_proxy": False, "notes": ["luaprotect unsupported: " + msg[:160]],
    }


_HOSTVM_BUDGET = 55.0
_DYNAMIC_MARKERS = (
    "game:HttpGet", "game.HttpGet", "game:HttpGetAsync", "HttpGet(", "HttpPost(",
    "GetAsync(", "HttpPostAsync(", "request(", "http_request", "syn.request",
    "loadstring(", "loadstring ",
)


_GAME_ID_RE = re.compile(
    r'GameId[^\n]{0,160}?["\'](\d{6,16})["\']|["\'](\d{6,16})["\'][^\n]{0,160}?GameId')
_ROOT_PLACE_CACHE = {}


def _script_game_id(*texts):
    """Universe id a loader gate compares against game.GameId, if literal."""
    for text in texts:
        if not text:
            continue
        m = _GAME_ID_RE.search(text)
        if m:
            return int(m.group(1) or m.group(2))
    return None


def _root_place_for_game(game_id):
    """Roblox root place id for a universe id (LuaGuard verifies placeId)."""
    if game_id in _ROOT_PLACE_CACHE:
        return _ROOT_PLACE_CACHE[game_id]
    place_id = None
    try:
        resp = http_fetch("https://games.roblox.com/v1/games?universeIds=%d" % game_id)
        data = json.loads(resp.get("body") or "{}").get("data") or []
        if data and data[0].get("rootPlaceId"):
            place_id = int(data[0]["rootPlaceId"])
    except Exception:
        place_id = None
    _ROOT_PLACE_CACHE[game_id] = place_id
    return place_id


def _needs_hostvm(out, meta):
    if meta.get("unresolved") or meta.get("failed"):
        return True
    if any(m in out for m in _DYNAMIC_MARKERS):
        return True
    # Static loadstring inlining can pull in an opaque VM (Luraph/Centurion) that
    # computes its next loadstring/HTTP calls at runtime without any literal marker.
    for note in meta.get("notes", []):
        m = re.match(r"loadstring inlined \((\d+) bytes\)", str(note))
        if m and int(m.group(1)) >= 4096:
            return True
    head = out[:600].lower()
    if ("luraph obfuscator" in head or "protected by nyxfuscate" in head
            or "luaguard.noic.fun" in head or "obfuscated with centurion" in head):
        return True
    return False


def _payload_inlined(payload, out):
    """True when the static rewrite already inlined this payload as executed code.

    Checking for the bare text is not enough: a loader can keep the real hub as an
    unprocessed string literal while executing a different (stale/offline) chunk.
    Loadstring inlining always wraps the processed payload in `(function(...)`.
    """
    if not payload or len(payload) > len(out):
        return False
    probe = payload[:600]
    return bool(probe) and ("(function(...)\n" + probe) in out


def _ls_inlined(src_norm, out_norm):
    """True only when a loadstring chunk sits inside an exec wrapper in `out`.

    A loader can keep the real script as a plain long string (`a=[===[...]===]`)
    and call `loadstring(a)` at runtime. The text then appears in `out` even
    though it was never inlined as executed code. Statically inlined chunks are
    always wrapped as `(function(...)\n<chunk>\nend)` by _handle_loadstring.
    """
    marker = "(function(...)\n"
    start = 0
    while True:
        i = out_norm.find(src_norm, start)
        if i < 0:
            return False
        if i >= len(marker) and out_norm[i - len(marker):i] == marker:
            return True
        start = i + 1


def _collect_runtime_maps(res, out):
    """Pick runtime HTTP responses / loadstring chunks not already inlined in `out`."""
    import hostvm
    out_norm = out.replace("\r\n", "\n").replace("\r", "\n")
    ls_sources = []
    seen = set()
    ls_total = 0
    for s in res.get("sources") or []:
        if not s or not s.strip() or hostvm.is_analytics_source(s):
            continue
        if hostvm.is_probe_source(s):
            continue
        if s in seen:
            continue
        s_norm = s.replace("\r\n", "\n").replace("\r", "\n")
        # Obfuscated chunks often share the same header; only skip a chunk when
        # it is already present in the output as executed code, not when the
        # same text is only embedded as a string literal for a runtime call.
        if len(s_norm) >= 64 and _ls_inlined(s_norm, out_norm):
            continue
        # Chunks are embedded into the prelude as function bodies. Only keep
        # sources the Luau compiler accepts; error bodies (e.g. "404: Not
        # Found") passed to loadstring must not become raw code in the wrapper.
        if not is_valid_luau(s_norm):
            continue
        if ls_total + len(s) > 4 * 1024 * 1024:
            continue
        seen.add(s)
        ls_sources.append(s)
        ls_total += len(s)
    http_entries = []
    http_seen = set()
    http_total = 0
    for e in res.get("response_log") or []:
        body = e.get("resp_body") or ""
        if hostvm.is_probe_source(body):
            continue
        sig = (e.get("method"), e.get("url"), e.get("body"))
        if sig in http_seen:
            continue
        body_norm = body.replace("\r\n", "\n").replace("\r", "\n")
        if len(body_norm) >= 64 and body_norm in out_norm:
            continue
        sz = len(body) + len(e.get("url") or "") + len(e.get("body") or "")
        if http_total + sz > 4 * 1024 * 1024:
            continue
        http_seen.add(sig)
        http_entries.append(e)
        http_total += sz
    return ls_sources, http_entries


_B64_DECODER_LUA = (
    'local __haumea_b64chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"\n'
    'local function __haumea_b64buf(s, n)\n'
    '  local map = {}\n'
    '  for i = 1, 64 do map[string.byte(__haumea_b64chars, i)] = i - 1 end\n'
    '  local b = buffer.create(n)\n'
    '  local p = 0\n'
    '  local i = 1\n'
    '  local len = #s\n'
    '  while i + 3 <= len and p < n do\n'
    '    local a, b2, c, d = string.byte(s, i, i + 3)\n'
    '    local va, vb = map[a], map[b2]\n'
    '    if not va or not vb then break end\n'
    '    local x = va * 262144 + vb * 4096 + (map[c] or 0) * 64 + (map[d] or 0)\n'
    '    buffer.writeu8(b, p, math.floor(x / 65536) % 256)\n'
    '    p = p + 1\n'
    '    if c ~= 61 and p < n then\n'
    '      buffer.writeu8(b, p, math.floor(x / 256) % 256)\n'
    '      p = p + 1\n'
    '    end\n'
    '    if d ~= 61 and p < n then\n'
    '      buffer.writeu8(b, p, x % 256)\n'
    '      p = p + 1\n'
    '    end\n'
    '    i = i + 4\n'
    '  end\n'
    '  return b\n'
    'end\n'
)


def _buffer_payload_source(payload, buf):
    """Inline a loadstring payload that expects a captured runtime buffer argument."""
    b64 = base64.b64encode(buf).decode("ascii")
    return (
        _B64_DECODER_LUA +
        "local __haumea_buf = __haumea_b64buf(" + lua_string(b64) + ", " + str(len(buf)) + ")\n"
        "local __haumea_chunk = function(...)\n"
        + payload + "\nend\n"
        "local __haumea_res = __haumea_chunk(__haumea_buf)\n"
        "if type(__haumea_res) == \"function\" then\n"
        "  return __haumea_res()\n"
        "end\n"
        "return __haumea_res\n"
    )


def _preprocess_with_hostvm(source, out, meta, depth):
    """Run the host Luau sandbox to discover payloads that only exist at runtime."""
    if os.environ.get("HAUMEA_NO_HOSTVM") == "1":
        return out, meta
    try:
        import hostvm
        if not hostvm.available():
            return out, meta
        # Loader gates compare game.GameId against a literal universe id and
        # LuaGuard validates game.PlaceId on delivery; emulate the matching game.
        resolve_kwargs = {}
        gid = _script_game_id(out, source)
        if gid is not None:
            pid = _root_place_for_game(gid)
            if pid:
                resolve_kwargs["game_id"] = gid
                resolve_kwargs["place_id"] = pid
                meta["notes"].append("hostvm game id %d place id %d" % (gid, pid))
        res = hostvm.resolve(source, budget=_HOSTVM_BUDGET, **resolve_kwargs)
    except Exception as ex:
        meta["notes"].append("hostvm skipped: %s" % str(ex)[:180])
        return out, meta
    meta["notes"].append(
        "hostvm rounds=%s reqs=%s ls=%s result=%s" % (
            res.get("rounds"), res.get("requests"), res.get("loadstrings"),
            str(res.get("result"))[:120]))
    if res.get("rounds"):
        meta["hostvm"] = True
    if res.get("key_bypass"):
        meta["key_bypass"] = list(res["key_bypass"])
        meta["notes"].append("key gate mocked on host: " + ", ".join(res["key_bypass"][:4]))
    ls_sources, http_entries = _collect_runtime_maps(res, out)
    if ls_sources:
        meta["runtime_ls"] = ls_sources
        meta["notes"].append("runtime loadstring map: %d chunk(s), %d bytes not inlined" % (
            len(ls_sources), sum(len(s) for s in ls_sources)))
    if http_entries:
        meta["runtime_http"] = http_entries
        meta["notes"].append("runtime http map: %d response(s)" % len(http_entries))
    cand = res.get("source")
    if cand and not is_valid_luau(cand):
        meta["notes"].append(
            "hostvm payload is not valid Luau (%d bytes, chunk #%s); not inlined" % (
                len(cand), res.get("index")))
        return out, meta
    if not cand:
        return out, meta
    idx = res.get("index")
    call_args = res.get("ls_call_args") or {}
    nargs = call_args.get(idx + 1, 0) if isinstance(idx, int) else 0
    if nargs > 0:
        buf = (res.get("ls_buffers") or {}).get(idx + 1) if isinstance(idx, int) else None
        if nargs == 1 and buf and not meta.get("failed") and "__haumea_raise(" not in out:
            inlined = _buffer_payload_source(cand, buf)
            sha = hashlib.sha256(cand.encode("utf-8", "replace")).hexdigest()
            bsha = hashlib.sha256(buf).hexdigest()
            notes = [str(n) for n in (meta.get("notes") or [])
                     if not str(n).startswith(("runtime loadstring map:", "runtime http map:"))]
            return inlined, {
                "fetches": meta.get("fetches", 0),
                "failed": 0,
                "errors": [],
                "unresolved": [],
                "needs_game_proxy": False,
                "hostvm": True,
                "notes": notes + [
                    "hostvm payload inlined with runtime buffer arg (%d bytes, sha256 %s, chunk #%s; buffer %d bytes, sha256 %s)" % (
                        len(cand), sha[:16], idx, len(buf), bsha[:16]),
                    "runtime loader chain skipped; final chunk called directly",
                ],
            }
        meta["notes"].append(
            "hostvm payload chunk #%s needs %d runtime arg(s); keeping loader with runtime loadstring map" % (
                idx, nargs))
        return out, meta
    if (ls_sources or http_entries) and not meta.get("failed") and "__haumea_raise(" not in out:
        meta["notes"].append(
            "runtime maps cover dynamic calls; keeping loader instead of chunk #%s" % idx)
        meta["hostvm"] = True
        return out, meta
    try:
        c_out, c_meta = preprocess(cand, depth=depth + 1)
    except Exception as ex:
        meta["notes"].append("hostvm payload preprocess failed: %s" % str(ex)[:180])
        return out, meta
    sha = hashlib.sha256(cand.encode("utf-8", "replace")).hexdigest()
    if _payload_inlined(c_out, out):
        meta["notes"].append("hostvm payload already inlined (%d bytes, sha256 %s, chunk #%s)" % (
            len(cand), sha[:16], idx))
        return out, meta
    merged = dict(c_meta)
    if "runtime_http" in meta:
        merged["runtime_http"] = meta["runtime_http"]
    if "runtime_ls" in meta:
        ls_keep = [s for s in meta["runtime_ls"] if s != cand]
        if ls_keep:
            merged["runtime_ls"] = ls_keep
    merged["fetches"] = meta.get("fetches", 0) + c_meta.get("fetches", 0)
    merged["failed"] = meta.get("failed", 0) + c_meta.get("failed", 0)
    merged["errors"] = list(meta.get("errors", [])) + list(c_meta.get("errors", []))
    merged["notes"] = (
        ["hostvm payload inlined (%d bytes, sha256 %s, chunk #%s)" % (
            len(cand), sha[:16], idx)]
        + list(c_meta.get("notes", []))
    )
    merged["hostvm"] = True
    return c_out, merged


_PRE_DISK_TTL = 600.0
_PRE_DISK_VERSION = "haumea-pre-v2"


def _pre_disk_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "Haumea", "cache", "preprocess")
    os.makedirs(d, exist_ok=True)
    return d


def _pre_disk_path(source):
    h = hashlib.sha256()
    h.update(_PRE_DISK_VERSION.encode("ascii"))
    h.update(b"|")
    h.update(source.encode("utf-8", "replace"))
    return os.path.join(_pre_disk_dir(), h.hexdigest() + ".json")


def _pre_disk_get(source):
    if os.environ.get("HAUMEA_NO_PRE_CACHE"):
        return None
    try:
        with open(_pre_disk_path(source), "r", encoding="utf-8") as f:
            data = json.load(f)
        if time.time() - float(data.get("ts", 0)) > _PRE_DISK_TTL:
            return None
        out = data.get("out")
        meta = data.get("meta")
        if isinstance(out, str) and isinstance(meta, dict):
            return out, meta
    except Exception:
        pass
    return None


def _pre_disk_put(source, out, meta):
    if os.environ.get("HAUMEA_NO_PRE_CACHE"):
        return
    try:
        path = _pre_disk_path(source)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "out": out, "meta": meta}, f)
        os.replace(tmp, path)
    except Exception:
        pass


def preprocess(source, depth=0):
    if depth == 0:
        _FETCH_MEMO.clear()
        cached = _pre_disk_get(source)
        if cached is not None:
            return cached
    lp = _luaprotect_preprocess(source)
    if lp is not None:
        return lp
    _prefetch_urls(source)
    out, meta = Rewriter(source, depth=depth).run()
    if depth == 0 and _needs_hostvm(out, meta):
        out, meta = _preprocess_with_hostvm(source, out, meta, depth)
    if depth == 0:
        _pre_disk_put(source, out, meta)
    return out, meta

