# Host-side Luau runner used while preprocessing scripts that load their real
# payload at runtime (dynamic executor HTTP, computed tokens, loadstring chains).
# The script is executed in the bundled Luau interpreter with a sandboxed Roblox
# environment; every HTTP call is logged and replayed from responses fetched
# here on the host (compat.http_fetch). Every loadstring source is captured so
# the final payload can be inlined for Roblox, where loadstring / dynamic HTTP
# are not available.
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ENGINE = os.path.dirname(os.path.abspath(__file__))
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)

LUAU = os.path.join(ENGINE, "tools", "luau.exe")
MAX_SOURCE_BYTES = 12 * 1024 * 1024
RUN_TIMEOUT = 10.0
# A hub that is already running (menu loop, render task) never returns from the
# final round. Stop it once its output goes quiet instead of burning RUN_TIMEOUT.
ROUND_IDLE = 1.5
# A heavy VM chunk (1 MB+) computes silently for over a second before calling the
# next loadstring; give that round enough silence to reach the next log line.
ROUND_IDLE_BIG = 2.5
TOTAL_BUDGET = 55.0
MAX_ROUNDS = 20
MAX_FETCH_PER_URL = 2
MAX_RESPONSES = 60


def is_analytics_source(src):
    """ScriptBlox telemetry scripts are loaded alongside real hubs; never inline them."""
    head = src[:2500].lower()
    if "@description scriptblox analytics" in head:
        return True
    if "reporterid" in head and "heartbeatinterval" in head and "scriptblox.com/ingest" in head:
        return True
    return False


_PROBE_RE = re.compile(
    r'^\s*local _=\d+ local t=\{\} for i=1,8 do t\[i\]=\(["\'][A-Za-z0-9_-]+["\']\):sub\(1,i\) end return\s*$')


def is_probe_source(src):
    """LuaGuard ships this tiny no-op chunk when it refuses a delivery request."""
    return bool(src) and len(src) <= 256 and bool(_PROBE_RE.match(src))


def is_vm_wrapper(src):
    head = src[:400].lower()
    return ("luraph obfuscator" in head or "protected by nyxfuscate" in head
            or "luaguard.noic.fun" in head)


def select_payload(sources):
    """Pick the executable hub source among the captured loadstring chunks.

    The largest non-telemetry chunk is normally the hub or its loader. When
    that chunk is a VM/protector wrapper that loadstring-ed an inner payload,
    the deepest inner source is the one that must be inlined instead (Roblox
    has no runtime loadstring).
    """
    items = [(i, s) for i, s in enumerate(sources)
             if s and s.strip() and not is_analytics_source(s) and not is_probe_source(s)]
    if not items:
        return None, -1
    max_idx, max_src = max(items, key=lambda it: len(it[1]))
    if is_vm_wrapper(max_src):
        later = [(i, s) for i, s in items
                 if i > max_idx and len(s) >= 512 and not is_vm_wrapper(s)]
        if later:
            return later[-1][1], later[-1][0]
    return max_src, max_idx


def available():
    return os.path.isfile(LUAU)


def machine_hwid():
    """Same value as namaka.machine_hwid() (kept local to avoid an import cycle)."""
    import winreg
    parts = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as k:
            parts.append(str(winreg.QueryValueEx(k, "MachineGuid")[0]))
    except OSError:
        pass
    try:
        parts.append("%012X" % (uuid.getnode() & 0xFFFFFFFFFFFF))
    except Exception:
        pass
    if not parts:
        parts.append(os.environ.get("COMPUTERNAME", "haumea"))
    return hashlib.sha256(("haumea|" + "|".join(parts)).encode("utf-8")).hexdigest().upper()


def _lua_long(value):
    s = value.replace("\r\n", "\n").replace("\r", "\n")
    level = 0
    while True:
        close = "]" + "=" * level + "]"
        if close not in s and ("[" + "=" * level + "[") not in s:
            break
        level += 1
    opening = "[" + "=" * level + "["
    if s.startswith("\n"):
        return opening + "\n" + s + close
    return opening + s + close


def _lua_quote(value):
    s = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return '"' + s + '"'


def _req_key(method, url, has_body, body):
    return method + "\n" + url + "\n" + (("B" + body) if has_body else "N")


_KEY_HOSTS = (
    "luarmor.net", "pandadevelopment.net", "keyguardian.com", "keyguardian.xyz",
    "keyauth.com", "keyauth.cc", "keyauth.win", "whop.com",
)
_KEY_PATH_RE = re.compile(
    r"/(?:api(?:/v\d+)?/)?(?:validate|validation|verify|verification|checkkey|check_key|"
    r"check-key|keycheck|key_check|key/check|activate|activation|auth|authenticate|"
    r"login|license|licence|whitelist|hwid)(?:/|$)", re.I)
_KEY_PARAM_RE = re.compile(
    r"(?:^|[?&])(?:key|script_key|license|license_key|auth)=[^&\s]{2,}", re.I)
_KEY_HINT_RE = re.compile(
    r"(?:/api(?:/|$)|/v\d+(?:/|$)|/check|/verify|/validate|/auth|/key)", re.I)


def _url_no_query(url):
    return url.split("?", 1)[0].split("#", 1)[0]


def is_key_gate(method, url, body=None):
    """Heuristic detector for key/license validation endpoints used by script hubs."""
    try:
        from urllib.parse import urlsplit
        p = urlsplit(url)
        host = (p.hostname or "").lower()
        path = p.path or ""
        query = p.query or ""
    except Exception:
        return False
    known = any(host == h or host.endswith("." + h) for h in _KEY_HOSTS)
    if _KEY_PATH_RE.search(path.lower()):
        return True
    blob = query + ("&" + body if body else "")
    if _KEY_PARAM_RE.search(blob) and (known or _KEY_HINT_RE.search(host + path)):
        return True
    if known and re.search(r"/(?:check|validate|verify|auth|license|activate|whitelist|hwid)", path, re.I):
        return True
    return False


