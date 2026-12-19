# Haumea compat layer - resolves executor-style HTTP / loadstring calls before
# the Luau compiler sees the script. Injected scripts run inside Roblox's own
# sandbox where game:HttpGet and friends do not exist, so literal (or statically
# resolvable) HTTP calls are fetched here on the host and inlined as Lua values.
import hashlib
import re
import urllib.error
import urllib.request

# Most script hosts (LuaProtect CDN, etc.) only answer requests that look like
# they come from the Roblox client, which is what executor HTTP calls send.
UA = "Roblox/WinInet"
UA_FALLBACK = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
               "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
MAX_BYTES = 8 * 1024 * 1024
FETCH_TIMEOUT = 12.0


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
    """Render arbitrary text as a safe Lua long string literal."""
    s = value.replace("\r\n", "\n").replace("\r", "\n")
    level = 0
    while True:
        close = "]" + "=" * level + "]"
        if close not in s:
            break
        level += 1
    opening = "[" + "=" * level + "["
    prefix = "\n" if s.startswith("\n") else ""
    return opening + prefix + s + close


def lua_quote(value):
    s = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return '"' + s + '"'


class FetchError(Exception):
    pass


def http_fetch(url, method="GET", headers=None, body=None, timeout=FETCH_TIMEOUT):
    if not isinstance(url, str) or not url:
        raise FetchError("empty URL")
    low = url.lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        raise FetchError("unsupported URL scheme")
    url = url.replace(" ", "%20")
    custom = {}
    if headers:
        for k, v in headers.items():
            if isinstance(k, str) and v is not None:
                custom[str(k)] = str(v)
    has_ua = any(k.lower() == "user-agent" for k in custom)
    if has_ua:
        profiles = [None]
    elif UA:
        profiles = [UA, UA_FALLBACK]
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
        for k, v in custom.items():
            if ua and not has_ua and k.lower() == "user-agent":
                continue
            hdrs[k] = v
        for attempt in range(2):
            req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    content = r.read(MAX_BYTES + 1)
                    if len(content) > MAX_BYTES:
                        raise FetchError("response exceeds %d bytes" % MAX_BYTES)
                    return {
                        "status": r.status,
                        "reason": str(r.reason or ""),
                        "headers": {str(k).lower(): str(v) for k, v in r.headers.items()},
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
                if e.code in (403, 406, 429, 503) and pi + 1 < len(profiles):
                    last_resp = resp
                    break
                return resp
            except FetchError:
                raise
            except Exception as e:
                last_exc = e
                if attempt == 0:
                    _time.sleep(0.4)
                    continue
                break
    if last_resp is not None:
        return last_resp
    raise FetchError(str(last_exc) or "request failed")


class _GameSentinel:
    def __repr__(self):
        return "GAME"


GAME = _GameSentinel()


class Rewriter:
    def __init__(self, source, depth=0):
        self.src = source
        self.depth = depth
        self.toks = tokenize(source)
        self.sig = [t for t in self.toks if t.kind not in ("ws", "comment")]
        self.edits = {}          # (start, end) -> replacement
        self.fetch_cache = {}    # (start, end) -> ("ok", value) | ("err", msg)
        self.env = {"game": GAME}
        self.notes = []
        self.errors = []
        self.fetches = 0
        self.failed = 0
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
        if prev.kind == "op" and prev.text == ";":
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
            return parts[0], j
        if all(isinstance(p, str) for p in parts):
            return "".join(parts), j
        return None, j

    def _eval_operand(self, j, limit):
        if j >= limit:
            return None, j
        t = self.sig[j]
        if t.kind == "string":
            return decode_lua_string(t.text), j + 1
        if t.kind == "number":
            return t.text, j + 1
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
            if name in ("HttpGet", "HttpGetAsync") and name not in self.user_defs and self._prev_not_method(j):
                return self._handle_http_get(j, j + 1, c, False), c + 1
            if name == "HttpPost" and name not in self.user_defs and self._prev_not_method(j):
                return self._handle_http_post(j, j + 1, c, False), c + 1
            if name in ("request", "http_request") and name not in self.user_defs and self._prev_not_method(j):
                return self._handle_request(j, j + 1, c, name), c + 1
            if name == "tostring":
                val, nx = self.eval_expr(j + 2, c)
                if isinstance(val, str) and nx == c:
                    return val, c + 1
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

    def _record_edit(self, start_i, close_i, replacement):
        self.edits[(self.sig[start_i].start, self.sig[close_i].end)] = replacement

    def _mark_unresolved(self, is_method, what):
        if is_method:
            self.needs_game_proxy = True
        else:
            self.unresolved.add(what)

    def _handle_http_get(self, start_i, paren_i, close_i, is_method, url_index=0):
        key = (self.sig[start_i].start, self.sig[close_i].end)
        if key in self.fetch_cache:
            kind, val = self.fetch_cache[key]
            return val if kind == "ok" else None
        args = self._split_args(paren_i, close_i)
        if len(args) <= url_index or not args[url_index]:
            self._mark_unresolved(is_method, "HttpGet")
            return None
        url, _ = self.eval_expr(args[url_index][0], args[url_index][-1] + 1)
        if not isinstance(url, str):
            self._mark_unresolved(is_method, "HttpGet")
            return None
        return self._do_fetch(key, start_i, close_i, url, "GET", None, None, True)

    def _handle_http_post(self, start_i, paren_i, close_i, is_method, url_index=0, body_index=1):
        key = (self.sig[start_i].start, self.sig[close_i].end)
        if key in self.fetch_cache:
            kind, val = self.fetch_cache[key]
            return val if kind == "ok" else None
        args = self._split_args(paren_i, close_i)
        if len(args) <= url_index or not args[url_index]:
            self._mark_unresolved(is_method, "HttpPost")
            return None
        url, _ = self.eval_expr(args[url_index][0], args[url_index][-1] + 1)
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
        return self._do_fetch(key, start_i, close_i, url, "POST", headers, body, True)

    def _arg_is_game(self, arg):
        if len(arg) != 1:
            return False
        tok = self.sig[arg[0]]
        return tok.kind == "name" and self.env.get(tok.text) is GAME

    def _handle_pcall_http(self, start_i, paren_i, close_i, method_name, url_index, body_index=None):
        """Resolve pcall(game.HttpGet, game, url) / pcall(game.HttpPost, game, url, body)."""
        args = self._split_args(paren_i, close_i)
        if len(args) <= url_index or not args[url_index]:
            return False
        url, _ = self.eval_expr(args[url_index][0], args[url_index][-1] + 1)
        if not isinstance(url, str):
            return False
        method = "POST" if method_name == "HttpPost" else "GET"
        body = None
        if method == "POST" and body_index is not None and len(args) > body_index and args[body_index]:
            bval, _ = self.eval_expr(args[body_index][0], args[body_index][-1] + 1)
            if isinstance(bval, str):
                body = bval
        try:
            resp = http_fetch(url, method=method, headers=None, body=body)
        except FetchError as ex:
            self.failed += 1
            msg = "%s(%s) failed: %s" % (method, url, ex)
            self.errors.append(msg)
            self._record_edit(start_i, close_i, "(function() return false, %s end)()" % lua_quote(msg))
            self.notes.append("ERR " + msg)
            return True
        if resp["status"] >= 400:
            self.failed += 1
            msg = "%s(%s) failed: HTTP %d" % (method, url, resp["status"])
            self.errors.append(msg)
            self._record_edit(start_i, close_i, "(function() return false, %s end)()" % lua_quote(msg))
            self.notes.append("ERR " + msg)
            return True
        self.fetches += 1
        self._record_edit(start_i, close_i, "(function() return true, %s end)()" % lua_string(resp["body"]))
        self.notes.append("%s %s -> %d (%d bytes)" % (method, url, resp["status"], len(resp["body"])))
        return True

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
        if not url:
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
        try:
            resp = http_fetch(url, method=method, headers=headers, body=body)
        except FetchError as ex:
            self.failed += 1
            msg = "%s(%s) failed: %s" % (call_name, url, ex)
            self.fetch_cache[key] = ("err", msg)
            self.errors.append(msg)
            self._record_edit(start_i, close_i, "__haumea_raise(%s)" % lua_quote(msg))
            self.notes.append("ERR " + msg)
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

    def _do_fetch(self, key, start_i, close_i, url, method, headers, body, raise_on_status):
        try:
            resp = http_fetch(url, method=method, headers=headers, body=body)
        except FetchError as ex:
            self.failed += 1
            msg = "%s(%s) failed: %s" % (method, url, ex)
            self.fetch_cache[key] = ("err", msg)
            self.errors.append(msg)
            self._record_edit(start_i, close_i, "__haumea_raise(%s)" % lua_quote(msg))
            self.notes.append("ERR " + msg)
            return None
        if raise_on_status and resp["status"] >= 400:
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
        code, _ = self.eval_expr(args[0][0], args[0][-1] + 1)
        if not isinstance(code, str):
            self.unresolved.add("loadstring")
            return
        code = code.lstrip("\ufeff")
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
        prefix = ";" if self._needs_semi(start_i) else ""
        # Lua loadstring chunks are vararg functions: `...` at chunk top level is legal.
        self._record_edit(start_i, close_i, prefix + "(function(...)\n" + code + "\nend)")

    # ---------- scanner ----------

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
            for nm in names:
                val = None
                nxt = j
                tok = s[j] if j < n else None
                tok2 = s[j + 1] if j + 1 < n else None
                if (tok is not None and tok.kind == "name" and self.env.get(tok.text) is GAME
                        and (tok2 is None or not (tok2.kind == "op" and tok2.text in (".", ":", "(", "[")))):
                    val, nxt = GAME, j + 1
                else:
                    val, nxt = self.eval_expr(j, n)
                if isinstance(val, str) or val is GAME:
                    self.env[nm] = val
                else:
                    self.env.pop(nm, None)
                if nxt <= j:
                    break
                j = nxt
                if j < n and s[j].text == ",":
                    j += 1
                    continue
                break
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
                self._track_local(i)
                i += 1
                continue

            prev = s[i - 1] if i > 0 else None
            nxt = s[i + 1] if i + 1 < n else None
            nxt2 = s[i + 2] if i + 2 < n else None
            prev_dot = prev is not None and prev.kind == "op" and prev.text in (".", ":")
            prev_fn = prev is not None and prev.kind == "name" and prev.text == "function"

            # plain assignment at statement level: env tracking / game alias
            if nxt is not None and nxt.kind == "op" and nxt.text == "=" and self._stmt_start(i):
                if i + 2 < n and s[i + 2].kind == "name" and self.env.get(s[i + 2].text) is GAME:
                    after = s[i + 3] if i + 3 < n else None
                    if after is None or not (after.kind == "op" and after.text in (".", ":", "(", "[")) or after.kind == "ws":
                        if after is None or self._newline_before(i + 3) or after.text == ";":
                            self.env[t.text] = GAME
                            i += 1
                            continue
                val, _ = self.eval_expr(i + 2, n)
                if isinstance(val, str) or val is GAME:
                    self.env[t.text] = val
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
                    and nxt.text == "(" and "pcall" not in self.user_defs):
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

            # global HttpGet / HttpGetAsync / HttpPost / request / http_request
            if (t.text in ("HttpGet", "HttpGetAsync", "HttpPost", "request", "http_request")
                    and not prev_dot and not prev_fn and nxt is not None and nxt.text == "("
                    and t.text not in self.user_defs):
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
    """Inline the runner of a LuaProtect loader stub so it runs without runtime HTTP."""
    if ("_LP_CONFIG" not in source or "_LP_RUNNER_CONFIG" not in source
            or "loadstring(_s)" not in source or "game.HttpGet, game," not in source):
        return None
    hm = re.search(r'local\s+_h\s*,\s*_n\s*=\s*"([0-9a-fA-F]+)"\s*,\s*(\d+)', source)
    hm2 = re.search(r'local\s+_H\s*=\s*"([0-9a-fA-F]{64})"', source)
    if not hm or not hm2:
        return None
    cfg = _lp_config_literal(source)
    if not cfg:
        return None
    hostm = re.search(r'HOST_URL\s*=\s*"([^"]+)"', source)
    host = (hostm.group(1) if hostm else "https://cdn.luaprotect.dev").rstrip("/")
    h = hm.group(1)
    expected_len = int(hm.group(2))
    expected_hash = hm2.group(1).lower()
    url = host + "/api/runner-body/" + h
    try:
        resp = http_fetch(url, method="GET")
        if resp["status"] != 200:
            raise FetchError("HTTP %d" % resp["status"])
        body = resp["body"]
        raw = body.encode("utf-8", "replace")
        if expected_len > 0 and len(raw) != expected_len:
            raise FetchError("runner size %d != %d" % (len(raw), expected_len))
        if hashlib.sha256(raw).hexdigest() != expected_hash:
            raise FetchError("runner hash mismatch")
    except FetchError as ex:
        msg = "GET(%s) failed: %s" % (url, ex)
        out = "__haumea_raise(%s)\n" % lua_quote(msg)
        return out, {
            "fetches": 1, "failed": 1, "errors": [msg], "unresolved": [],
            "needs_game_proxy": False, "notes": ["ERR " + msg],
        }
    preamble = (
        "do\n"
        "  local _LP_CONFIG = " + cfg + "\n"
        "  _LP_RUNNER_CONFIG = _LP_CONFIG\n"
        "  if typeof(getgenv) == \"function\" then pcall(function() getgenv()._LP_RUNNER_CONFIG = _LP_CONFIG end) end\n"
        "  if typeof(shared) == \"table\" then pcall(function() shared._LP_RUNNER_CONFIG = _LP_CONFIG end) end\n"
        "  if typeof(_G) == \"table\" then pcall(function() _G._LP_RUNNER_CONFIG = _LP_CONFIG end) end\n"
        "  if typeof(getrenv) == \"function\" then pcall(function() getrenv()._LP_RUNNER_CONFIG = _LP_CONFIG end) end\n"
        "end\n"
    )
    out = preamble + body + "\n"
    return out, {
        "fetches": 2, "failed": 0, "errors": [], "unresolved": [],
        "needs_game_proxy": False,
        "notes": ["luaprotect runner inlined (%d bytes)" % len(raw)],
    }


def preprocess(source, depth=0):
    lp = _luaprotect_preprocess(source)
    if lp is not None:
        return lp
    return Rewriter(source, depth=depth).run()