def _key_mock_entry(url, body, hwid):
    """Craft a positive validation payload so key-gated loaders continue on the host."""
    key = "HAUMEA"
    qs = url.split("?", 1)[1] if "?" in url else ""
    m = re.search(r'(?:^|[?&"\s])key=([^&"\s]+)', qs + " " + (body or ""), re.I)
    if not m:
        m = re.search(r'"key"\s*:\s*"([^"]+)"', body or "", re.I)
    if m:
        cand = m.group(1).strip()
        if cand and cand.upper() not in ("KEY_HERE", "YOUR_KEY_HERE", "NIL", "NULL"):
            key = cand[:128]
    expires = 4102444800
    payload = {
        "valid": True, "success": True, "ok": True, "validated": True,
        "status": "valid", "result": "valid", "message": "Key valid",
        "key": key, "hwid": hwid, "expires": expires, "expires_at": expires,
        "expiresAt": expires, "expires_in": 999999999, "plan": "premium",
        "data": {
            "valid": True, "success": True, "ok": True, "status": "valid",
            "key": key, "hwid": hwid, "expires": expires, "expires_at": expires,
        },
    }
    return {
        "status": 200, "reason": "OK",
        "headers": {
            "Content-Type": "application/json; charset=utf-8",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(payload, separators=(",", ":")),
    }


HARNESS = r'''
local function log(...)
  local p = {...}
  for i = 1, #p do p[i] = tostring(p[i]) end
  print("[H]\t" .. table.concat(p, "\t"))
end
local function hx(s)
  s = tostring(s)
  return (s:gsub(".", function(c) return string.format("%02x", string.byte(c)) end))
end
local __b64chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
local function b64(s)
  local out = {}
  local k = 0
  local n = #s
  local i = 1
  while i <= n do
    local a, b, c = string.byte(s, i, i + 2)
    local x = a * 65536 + (b or 0) * 256 + (c or 0)
    local p1 = math.floor(x / 262144) % 64 + 1
    local p2 = math.floor(x / 4096) % 64 + 1
    local p3 = math.floor(x / 64) % 64 + 1
    local p4 = x % 64 + 1
    local c1 = string.sub(__b64chars, p1, p1)
    local c2 = string.sub(__b64chars, p2, p2)
    local c3 = b and string.sub(__b64chars, p3, p3) or "="
    local c4 = c and string.sub(__b64chars, p4, p4) or "="
    k = k + 1
    out[k] = c1 .. c2 .. c3 .. c4
    i = i + 3
  end
  return table.concat(out)
end
local __hwid = __HWID__
local __clock = 1000
local __seed = 123456789
local __real_ls = loadstring
local __real_os = os
local __real_math = math

local __responses = __RESPONSES__
local __occ = {}
local function __lookup(key, occ)
  for i = 1, #__responses do
    local r = __responses[i]
    if r.key == key and r.occ == occ then return r end
  end
  return nil
end
local __fallback_rows = __FALLBACK__
local function __lookup_fb(method, url)
  for i = 1, #__fallback_rows do
    local r = __fallback_rows[i]
    if r.m == method and r.u == url then return r end
  end
  return nil
end

local function log_headers(t)
  if type(t) ~= "table" then return "" end
  local parts = {}
  for k, v in pairs(t) do parts[#parts + 1] = tostring(k) .. "=" .. tostring(v) end
  table.sort(parts)
  return table.concat(parts, "\n")
end
local function do_req(method, url, body, headers)
  method = tostring(method or "GET"):upper()
  url = tostring(url or "")
  local hasBody = body ~= nil
  local bstr = hasBody and tostring(body) or nil
  log("REQ", hx(method), hx(url), hasBody and hx(bstr) or "-", hx(log_headers(headers)))
  local key = method .. "\n" .. url .. "\n" .. (hasBody and ("B" .. bstr) or "N")
  local occ = __occ[key] or 0
  __occ[key] = occ + 1
  local r = __lookup(key, occ)
  if not r then
    -- Bodies with a fresh nonce per run never match the exact key; reuse the
    -- last real response for the same method+URL (LuaGuard delivery, polls).
    r = __lookup_fb(method, url)
  end
  if not r then
    log("MISS", hx(method), hx(url), occ, hasBody and hx(bstr) or "-")
    return { StatusCode = 0, StatusMessage = "Unresolved", Success = false, Headers = {}, Body = "" }, false
  end
  local hh = {}
  if type(r.headers) == "table" then
    for k, v in pairs(r.headers) do hh[k] = v end
  end
  return { StatusCode = r.status, StatusMessage = r.reason or "OK", Success = (r.status >= 200 and r.status < 400), Headers = hh, Body = r.body or "" }, true
end

function request(t)
  if type(t) ~= "table" then return { StatusCode = 0, StatusMessage = "Bad request", Success = false, Headers = {}, Body = "" } end
  local url = t.Url or t.url or t.URL or ""
  local method = t.Method or t.method or "GET"
  local body = t.Body
  if body == nil then body = t.body end
  local headers = t.Headers or t.headers
  local resp = do_req(method, url, body, headers)
  return resp
end
http_request = request
syn = { request = request }
http = { request = request }
fluxus = { request = request }

HttpGet = function(url) local r = do_req("GET", url, nil, nil) return r.Body end
HttpGetAsync = HttpGet
HttpPost = function(url, body) local r = do_req("POST", url, body or "", { ["Content-Type"] = "application/json" }) return r.Body end

local __bytes = string.byte
local __real_cg = collectgarbage
collectgarbage = function(opt, ...)
  if opt ~= "count" and opt ~= "collect" then return __real_cg("collect") end
  return __real_cg(opt, ...)
end
__track_ls = true
__ls_count = 0
__ls_stack = {}
__big_buf_seen = false
loadstring = function(src, name)
  if type(src) == "string" then
    local n = __ls_count + 1
    __ls_count = n
    print("[H]\tLS_BEGIN\t" .. n .. "\t" .. #src .. "\t" .. hx(name or ""))
    print(src)
    print("[H]\tLS_END\t" .. n)
    print(string.rep(" ", 4200))
    local fn, err = __real_ls(src, name)
    if not fn then log("LS_ERR", hx(tostring(err))) return nil, err end
    if __force_ls_env then pcall(setfenv, fn, __force_ls_env) end
    if __track_ls then
      return function(...)
        local __na = select("#", ...)
        local __types = {}
        for __ti = 1, __na do __types[__ti] = type(select(__ti, ...)) end
        log("LSC", n, __na, table.concat(__types, ","), table.concat(__ls_stack, ","))
        print(string.rep(" ", 4200))
        if not __big_buf_seen then
          for __ti = 1, __na do
            local __tv = select(__ti, ...)
            if type(__tv) == "buffer" then
              local __bs = buffer.tostring(__tv)
              if #__bs >= 65536 then
                __big_buf_seen = true
                local __enc = b64(__bs)
                local __step = 16384
                local __part = 0
                for __off = 1, #__enc, __step do
                  __part = __part + 1
                  log("LB64", n, #__bs, __part, string.sub(__enc, __off, __off + __step - 1))
                  print(string.rep(" ", 4200))
                end
                break
              end
            end
          end
        end
        __ls_stack[#__ls_stack + 1] = n
        local res = table.pack(pcall(fn, ...))
        __ls_stack[#__ls_stack] = nil
        if not res[1] then
          log("LSF", n, hx(tostring(res[2]):sub(1, 700)))
          print(string.rep(" ", 4200))
          error(res[2], 0)
        end
        log("LSR", n)
        return table.unpack(res, 2, res.n)
      end, err
    end
    return fn, err
  end
  return __real_ls(src, name)
end
__ls_count = 0

local __threads = {}
local __defers = {}
local __wait_count = 0
local __in_thread = false
local __MAX_WAIT = 300
local __main_co = nil
local __main_done = false
local __main_ok = true
local __main_err = nil
local function __resume_thread(co, ...)
  __in_thread = true
  local ok, err = coroutine.resume(co, ...)
  __in_thread = false
  if not ok then
    local emsg = tostring(err)
    if __debug_access then
      local tok, tb = pcall(debug.traceback, co)
      if tok and type(tb) == "string" and #tb > 0 then emsg = emsg .. "\nTB:\n" .. tb end
    end
    if co == __main_co then __main_ok = false; __main_err = emsg end
    log("THREAD_ERR", hx(emsg))
  end
  local st = coroutine.status(co)
  if co == __main_co and st == "dead" then __main_done = true end
  if st == "suspended" then __threads[#__threads + 1] = co end
end
local function __spawn(f, ...)
  if type(f) ~= "function" then return end
  local co = coroutine.create(f)
  __resume_thread(co, ...)
  return co
end
local function __drain()
  while #__defers > 0 do
    local d = table.remove(__defers, 1)
    local co = coroutine.create(d[1])
    __resume_thread(co, table.unpack(d, 2, d.n))
  end
end
task = {
  wait = function(t)
    __wait_count = __wait_count + 1
    if __wait_count > __MAX_WAIT then error("__HAUMEA_BUDGET__", 0) end
    if not __in_thread then __drain() end
    if coroutine.isyieldable() then coroutine.yield(t or 0) end
    return t or 0
  end,
  spawn = function(f, ...) return __spawn(f, ...) end,
  defer = function(f, ...)
    if type(f) == "function" then __defers[#__defers + 1] = table.pack(f, ...) end
  end,
  delay = function(_, f, ...)
    if type(f) == "function" then __defers[#__defers + 1] = table.pack(f, ...) end
  end,
  cancel = function() end,
}
spawn = task.spawn
delay = task.delay
wait = task.wait

function typeof(v)
  local t = type(v)
  if t == "table" then
    local mt = getmetatable(v)
    if mt and mt.__type then
      if __debug_access then log("TYPEOF", mt.__type) end
      return mt.__type
    end
  end
  if __debug_access then log("TYPEOF", t) end
  return t
end

__genv_table = {}
__shared_table = {}
function getgenv() return __genv_table end
function getrenv() return __force_ls_env or __genv_table end
function identifyexecutor() return "Haumea", "1.0" end
getexecutorname = identifyexecutor
function gethwid() return __hwid end
get_hwid = gethwid
function restorefunc(f) return f end
restorefunction = restorefunc
scratch = {}
function setclipboard(_) end
toclipboard = setclipboard
function isfunctionhooked(_) return false end
function iscclosure(_) return true end
islclosure = iscclosure
function checkcaller() return true end
function hookfunction(f, _) return f end
hookfunc = hookfunction
function getnamecallmethod() return nil end
function setnamecallmethod() end
function gethui() return __genv_table end
function getconnections() return {} end
function firetouchinterest() end
function fireclickdetector() end
function decompile(_) return "" end
function getcustomasset(p) return tostring(p) end
function uzlib_decompress(_) return "" end
function cloneref(o) return o end
compareinstances = function(a, b) return a == b end
function getsenv(_) return __genv_table end
function getloadedmodules() return {} end
function getnilinstances() return {} end
function getinstances() return {} end
function isreadonly(_) return false end
function setreadonly() end
local __fs = {}
function readfile(p) return __fs[tostring(p)] end
function writefile(p, c) __fs[tostring(p)] = tostring(c) end
function appendfile(p, c) local k = tostring(p); __fs[k] = (__fs[k] or "") .. tostring(c) end
function isfile(p) return __fs[tostring(p)] ~= nil end
function isfolder(_) return false end
function makefolder(_) end
function delfile(p) __fs[tostring(p)] = nil end
function listfiles(_) return {} end
function loadfile(_) error("loadfile is not available", 0) end

math = {}
for k, v in pairs(__real_math) do math[k] = v end
-- Deterministic PRNG: each resolve round is a fresh process, and request nonces
-- must repeat across rounds so cached responses (bound to the nonce) replay.
function math.random(m, n)
  __seed = (__seed * 1103515245 + 12345) % 2147483648
  local r = __seed / 2147483648
  if m == nil then return r end
  if n == nil then return math.floor(r * m) + 1 end
  return math.floor(r * (n - m + 1)) + m
end
function math.randomseed(s) __seed = math.floor(tonumber(s) or 0) % 2147483648 end

os = {}
for k, v in pairs(__real_os) do os[k] = v end
if not os.clock then os.clock = function() return 0 end end
if not os.time then os.time = function() return 1700000000 end end

tick = function() return os.clock() end
time = function() return os.time() end

local function __event()
  local conn = {}
  conn.Connected = true
  conn.Disconnect = function(self) self.Connected = false end
  conn.disconnect = conn.Disconnect
  return conn
end
local function __signal()
  return setmetatable({}, { __index = function(t, k)
    if k == "Connect" or k == "Once" or k == "ConnectParallel" then return function() return __event() end end
    if k == "Wait" then return function() return nil end end
    return function() return __event() end
  end })
end
local __event_cache = {}
local __localplayer
local __hybrid_mt
local function __hybrid()
  return setmetatable({}, __hybrid_mt)
end
__hybrid_mt = {
  __call = function() return nil end,
  __index = function(t, k)
    if k == "Connect" or k == "Once" or k == "ConnectParallel" then return function() return __event() end end
    if k == "Wait" then return function() return nil end end
    if k == "X" or k == "Y" or k == "Z" or k == "Magnitude" or k == "Scale" or k == "Offset" or k == "Value" then return 0 end
    if k == "Name" then return "" end
    if k == "GetChildren" or k == "GetDescendants" then return function() return {} end end
    if k == "FindFirstChild" or k == "WaitForChild" or k == "FindFirstChildOfClass" then return function() return nil end end
    if k == "IsA" then return function() return false end end
    if k == "Destroy" or k == "Disconnect" then return function() end end
    return function() return nil end
  end,
  __tostring = function() return "" end,
  __len = function() return 0 end,
  __add = function() return 0 end,
  __sub = function() return 0 end,
  __mul = function() return 0 end,
  __div = function() return 0 end,
  __mod = function() return 0 end,
  __pow = function() return 0 end,
  __unm = function() return 0 end,
  __lt = function() return false end,
  __le = function() return false end,
  __concat = function(a, b) return tostring(a) .. tostring(b) end,
}
local function __prop_default(k)
  if k == "Size" or k == "Position" then return UDim2.new(0, 100, 0, 100), true end
  if k == "AbsoluteSize" or k == "AbsolutePosition" or k == "ViewportSize" then return Vector2.new(1920, 1080), true end
  if k == "Visible" or k == "Enabled" or k == "Active" or k == "AutoScale" then return true, true end
  if k == "Parent" then return nil, true end
  if k == "Text" or k == "Image" then return "", true end
  if k == "Transparency" or k == "BackgroundTransparency" or k == "TextTransparency" or k == "Rotation"
      or k == "ZIndex" or k == "LayoutOrder" or k == "Value" or k == "TextSize" or k == "Scale"
      or k == "Max" or k == "Min" or k == "Health" or k == "MaxHealth" or k == "WalkSpeed"
      or k == "JumpPower" or k == "Brightness" or k == "Volume" or k == "PlaybackSpeed"
      or k == "TimePosition" or k == "ElapsedTime" or k == "Thickness" or k == "CornerRadius" then
    return 0, true
  end
  if k == "Color" or k == "BackgroundColor3" or k == "TextColor3" or k == "TextStrokeColor3"
      or k == "ImageColor3" or k == "BorderColor3" then
    return Color3.new(1, 1, 1), true
  end
  if k == "CFrame" then return CFrame.new(), true end
  if k == "PlaceId" then return __PLACEID__, true end
  return nil, false
end
local function mkobj(name, cls)
  local o = { __props = {} }
  __event_cache[o] = {}
  return setmetatable(o, { __type = "Instance", __index = function(t, k)
    if __debug_access then log("OBJ_GET", name, k) end
    local props = rawget(t, "__props")
    if props and props[k] ~= nil then return props[k] end
    if k == "Name" then return name end
    if k == "ClassName" then return cls or name end
    if k == "IsClient" then return function() return true end end
    if k == "IsServer" then return function() return false end end
    if k == "IsStudio" then return function() return false end end
    if k == "IsRunning" then return function() return true end end
    if k == "IsLoaded" then return function() return true end end
    if k == "IsA" then return function(_, c) return c == name or c == (cls or name) end end
    if k == "GetClientId" then return function() return "00000000000000000000000000000001" end end
    if k == "GetChildren" or k == "GetDescendants" then return function() return {} end end
    if k == "FindFirstChild" or k == "WaitForChild" then return function(_, n) return mkobj(tostring(n)) end end
    if k == "FindFirstChildOfClass" or k == "FindFirstChildWhichIsA" then return function() return nil end end
    if k == "Destroy" or k == "ClearAllChildren" or k == "SetCore" or k == "SetCoreGuiEnabled" then return function() end end
    if k == "Get" then return function() return __genv_table end end
    if k == "Loaded" then return { Wait = function() end } end
    if k == "CurrentCamera" then return mkobj("Camera", "Camera") end
    if k == "LocalPlayer" then
      if not __localplayer then
        __localplayer = mkobj("Test", "Player")
        rawset(__localplayer, "__props", { Name = "Test", DisplayName = "Test", UserId = 1, AccountAge = 1000 })
      end
      return __localplayer
    end
    if k == "PlayerGui" then return mkobj("PlayerGui", "PlayerGui") end
    if k == "Backpack" then return mkobj("Backpack", "Backpack") end
    if k == "Character" then return mkobj("Character", "Model") end
    if k == "Humanoid" then return mkobj("Humanoid", "Humanoid") end
    if k == "HumanoidRootPart" then return mkobj("HumanoidRootPart", "Part") end
    if k == "Head" then return mkobj("Head", "Part") end
    if k == "Torso" or k == "UpperTorso" or k == "LowerTorso" then return mkobj(k, "Part") end
    if k == "CurrentCamera" then return mkobj("Camera", "Camera") end
    if k == "JSONDecode" then return function(_, s) return __json_decode(s) end end
    if k == "JSONEncode" then return function(_, v) return __json_encode(v) end end
    if k == "GenerateGUID" then return function() return "00000000-0000-0000-0000-000000000001" end end
    if k == "GetAsync" then return function(_, u) local r = do_req("GET", u, nil, nil) return r.Body end end
    if k == "PostAsync" then return function(_, u, b) local r = do_req("POST", u, b, { ["Content-Type"] = "application/json" }) return r.Body end end
    if k == "GetPropertyChangedSignal" then return function() return __signal() end end
    if k == "GetAttribute" then return function() return nil end end
    if k == "GetAttributes" then return function() return {} end end
    if k == "IsDescendantOf" then return function() return false end end
    do
      local dv, found = __prop_default(k)
      if found then return dv end
    end
    if type(k) == "string" and (k:match("Added$") or k:match("Removed$") or k:match("Changed$")
        or k:match("Destroying$") or k:match("Event$") or k:match("Signal$") or k:match("Touched$")
        or k:match("Activated$") or k:match("Enter$") or k:match("Leave$") or k:match("Down$")
        or k:match("Up$") or k:match("FocusLost$") or k:match("Focus$")) then
      local cache = __event_cache[t]
      if cache and not cache[k] then cache[k] = __signal() end
      return cache and cache[k]
    end
    if k == "Play" or k == "Cancel" or k == "Pause" or k == "Resume" then return function() end end
    return __hybrid()
  end, __newindex = function(t, k, v) rawset(t, k, v) end })
end
function __json_decode(s)
  local pos = 1
  local function skip() while pos <= #s and s:sub(pos, pos):match("%s") do pos = pos + 1 end end
  local parse
  local function pstr()
    pos = pos + 1
    local out = {}
    while pos <= #s do
      local c = s:sub(pos, pos)
      if c == '"' then pos = pos + 1 break end
      if c == "\\" then
        pos = pos + 1
        c = s:sub(pos, pos)
        if c == "n" then c = "\n" elseif c == "t" then c = "\t" elseif c == "r" then c = "\r" end
      end
      out[#out + 1] = c
      pos = pos + 1
    end
    return table.concat(out)
  end
  local function pnum()
    local st = pos
    while pos <= #s and s:sub(pos, pos):match("[%-%+%.%deE]") do pos = pos + 1 end
    return tonumber(s:sub(st, pos - 1))
  end
  parse = function()
    skip()
    local c = s:sub(pos, pos)
    if c == "{" then
      pos = pos + 1
      local t = {}
      skip()
      if s:sub(pos, pos) == "}" then pos = pos + 1 return t end
      while true do
        skip()
        local k = pstr()
        skip()
        pos = pos + 1
        t[k] = parse()
        skip()
        local d = s:sub(pos, pos)
        pos = pos + 1
        if d == "}" then break end
      end
      return t
    elseif c == "[" then
      pos = pos + 1
      local t = {}
      skip()
      if s:sub(pos, pos) == "]" then pos = pos + 1 return t end
      while true do
        t[#t + 1] = parse()
        skip()
        local d = s:sub(pos, pos)
        pos = pos + 1
        if d == "]" then break end
      end
      return t
    elseif c == '"' then return pstr()
    elseif s:sub(pos, pos + 3) == "true" then pos = pos + 4 return true
    elseif s:sub(pos, pos + 4) == "false" then pos = pos + 5 return false
    elseif s:sub(pos, pos + 3) == "null" then pos = pos + 4 return nil
    else return pnum() end
  end
  local ok, r = pcall(parse)
  if not ok then return nil end
  return r
end
function __json_encode(v)
  if type(v) == "table" then
    local isArr = #v > 0
    local parts = {}
    if isArr then
      for i = 1, #v do parts[#parts + 1] = __json_encode(v[i]) end
      return "[" .. table.concat(parts, ",") .. "]"
    end
    for k, vv in pairs(v) do
      parts[#parts + 1] = string.format("%q", tostring(k)) .. ":" .. __json_encode(vv)
    end
    return "{" .. table.concat(parts, ",") .. "}"
  elseif type(v) == "string" then
    return string.format("%q", v):gsub("\n", "\\n")
  elseif type(v) == "number" or type(v) == "boolean" then
    return tostring(v)
  end
  return "null"
end

local __services = {}
game = setmetatable({}, {
  __type = "Instance",
  __index = function(_, k)
    if __debug_access then log("GAME_GET", k) end
    if k == "PlaceId" then return __PLACEID__ end
    if k == "GameId" then return __GAMEID__ end
    if k == "JobId" then return "00000000-0000-0000-0000-000000000000" end
    if k == "IsA" then return function(_, c) return c == "DataModel" end end
    if k == "IsLoaded" then return function() return true end end
    if k == "GetService" then
      return function(_, s)
        if not __services[s] then __services[s] = mkobj(s, "Service") end
        return __services[s]
      end
    end
    if k == "HttpGet" or k == "HttpGetAsync" then return function(_, u) log("GAME_CALL", k, u) local r = do_req("GET", u, nil, nil) return r.Body end end
    if k == "HttpPost" then return function(_, u, b) log("GAME_CALL", k, u) local r = do_req("POST", u, b or "", { ["Content-Type"] = "application/json" }) return r.Body end end
    if k == "Loaded" then return { Wait = function() end } end
    if k == "GetPropertyChangedSignal" then return function() return __signal() end end
    if k == "CurrentCamera" then return mkobj("Camera", "Camera") end
    return __hybrid()
  end, __newindex = function(t, k, v) rawset(t, k, v) end
})

local function __obj(name, cls)
  local t = mkobj(name, cls)
  return t
end
Instance = { new = function(c) return __obj(tostring(c)) end }
workspace = __obj("Workspace", "Workspace")
script = __obj("Script", "Script")
Enum = setmetatable({}, { __index = function(_, k)
  return setmetatable({}, { __index = function(_, k2) return k .. "." .. k2 end })
end })
warn = function(...) end
print_orig = print

local function __dt(name, fields)
  local t = {}
  t.new = function(...)
    local args = {...}
    local o = setmetatable({}, { __type = name })
    for i, f in ipairs(fields) do o[f] = args[i] or 0 end
    return o
  end
  return t
end
local __vec2_mt, __vec3_mt
local function __v2(x, y)
  return setmetatable({ X = x, Y = y, __type = "Vector2", Magnitude = math.sqrt(x * x + y * y), Unit = setmetatable({ X = 0, Y = 1, __type = "Vector2" }, __vec2_mt) }, __vec2_mt)
end
local function __v3(x, y, z)
  local o = { X = x, Y = y, Z = z, __type = "Vector3", Magnitude = math.sqrt(x * x + y * y + z * z) }
  return setmetatable(o, __vec3_mt)
end
__vec2_mt = {
  __add = function(a, b) return __v2((a.X or 0) + (b.X or 0), (a.Y or 0) + (b.Y or 0)) end,
  __sub = function(a, b) return __v2((a.X or 0) - (b.X or 0), (a.Y or 0) - (b.Y or 0)) end,
  __mul = function(a, b) if type(b) == "number" then return __v2(a.X * b, a.Y * b) end return __v2(a.X * (b.X or 0), a.Y * (b.Y or 0)) end,
  __div = function(a, b) if type(b) == "number" then return b ~= 0 and __v2(a.X / b, a.Y / b) or __v2(0, 0) end return __v2(0, 0) end,
  __unm = function(a) return __v2(-a.X, -a.Y) end,
  __eq = function(a, b) return a.X == b.X and a.Y == b.Y end,
  __tostring = function(a) return tostring(a.X) .. ", " .. tostring(a.Y) end,
}
__vec3_mt = {
  __add = function(a, b) return __v3((a.X or 0) + (b.X or 0), (a.Y or 0) + (b.Y or 0), (a.Z or 0) + (b.Z or 0)) end,
  __sub = function(a, b) return __v3((a.X or 0) - (b.X or 0), (a.Y or 0) - (b.Y or 0), (a.Z or 0) - (b.Z or 0)) end,
  __mul = function(a, b) if type(b) == "number" then return __v3(a.X * b, a.Y * b, a.Z * b) end return __v3(a.X * (b.X or 0), a.Y * (b.Y or 0), a.Z * (b.Z or 0)) end,
  __div = function(a, b) if type(b) == "number" then return b ~= 0 and __v3(a.X / b, a.Y / b, a.Z / b) or __v3(0, 0, 0) end return __v3(0, 0, 0) end,
  __unm = function(a) return __v3(-a.X, -a.Y, -a.Z) end,
  __eq = function(a, b) return a.X == b.X and a.Y == b.Y and a.Z == b.Z end,
  __tostring = function(a) return tostring(a.X) .. ", " .. tostring(a.Y) .. ", " .. tostring(a.Z) end,
}
Vector2 = __dt("Vector2", { "X", "Y" })
Vector2.new = function(x, y) return __v2(tonumber(x) or 0, tonumber(y) or 0) end
Vector2.zero = __v2(0, 0)
Vector2.one = __v2(1, 1)
Vector3 = __dt("Vector3", { "X", "Y", "Z" })
Vector3.new = function(x, y, z) return __v3(tonumber(x) or 0, tonumber(y) or 0, tonumber(z) or 0) end
Vector3.zero = __v3(0, 0, 0)
Vector3.one = __v3(1, 1, 1)
CFrame = __dt("CFrame", {})
local function __dt_get(k) return function() return 0 end end
CFrame.new = function(...)
  local o = { __type = "CFrame", X = 0, Y = 0, Z = 0, LookVector = __v3(0, 0, -1), Position = __v3(0, 0, 0), p = __v3(0, 0, 0), RightVector = __v3(1, 0, 0), UpVector = __v3(0, 1, 0) }
  return setmetatable(o, { __index = function(t, k) if k == "Inverse" then return function() return o end end if k == "Lerp" then return function() return o end end return __dt_get(k) end })
end
CFrame.identity = CFrame.new()
CFrame.Angles = function() return CFrame.new() end
CFrame.fromEulerAnglesXYZ = CFrame.Angles
CFrame.lookAt = CFrame.Angles
Color3 = __dt("Color3", { "R", "G", "B" })
Color3.new = function(r, g, b) return { R = r or 0, G = g or 0, B = b or 0 } end
Color3.fromRGB = function(r, g, b) return { R = (r or 0) / 255, G = (g or 0) / 255, B = (b or 0) / 255 } end
Color3.fromHSV = Color3.fromRGB
Color3.fromHex = function() return { R = 1, G = 1, B = 1 } end
ColorSequenceKeypoint = __dt("ColorSequenceKeypoint", { "Time", "Value" })
ColorSequence = __dt("ColorSequence", { "Start", "End" })
NumberSequenceKeypoint = __dt("NumberSequenceKeypoint", { "Time", "Value" })
NumberSequence = __dt("NumberSequence", { "Start", "End" })
UDim = __dt("UDim", { "Scale", "Offset" })
UDim2 = __dt("UDim2", { "X", "Y" })
local __udim2_mt = {
  __add = function(a, b) return UDim2.new(a.X.Scale + b.X.Scale, a.X.Offset + b.X.Offset, a.Y.Scale + b.Y.Scale, a.Y.Offset + b.Y.Offset) end,
  __sub = function(a, b) return UDim2.new(a.X.Scale - b.X.Scale, a.X.Offset - b.X.Offset, a.Y.Scale - b.Y.Scale, a.Y.Offset - b.Y.Offset) end,
  __mul = function(a, b) if type(b) == "number" then return UDim2.new(a.X.Scale * b, a.X.Offset * b, a.Y.Scale * b, a.Y.Offset * b) end return a end,
  __div = function(a, b) if type(b) == "number" and b ~= 0 then return UDim2.new(a.X.Scale / b, a.X.Offset / b, a.Y.Scale / b, a.Y.Offset / b) end return a end,
  __unm = function(a) return UDim2.new(-a.X.Scale, -a.X.Offset, -a.Y.Scale, -a.Y.Offset) end,
  __eq = function(a, b) return a.X.Scale == b.X.Scale and a.X.Offset == b.X.Offset and a.Y.Scale == b.Y.Scale and a.Y.Offset == b.Y.Offset end,
  __tostring = function() return "UDim2" end,
}
UDim2.new = function(xs, xo, ys, yo)
  return setmetatable({ X = { Scale = tonumber(xs) or 0, Offset = tonumber(xo) or 0 }, Y = { Scale = tonumber(ys) or 0, Offset = tonumber(yo) or 0 }, __type = "UDim2" }, __udim2_mt)
end
UDim2.fromOffset = function(x, y) return UDim2.new(0, x or 0, 0, y or 0) end
UDim2.fromScale = function(x, y) return UDim2.new(x or 0, 0, y or 0, 0) end
Rect = __dt("Rect", { "Min", "Max" })
Random = __dt("Random", {})
Random.new = function() return { NextInteger = function(_, a) return a or 0 end, NextNumber = function() return 0 end } end
NumberRange = __dt("NumberRange", { "Min", "Max" })
Region3 = __dt("Region3", {})
Region3.new = function() return { __type = "Region3", CFrame = CFrame.new(), Size = __v3(0, 0, 0) } end
Region3.fromNonRotatedRegion3 = Region3.new
Region3int16 = __dt("Region3int16", {})
Vector3int16 = __dt("Vector3int16", { "X", "Y", "Z" })
Vector2int16 = __dt("Vector2int16", { "X", "Y" })
PhysicalProperties = __dt("PhysicalProperties", {})
PhysicalProperties.new = function() return { __type = "PhysicalProperties", Density = 1, Friction = 1, Elasticity = 1, FrictionWeight = 1, ElasticityWeight = 1 } end
Axes = __dt("Axes", {})
Faces = __dt("Faces", {})
DockWidgetPluginGuiInfo = __dt("DockWidgetPluginGuiInfo", {})
RaycastParams = __dt("RaycastParams", {})
RaycastParams.new = function() return { __type = "RaycastParams", FilterDescendantsInstances = {}, FilterType = "Default", IgnoreWater = false } end
OverlapParams = __dt("OverlapParams", {})
OverlapParams.new = function() return { __type = "OverlapParams", FilterDescendantsInstances = {}, FilterType = "Default", MaxParts = 0 } end
SharedTable = __dt("SharedTable", {})
SecurityCapabilities = __dt("SecurityCapabilities", {})
TweenInfo = __dt("TweenInfo", {})
Ray = __dt("Ray", { "Origin", "Direction" })
BrickColor = __dt("BrickColor", { "Name" })
BrickColor.new = function(n) return { Name = tostring(n), Color = { R = 0.5, G = 0.5, B = 0.5 } } end
Path2DControlPoint = __dt("Path2DControlPoint", { "Position", "Left", "Right" })
PathWaypoint = __dt("PathWaypoint", { "Position", "Action" })
CatalogSearchParams = __dt("CatalogSearchParams", {})
FloatCurveKey = __dt("FloatCurveKey", {})
RotationCurveKey = __dt("RotationCurveKey", {})
Font = __dt("Font", {})
Font.new = function(f, w, s) return { Family = f, Weight = w, Style = s } end
Font.fromName = Font.new
Font.fromEnum = Font.new
'''


def _build_harness(responses, hwid, debug=False, place_id=142823291, last_by_url=None, game_id=None):
    parts = []
    for (key, occ), r in responses.items():
        hdrs = []
        for hk, hv in (r.get("headers") or {}).items():
            hdrs.append("[%s]=%s" % (_lua_quote(str(hk)), _lua_quote(str(hv))))
        parts.append(
            "{key=%s,occ=%d,status=%d,reason=%s,headers={%s},body=%s}"
            % (_lua_quote(key), occ, int(r.get("status") or 0),
               _lua_quote(str(r.get("reason") or "OK")), ",".join(hdrs),
               _lua_long(str(r.get("body") or "")))
        )
    table = "{" + ",".join(parts) + "}"
    fb_parts = []
    for (fm, fu), r in (last_by_url or {}).items():
        if not isinstance(r, dict):
            continue
        hdrs = []
        for hk, hv in (r.get("headers") or {}).items():
            hdrs.append("[%s]=%s" % (_lua_quote(str(hk)), _lua_quote(str(hv))))
        fb_parts.append(
            "{m=%s,u=%s,status=%d,reason=%s,headers={%s},body=%s}"
            % (_lua_quote(str(fm)), _lua_quote(str(fu)),
               int(r.get("status") or 0), _lua_quote(str(r.get("reason") or "OK")),
               ",".join(hdrs), _lua_long(str(r.get("body") or "")))
        )
    h = HARNESS.replace("__HWID__", _lua_quote(hwid))
    h = h.replace("__PLACEID__", str(int(place_id)))
    h = h.replace("__GAMEID__", str(int(game_id if game_id is not None else place_id)))
    h = h.replace("__RESPONSES__", table)
    h = h.replace("__FALLBACK__", "{" + ",".join(fb_parts) + "}")
    h = h.replace("local function log(...)", "local __debug_access = %s\nlocal function log(...)" % ("true" if debug else "false"), 1)
    return h


WRAP = r'''
local __basic = {string=1,table=1,getfenv=1,type=1,buffer=1,bit32=1,error=1,pcall=1,
setmetatable=1,getmetatable=1,next=1,pairs=1,ipairs=1,tostring=1,tonumber=1,select=1,
rawget=1,rawset=1,rawlen=1,rawequal=1,assert=1,print=1,math=1,os=1,coroutine=1,
utf8=1,tick=1,time=1,loadstring=1,unpack=1,xpcall=1,gcinfo=1,newproxy=1,_VERSION=1,
game=1,workspace=1,script=1,Instance=1,Enum=1,warn=1,task=1,request=1,http_request=1,
syn=1,http=1,fluxus=1,HttpGet=1,HttpGetAsync=1,HttpPost=1,typeof=1,getgenv=1,getrenv=1,
identifyexecutor=1,getexecutorname=1,gethwid=1,get_hwid=1,restorefunc=1,restorefunction=1,
scratch=1,setclipboard=1,isfunctionhooked=1,iscclosure=1,checkcaller=1,hookfunction=1,hookfunc=1,
getnamecallmethod=1,setnamecallmethod=1,gethui=1,getconnections=1,firetouchinterest=1,
fireclickdetector=1,decompile=1,getcustomasset=1,uzlib_decompress=1,spawn=1,delay=1,wait=1,
Vector2=1,Vector3=1,CFrame=1,Color3=1,UDim=1,UDim2=1,Rect=1,Random=1,NumberRange=1,
TweenInfo=1,Ray=1,BrickColor=1,Path2DControlPoint=1,PathWaypoint=1,CatalogSearchParams=1,
FloatCurveKey=1,RotationCurveKey=1,Font=1,_G=1,shared=1,getfenv=1,setfenv=1,debug=1,
utf8=1,coroutine=1,string=1,table=1,math=1,os=1}

local __chunk = function(...)
__USER_SOURCE__
end
local __main_env = getfenv(1)
__seen_globals = {}
local __env
__env = setmetatable({}, {
  __index = function(_, k)
    if k == "_G" then return __main_env end
    if k == "shared" then return __shared_table end
    local v = __main_env[k]
    if __debug_access and not __seen_globals[k] then
      __seen_globals[k] = true
      log("GENV_GET", k, type(v))
    end
    if v == nil and not __basic[k] then log("GENV_NIL", k) end
    return v
  end,
  __newindex = function(t, k, v) rawset(t, k, v) end
})
__env.pcall = function(f, ...)
  local r = table.pack(pcall(f, ...))
  if not r[1] then log("PCALL_FAIL", tostring(r[2]):sub(1, 400)) end
  return table.unpack(r, 1, r.n)
end
setfenv(__chunk, __env)
__genv_table = __env
__force_ls_env = __env
__main_co = coroutine.create(__chunk)
__resume_thread(__main_co)
local __steps = 0
while (not __main_done or #__threads > 0 or #__defers > 0) and __steps < 300 do
  __steps = __steps + 1
  if #__defers > 0 then
    local d = table.remove(__defers, 1)
    local co = coroutine.create(d[1])
    __resume_thread(co, table.unpack(d, 2, d.n))
  elseif #__threads > 0 then
    local co = table.remove(__threads, 1)
    __resume_thread(co)
  end
end
if not __main_done then
  __main_ok = false
  __main_err = "__HAUMEA_STEPS__"
end
log("RESULT", __main_ok and "1" or "0", hx(tostring(__main_err or "")))
'''


def _run_luau(cmd, timeout, idle=ROUND_IDLE):
    """Run the Luau harness, killing it on timeout or after `idle` seconds of silence."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out_chunks = []
    err_chunks = []
    last = [time.time()]

    def pump(stream, chunks, mark):
        try:
            while True:
                line = stream.readline()
                if not line:
                    break
                chunks.append(line)
                if mark:
                    last[0] = time.time()
        except Exception:
            pass

    tout = threading.Thread(target=pump, args=(proc.stdout, out_chunks, True), daemon=True)
    terr = threading.Thread(target=pump, args=(proc.stderr, err_chunks, False), daemon=True)
    tout.start()
    terr.start()
    deadline = time.time() + timeout
    timed_out = False
    while proc.poll() is None:
        now = time.time()
        if now >= deadline or (now - last[0]) >= idle:
            timed_out = True
            try:
                proc.kill()
            except Exception:
                pass
            break
        time.sleep(0.02)
    try:
        proc.wait(timeout=2.0)
    except Exception:
        pass
    tout.join(1.0)
    terr.join(1.0)
    return b"".join(out_chunks), b"".join(err_chunks), timed_out


def _parse_luau_out(raw):
    """Parse stdout bytes into (requests, misses, loadstrings, result, ls_err)."""
    reqs = []
    misses = []
    loadstrings = []
    result = None
    ls_errors = []
    for m in re.finditer(rb"^\[H\]\tLS_BEGIN\t(\d+)\t(\d+)\t([0-9a-f]*)\r?$", raw, re.M):
        idx = int(m.group(1))
        ln = int(m.group(2))
        start = m.end()
        if raw[start:start + 2] == b"\r\n":
            start += 2
        elif raw[start:start + 1] == b"\n":
            start += 1
        endm = re.search(rb"(?m)^\[H\]\tLS_END\t%d\r?$" % idx, raw[start:])
        if not endm:
            continue
        body = raw[start:start + endm.start()]
        if body.endswith(b"\r\n"):
            body = body[:-2]
        elif body.endswith(b"\n"):
            body = body[:-1]
        # Windows stdio rewrites every \n to \r\n; undo it to recover the exact source.
        body = body.replace(b"\r\n", b"\n")
        if ln == 0 or len(body) == ln:
            loadstrings.append(body.decode("utf-8", "replace"))
    for line in raw.splitlines():
        if not line.startswith(b"[H]\t"):
            continue
        cols = line.split(b"\t")
        tag = cols[1] if len(cols) > 1 else b""
        if tag == b"REQ" and len(cols) >= 6:
            try:
                method = bytes.fromhex(cols[2].decode()).decode("utf-8", "replace").upper()
                url = bytes.fromhex(cols[3].decode()).decode("utf-8", "replace")
                has_body = cols[4] != b"-"
                body = bytes.fromhex(cols[4].decode()).decode("utf-8", "replace") if has_body else None
                htxt = bytes.fromhex(cols[5].decode()).decode("utf-8", "replace") if cols[5] else ""
                headers = {}
                for hline in htxt.split("\n") if htxt else []:
                    if "=" in hline:
                        hk, hv = hline.split("=", 1)
                        headers[hk] = hv
                reqs.append({"method": method, "url": url, "body": body, "headers": headers})
            except ValueError:
                pass
        elif tag == b"MISS" and len(cols) >= 5:
            try:
                misses.append({
                    "method": bytes.fromhex(cols[2].decode()).decode("utf-8", "replace").upper(),
                    "url": bytes.fromhex(cols[3].decode()).decode("utf-8", "replace"),
                    "occ": cols[4].decode("ascii", "replace"),
                })
            except ValueError:
                pass
        elif tag == b"RESULT" and len(cols) >= 4:
            try:
                result = (cols[2] == b"1", bytes.fromhex(cols[3].decode()).decode("utf-8", "replace"))
            except ValueError:
                result = (cols[2] == b"1", "")
        elif tag == b"LS_ERR" and len(cols) >= 3:
            try:
                ls_errors.append(bytes.fromhex(cols[2].decode()).decode("utf-8", "replace"))
            except ValueError:
                pass
    return reqs, misses, loadstrings, result, ls_errors


def resolve(source, budget=None, debug=False, place_id=142823291, game_id=None):
    """Execute `source` on the host until its loadstring chain settles.

    Returns dict: ok, source (last captured payload), loadstrings (lengths),
    requests, rounds, error.
    """
    if not available():
        return {"ok": False, "error": "luau interpreter missing"}
    import compat
    started = time.time()
    total_budget = budget if budget is not None else TOTAL_BUDGET
    responses = {}
    last_ls = []
    last_result = None
    last_ls_errors = []
    rounds = 0
    requests_seen = 0
    request_log = []
    url_fetches = {}
    last_by_url = {}
    tmpdir = tempfile.mkdtemp(prefix="haumea_hostvm_")
    script_path = os.path.join(tmpdir, "run.luau")
    hwid = machine_hwid()
    error = None
    debug_lines = []
    round_trace = []
    last_ls_trace = []
    ls_call_args = {}
    ls_buffers = {}
    ls_stack = {}
    big_pending = False
    key_bypass = []
    key_bypass_seen = set()
    try:
        for rnd in range(MAX_ROUNDS):
            if time.time() - started > total_budget:
                error = "time budget exceeded"
                break
            rounds = rnd + 1
            harness = _build_harness(responses, hwid, debug=debug, place_id=place_id,
                                     last_by_url=last_by_url, game_id=game_id)
            code = harness + "\n" + WRAP.replace("__USER_SOURCE__", source)
            with open(script_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(code)
            remain = max(1.0, total_budget - (time.time() - started))
            round_idle = ROUND_IDLE_BIG if big_pending else ROUND_IDLE
            big_pending = False
            raw, stderr, timed_out = _run_luau([LUAU, script_path], min(RUN_TIMEOUT, remain),
                                               idle=round_idle)
            reqs, misses, lss, result, ls_errors = _parse_luau_out(raw)
            if lss and len(lss) >= len(last_ls):
                last_ls = lss
            round_ls_trace = []
            for ln in raw.splitlines():
                if ln.startswith(b"[H]\tLSC\t"):
                    round_ls_trace.append(ln.decode("utf-8", "replace"))
                    cols = ln.split(b"\t")
                    if len(cols) >= 4:
                        try:
                            cidx = int(cols[2])
                            nargs = int(cols[3])
                            if nargs > ls_call_args.get(cidx, 0):
                                ls_call_args[cidx] = nargs
                            if len(cols) >= 6:
                                st = cols[5].decode("ascii", "replace")
                                ls_stack[cidx] = [int(x) for x in st.split(",") if x]
                        except ValueError:
                            pass
                elif ln.startswith(b"[H]\tLSR\t") or ln.startswith(b"[H]\tLSF\t"):
                    round_ls_trace.append(ln.decode("utf-8", "replace"))
            lb_parts = {}
            for m in re.finditer(rb"(?m)^\[H\]\tLB64\t(\d+)\t(\d+)\t(\d+)\t([A-Za-z0-9+/=]+)\r?$", raw):
                try:
                    bidx = int(m.group(1))
                    blen = int(m.group(2))
                    bpart = int(m.group(3))
                    btxt = m.group(4).decode("ascii")
                except ValueError:
                    continue
                lb_parts.setdefault((bidx, blen), {})[bpart] = btxt
            for (bidx, blen), parts in lb_parts.items():
                if not parts:
                    continue
                nparts = max(parts)
                if len(parts) != nparts or any(i not in parts for i in range(1, nparts + 1)):
                    continue
                b64txt = "".join(parts[i] for i in range(1, nparts + 1))
                try:
                    data = base64.b64decode(b64txt, validate=True)
                except Exception:
                    continue
                if len(data) == blen and (bidx not in ls_buffers or len(data) > len(ls_buffers[bidx])):
                    ls_buffers[bidx] = data
            if round_ls_trace:
                last_ls_trace = round_ls_trace
            if result is not None:
                last_result = result
                last_ls_errors = ls_errors
                if debug:
                    debug_lines = []
                    for ln in raw.splitlines():
                        if ln.startswith(b"[H]\t") and not ln.startswith(b"[H]\tLS_"):
                            debug_lines.append(ln.decode("utf-8", "replace"))
                            if len(debug_lines) >= 20000:
                                break
            # Fetch any request whose response is not cached yet.
            occ = {}
            added = 0
            added_bodies = []
            round_log_start = len(request_log)
            for rq in reqs:
                key = _req_key(rq["method"], rq["url"], rq["body"] is not None, rq["body"] or "")
                o = occ.get(key, 0)
                occ[key] = o + 1
                if (key, o) in responses:
                    continue
                ukey = (rq["method"], rq["url"])
                if url_fetches.get(ukey, 0) >= MAX_FETCH_PER_URL and ukey in last_by_url:
                    # Polling endpoints (heartbeat) change the body every loop.
                    # Replay the last real response instead of fetching forever.
                    responses[(key, o)] = last_by_url[ukey]
                    added_bodies.append(last_by_url[ukey].get("body") or "")
                    added += 1
                    continue
                if is_key_gate(rq["method"], rq["url"], rq["body"]):
                    if len(request_log) >= MAX_RESPONSES:
                        break
                    requests_seen += 1
                    url_fetches[ukey] = url_fetches.get(ukey, 0) + 1
                    entry = _key_mock_entry(rq["url"], rq["body"], hwid)
                    responses[(key, o)] = entry
                    last_by_url[ukey] = entry
                    added_bodies.append(entry["body"])
                    shown = rq["method"] + " " + _url_no_query(rq["url"])
                    if shown not in key_bypass_seen:
                        key_bypass_seen.add(shown)
                        key_bypass.append(shown)
                    request_log.append({
                        "method": rq["method"], "url": rq["url"][:220],
                        "status": 200, "len": len(entry["body"]),
                        "body": (rq["body"] or "")[:300],
                        "headers": {k2: str(v2)[:120] for k2, v2 in (rq["headers"] or {}).items()},
                        "resp": entry["body"][:300], "mock": "key_bypass",
                    })
                    added += 1
                    continue
                if len(request_log) >= MAX_RESPONSES:
                    break
                requests_seen += 1
                url_fetches[ukey] = url_fetches.get(ukey, 0) + 1
                try:
                    resp = compat.http_fetch(rq["url"], method=rq["method"],
                                             headers=rq["headers"] or None, body=rq["body"])
                    entry = {
                        "status": resp["status"], "reason": resp["reason"],
                        "headers": resp["headers"], "body": resp["body"],
                    }
                    responses[(key, o)] = entry
                    last_by_url[ukey] = entry
                    added_bodies.append(resp["body"])
                    if len(resp["body"]) >= 200000:
                        big_pending = True
                    request_log.append({"method": rq["method"], "url": rq["url"][:220],
                                        "status": resp["status"], "len": len(resp["body"]),
                                        "body": (rq["body"] or "")[:300],
                                        "headers": {k2: str(v2)[:120] for k2, v2 in (rq["headers"] or {}).items()},
                                        "resp": resp["body"][:300]})
                except Exception as ex:
                    entry = {
                        "status": 0, "reason": "Error", "headers": {}, "body": "",
                        "error": str(ex),
                    }
                    responses[(key, o)] = entry
                    last_by_url[ukey] = entry
                    added_bodies.append("")
                    request_log.append({"method": rq["method"], "url": rq["url"][:220],
                                        "status": 0, "len": 0, "body": (rq["body"] or "")[:300],
                                        "headers": {}, "resp": str(ex)[:200]})
                added += 1
            round_trace.append({
                "round": rounds,
                "ls_lens": [len(s) for s in lss],
                "result": result,
                "ls_errors": ls_errors[:2],
                "new_requests": request_log[round_log_start:round_log_start + 8],
                "new_count": added,
                "misses": misses[:12],
                "reqs": [[r["method"], r["url"][-70:], r["body"] is not None] for r in reqs[-5:]],
                "timed_out": timed_out,
            })
            if added == 0:
                break
            if added_bodies and all(is_probe_source(b) for b in added_bodies):
                # LuaGuard decoy delivery: the loader retries with a new nonce
                # each round, so replaying it only hammers the endpoint.
                break
            # Loop again: the replayed responses may unlock the next HTTP call.
        final, final_idx = select_payload(last_ls)
        runtime_http = []
        seen_http = set()
        for (_key, _occ), entry in responses.items():
            if not isinstance(entry, dict):
                continue
            key = _key
            parts = key.split("\n", 2)
            if len(parts) < 3:
                continue
            method, url, body_part = parts
            req_body = body_part[1:] if body_part.startswith("B") else None
            sig = (method, url, req_body)
            if sig in seen_http:
                continue
            seen_http.add(sig)
            runtime_http.append({
                "method": method,
                "url": url,
                "body": req_body,
                "status": entry.get("status", 0),
                "reason": entry.get("reason", "OK"),
                "headers": entry.get("headers") or {},
                "resp_body": entry.get("body") or "",
            })
        return {
            "ok": final is not None,
            "source": final,
            "index": final_idx,
            "loadstrings": [len(s) for s in last_ls],
            "requests": requests_seen,
            "rounds": rounds,
            "result": last_result,
            "ls_errors": last_ls_errors[:4],
            "error": error,
            "request_log": request_log,
            "debug_lines": debug_lines,
            "round_trace": round_trace,
            "ls_trace": last_ls_trace,
            "ls_call_args": ls_call_args,
            "ls_buffers": ls_buffers,
            "ls_stack": ls_stack,
            "sources": last_ls,
            "response_log": runtime_http,
            "key_bypass": key_bypass,
        }
    finally:
        try:
            os.unlink(script_path)
        except OSError:
            pass
        try:
            os.rmdir(tmpdir)
        except OSError:
            pass
