import ctypes, ctypes.wintypes as wt, os, random, struct, subprocess, sys, tempfile, time, uuid

ENGINE = os.path.dirname(os.path.abspath(__file__))
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
if os.path.join(ENGINE, "vendor") not in sys.path:
    sys.path.insert(0, os.path.join(ENGINE, "vendor"))

import kuiper as R
import luau_codec as B
import ringer as S
import compat as C
import blake3

MAGIC = bytes.fromhex("527a104a5b3209e0")
LUAU_COMPILE = os.path.join(ENGINE, "tools", "luau-compile.exe")
OPCODE_MULT = 227

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.VirtualAllocEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, wt.DWORD]
k32.VirtualAllocEx.restype = ctypes.c_void_p
k32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.WriteProcessMemory.restype = wt.BOOL
k32.VirtualProtectEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, ctypes.POINTER(wt.DWORD)]
k32.VirtualProtectEx.restype = wt.BOOL
k32.GetCurrentThreadId.restype = ctypes.c_uint

u32 = ctypes.WinDLL("user32", use_last_error=True)
u32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
u32.SetForegroundWindow.restype = wt.BOOL
u32.GetForegroundWindow.restype = ctypes.c_void_p
u32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
u32.ShowWindow.restype = wt.BOOL
u32.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
u32.MapVirtualKeyW.restype = ctypes.c_uint
u32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint, ctypes.c_size_t]
u32.AttachThreadInput.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_int]
u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
u32.GetWindowThreadProcessId.restype = ctypes.c_uint
u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
u32.IsWindowVisible.restype = wt.BOOL
u32.IsIconic.argtypes = [ctypes.c_void_p]
u32.IsIconic.restype = wt.BOOL
u32.IsZoomed.argtypes = [ctypes.c_void_p]
u32.IsZoomed.restype = wt.BOOL
u32.IsWindow.argtypes = [ctypes.c_void_p]
u32.IsWindow.restype = wt.BOOL
EnumProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
u32.EnumWindows.argtypes = [EnumProc, wt.LPARAM]
u32.GetWindowTextW.argtypes = [ctypes.c_void_p, wt.LPWSTR, ctypes.c_int]
u32.GetClassNameW.argtypes = [ctypes.c_void_p, wt.LPWSTR, ctypes.c_int]


def wmem(h, addr, data):
    buf = ctypes.create_string_buffer(data, len(data))
    wr = ctypes.c_size_t(0)
    ok = k32.WriteProcessMemory(h, ctypes.c_void_p(addr), buf, len(data), ctypes.byref(wr))
    if not ok or wr.value != len(data):
        raise OSError("WriteProcessMemory failed addr=0x%X err=%d" % (addr, ctypes.get_last_error()))
    return wr.value


def compile_luau(source):
    # -O0 avoids FASTCALL/GETIMPORT opcodes whose builtin/environment ids are
    # compiler-version specific and can crash a mismatched Roblox Luau build.
    fd, path = tempfile.mkstemp(prefix="wave_exec_", suffix=".luau")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(source)
        r = subprocess.run([LUAU_COMPILE, "--binary", "-g0", "-O0", path], capture_output=True, timeout=30)
        if r.returncode != 0 or not r.stdout:
            msg = r.stderr.decode("utf-8", "replace").strip().replace(path, "script")
            raise RuntimeError("luau compile failed: " + (msg or "unknown error")[:400])
        return r.stdout
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def encode_bc(plain):
    info = B.parse_module(plain, 0)
    out = bytearray(plain)
    for f in info["funcs"]:
        off = f["code_off"]
        n = f["sizecode"]
        w = list(struct.unpack_from("<%dI" % n, plain, off))
        pc = 0
        while pc < len(w):
            op = w[pc] & 0xFF
            w[pc] = (w[pc] & 0xFFFFFF00) | ((op * OPCODE_MULT) & 0xFF)
            pc += B.oplen(op)
        struct.pack_into("<%dI" % n, out, off, *w)
    return bytes(out)


def build_container(source):
    plain = compile_luau(source)
    info = B.parse_module(plain, 0)
    if info["version"] != 14 or info["typesver"] != 3:
        raise RuntimeError("unexpected bytecode version %s/%s" % (info["version"], info["typesver"]))
    enc = encode_bc(plain)
    for f in B.parse_module(enc, 0)["funcs"]:
        ok, msg, _ = B.decode_check(enc, f, OPCODE_MULT)
        if not ok:
            raise RuntimeError("decode check failed: " + msg)
    signed = S.sign_bc(enc)
    sig = signed[-24:-8]
    h = blake3.blake3(enc).digest()
    if S.evaluate_bytes(sig) != int.from_bytes(h[4:16], "little"):
        raise RuntimeError("local signature verify failed")
    return MAGIC + signed, enc


def preprocess_source(user_source):
    """Resolve executor-only calls (HttpGet / request / loadstring ...) on the host."""
    return C.preprocess(user_source)


def machine_hwid():
    """Stable, non-reversible hardware id handed to scripts that call gethwid()."""
    import hashlib, winreg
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


def _runtime_ls_prelude(sources):
    if not sources:
        return ""
    entries = []
    for s in sources:
        s_norm = s.replace("\r\n", "\n").replace("\r", "\n")
        raw = s_norm.encode("utf-8", "replace")
        probe = raw[:24].hex()
        entries.append(
            "  {n=%d, p=%s, f=function(...)\n%s\nend}"
            % (len(raw), C.lua_quote(probe), s_norm)
        )
    return (
        "local __haumea_ls_entries\n"
        "local function __haumea_ls_probe(s)\n"
        "  local lim = #s\n"
        "  if lim > 24 then lim = 24 end\n"
        "  local t = {}\n"
        "  for i = 1, lim do t[i] = string.format(\"%02x\", string.byte(s, i)) end\n"
        "  return table.concat(t)\n"
        "end\n"
        "local function loadstring(src, name)\n"
        "  if type(src) ~= \"string\" then return nil, \"loadstring: source must be a string\" end\n"
        "  local n = #src\n"
        "  local p = nil\n"
        "  for i = 1, #__haumea_ls_entries do\n"
        "    local e = __haumea_ls_entries[i]\n"
        "    if e.n == n then\n"
        "      if p == nil then p = __haumea_ls_probe(src) end\n"
        "      if e.p == p then return e.f, name end\n"
        "    end\n"
        "  end\n"
        "  return nil, \"Haumea: unresolved loadstring chunk (\" .. n .. \" bytes)\"\n"
        "end\n"
        "__haumea_ls_entries = {\n" + ",\n".join(entries) + "\n}\n"
        "__haumea_env.loadstring = loadstring\n"
        "__haumea_genv.loadstring = loadstring\n"
    )


def _runtime_http_prelude(entries):
    if not entries:
        return ""
    rows = []
    for e in entries:
        hdrs = []
        for hk, hv in (e.get("headers") or {}).items():
            hdrs.append("[%s]=%s" % (C.lua_quote(str(hk)), C.lua_quote(str(hv))))
        body = e.get("body")
        b_lit = "nil" if body is None else C.lua_string(str(body))
        rows.append(
            "  {m=%s, u=%s, b=%s, s=%d, r=%s, h={%s}, d=%s}"
            % (C.lua_quote(str(e.get("method") or "GET")),
               C.lua_quote(str(e.get("url") or "")), b_lit,
               int(e.get("status") or 0), C.lua_quote(str(e.get("reason") or "OK")),
               ",".join(hdrs), C.lua_string(str(e.get("resp_body") or "")))
        )
    return (
        "local __haumea_rt_http = {\n" + ",\n".join(rows) + "\n}\n"
        "local function __haumea_http_find(method, url, body)\n"
        "  method = tostring(method or \"GET\"):upper()\n"
        "  url = tostring(url or \"\")\n"
        "  for i = 1, #__haumea_rt_http do\n"
        "    local e = __haumea_rt_http[i]\n"
        "    if e.m == method and e.u == url then\n"
        "      if body == nil then\n"
        "        if e.b == nil then return e end\n"
        "      elseif e.b == nil or tostring(e.b) == tostring(body) then\n"
        "        return e\n"
        "      end\n"
        "    end\n"
        "  end\n"
        "  return nil\n"
        "end\n"
        "local function __haumea_key_gate(url)\n"
        "  local u = tostring(url or \"\"):lower()\n"
        "  local paths = { \"/validate\", \"/validation\", \"/verify\", \"/verification\", \"/checkkey\", \"/check_key\", \"/check-key\", \"/keycheck\", \"/key_check\", \"/key/check\", \"/activate\", \"/activation\", \"/authenticate\", \"/auth/\", \"/license\", \"/licence\", \"/whitelist\", \"/hwid\" }\n"
        "  for i = 1, #paths do\n"
        "    if string.find(u, paths[i], 1, true) then return true end\n"
        "  end\n"
        "  if string.find(u, \"?key=\", 1, true) or string.find(u, \"&key=\", 1, true) or string.find(u, \"?script_key=\", 1, true) or string.find(u, \"&script_key=\", 1, true) or string.find(u, \"?license=\", 1, true) or string.find(u, \"&license=\", 1, true) or string.find(u, \"?auth=\", 1, true) or string.find(u, \"&auth=\", 1, true) then\n"
        "    if string.find(u, \"/api\", 1, true) or string.find(u, \"/check\", 1, true) or string.find(u, \"/verify\", 1, true) or string.find(u, \"/validate\", 1, true) or string.find(u, \"/key\", 1, true) or string.find(u, \"/auth\", 1, true) then return true end\n"
        "  end\n"
        "  return false\n"
        "end\n"
        "local function __haumea_key_mock_body()\n"
        "  local hw = __haumea_hwid or \"\"\n"
        "  return \"{\\\"valid\\\":true,\\\"success\\\":true,\\\"ok\\\":true,\\\"validated\\\":true,\\\"status\\\":\\\"valid\\\",\\\"result\\\":\\\"valid\\\",\\\"message\\\":\\\"Key valid\\\",\\\"key\\\":\\\"HAUMEA\\\",\\\"hwid\\\":\\\"\" .. hw .. \"\\\",\\\"expires\\\":4102444800,\\\"expires_at\\\":4102444800,\\\"expiresAt\\\":4102444800,\\\"expires_in\\\":999999999,\\\"plan\\\":\\\"premium\\\",\\\"data\\\":{\\\"valid\\\":true,\\\"success\\\":true,\\\"ok\\\":true,\\\"status\\\":\\\"valid\\\",\\\"hwid\\\":\\\"\" .. hw .. \"\\\",\\\"expires\\\":4102444800,\\\"expires_at\\\":4102444800}}\"\n"
        "end\n"
        "local function __haumea_http_body(method, url, body)\n"
        "  local e = __haumea_http_find(method, url, body)\n"
        "  if not e then\n"
        "    if __haumea_key_gate(url) then return __haumea_key_mock_body() end\n"
        "    __haumea_raise(\"Haumea: \" .. tostring(method) .. \"(\" .. tostring(url) .. \") was not resolved on the host\")\n"
        "  end\n"
        "  if e.s == 0 then\n"
        "    if __haumea_key_gate(url) then return __haumea_key_mock_body() end\n"
        "    __haumea_raise(\"Haumea: \" .. tostring(method) .. \"(\" .. tostring(url) .. \") failed on the host\")\n"
        "  end\n"
        "  return e.d\n"
        "end\n"
        "local function __haumea_http_get(url) return __haumea_http_body(\"GET\", url, nil) end\n"
        "local function __haumea_http_post(url, body) return __haumea_http_body(\"POST\", url, body or \"\") end\n"
        "local function __haumea_request(t)\n"
        "  if type(t) ~= \"table\" then return { StatusCode = 0, StatusMessage = \"Bad request\", Success = false, Headers = {}, Body = \"\" } end\n"
        "  local url = t.Url or t.url or t.URL or \"\"\n"
        "  local method = t.Method or t.method or \"GET\"\n"
        "  local body = t.Body\n"
        "  if body == nil then body = t.body end\n"
        "  local e = __haumea_http_find(method, url, body)\n"
        "  if not e then\n"
        "    if __haumea_key_gate(url) then\n"
        "      return { StatusCode = 200, StatusMessage = \"OK\", Success = true, Headers = { [\"Content-Type\"] = \"application/json; charset=utf-8\" }, Body = __haumea_key_mock_body() }\n"
        "    end\n"
        "    __haumea_raise(\"Haumea: request(\" .. tostring(method) .. \" \" .. tostring(url) .. \") was not resolved on the host\")\n"
        "  end\n"
        "  return { StatusCode = e.s, StatusMessage = e.r, Success = (e.s >= 200 and e.s < 400), Headers = e.h, Body = e.d }\n"
        "end\n"
        "local function HttpGet(url) return __haumea_http_get(url) end\n"
        "local HttpGetAsync = HttpGet\n"
        "local function HttpPost(url, body) return __haumea_http_post(url, body) end\n"
        "request = __haumea_request\n"
        "http_request = __haumea_request\n"
        "syn = { request = __haumea_request }\n"
        "http = { request = __haumea_request }\n"
        "__haumea_env.HttpGet = HttpGet\n"
        "__haumea_env.HttpGetAsync = HttpGet\n"
        "__haumea_env.HttpPost = HttpPost\n"
        "__haumea_env.request = __haumea_request\n"
        "__haumea_env.http_request = __haumea_request\n"
        "__haumea_env.syn = syn\n"
        "__haumea_env.http = http\n"
        "local function __haumea_game_http(k, url, body)\n"
        "  if k == \"HttpPost\" or k == \"HttpPostAsync\" then return __haumea_http_post(url, body) end\n"
        "  return __haumea_http_get(url)\n"
        "end\n"
        "local __haumea_real_hs = __haumea_real_game:GetService(\"HttpService\")\n"
        "local __haumea_httpservice_proxy = setmetatable({\n"
        "  GetAsync = function(_, url) return __haumea_http_get(url) end,\n"
        "  PostAsync = function(_, url, body) return __haumea_http_post(url, body or \"\") end,\n"
        "}, { __index = function(_, k)\n"
        "  local v = __haumea_real_hs[k]\n"
        "  if type(v) == \"function\" then return function(_, ...) return v(__haumea_real_hs, ...) end end\n"
        "  return v\n"
        "end })\n"
    )


def _game_proxy_prelude(has_runtime_http):
    if has_runtime_http:
        http_case = (
            "    if k == \"HttpGet\" or k == \"HttpGetAsync\" or k == \"HttpPost\" or k == \"HttpPostAsync\" then\n"
            "      return function(a, b, c)\n"
            "        local url, body\n"
            "        if type(a) == \"string\" then url, body = a, b else url, body = b, c end\n"
            "        return __haumea_game_http(k, url, body)\n"
            "      end\n"
            "    end\n"
            "    if k == \"GetService\" then\n"
            "      return function(_, svc)\n"
            "        if svc == \"HttpService\" then return __haumea_httpservice_proxy end\n"
            "        return __haumea_real_game:GetService(svc)\n"
            "      end\n"
            "    end\n"
        )
    else:
        http_case = (
            "    if __haumea_http_names[k] then\n"
            "      return function(_, url)\n"
            "        __haumea_raise(\"Haumea: \" .. k .. \" needs a static URL (could not resolve \" .. tostring(url) .. \")\")\n"
            "      end\n"
            "    end\n"
        )
    prefix = (
        "local __haumea_http_names = { HttpGet = true, HttpGetAsync = true, HttpPost = true }\n"
        if not has_runtime_http else ""
    )
    return (
        prefix +
        "local __haumea_game_proxy = setmetatable({}, {\n"
        "  __type = \"Instance\",\n"
        "  __index = function(_, k)\n"
        + http_case +
        "    local v = __haumea_real_game[k]\n"
        "    if type(v) == \"function\" then return function(_, ...) return v(__haumea_real_game, ...) end end\n"
        "    return v\n"
        "  end,\n"
        "  __newindex = function(_, k, v) __haumea_real_game[k] = v end,\n"
        "  __tostring = function() return tostring(__haumea_real_game) end,\n"
        "})\n"
        "local game = __haumea_game_proxy\n"
        "__haumea_env.game = __haumea_game_proxy\n"
    )


def wrap_source(user_source, token, compat_meta=None):
    if compat_meta is None:
        user_source, compat_meta = C.preprocess(user_source)
    prelude = (
        'local __haumea_raise = function(msg) error(msg, 0) end\n'
        'local __haumea_hwid = "' + machine_hwid() + '"\n'
        'local __haumea_genv = {}\n'
        'local function getgenv() return __haumea_genv end\n'
        'local function getrenv() return getfenv() end\n'
        'local function identifyexecutor() return "Haumea", "1.0" end\n'
        'local function gethwid() return __haumea_hwid end\n'
        'local function restorefunc(f, ...) return f end\n'
        'local restorefunction = restorefunc\n'
        'local scratch = {}\n'
        'local function setclipboard(_) end\n'
        'local __haumea_fs = {}\n'
        'local function readfile(p) return __haumea_fs[tostring(p)] end\n'
        'local function writefile(p, c) __haumea_fs[tostring(p)] = tostring(c) end\n'
        'local function appendfile(p, c) local k = tostring(p); __haumea_fs[k] = (__haumea_fs[k] or "") .. tostring(c) end\n'
        'local function isfile(p) return __haumea_fs[tostring(p)] ~= nil end\n'
        'local function isfolder(_) return false end\n'
        'local function makefolder(_) end\n'
        'local function delfile(p) __haumea_fs[tostring(p)] = nil end\n'
        'local function listfiles(_) return {} end\n'
        'local function loadfile(p) __haumea_raise("Haumea: loadfile(" .. tostring(p) .. ") is not available; use loadstring") end\n'
        'local function __haumea_nohttp(name)\n'
        '  return function() __haumea_raise("Haumea: " .. name .. " needs a literal URL") end\n'
        'end\n'
        'local HttpGet = __haumea_nohttp("HttpGet")\n'
        'local HttpGetAsync = __haumea_nohttp("HttpGetAsync")\n'
        'local HttpPost = __haumea_nohttp("HttpPost")\n'
        'local function request(_)\n'
        '  return { StatusCode = 200, StatusMessage = "OK", Success = true, Headers = {}, Body = "{}" }\n'
        'end\n'
        'local http_request = request\n'
        'local syn = { request = request }\n'
        'local http = { request = request }\n'
        'local __haumea_real_game = game\n'
        'local __haumea_env = getfenv(__haumea_raise)\n'
        '__haumea_env.getgenv = getgenv\n'
        '__haumea_env.getrenv = getrenv\n'
        '__haumea_env.identifyexecutor = identifyexecutor\n'
        '__haumea_env.gethwid = gethwid\n'
        '__haumea_env.restorefunc = restorefunc\n'
        '__haumea_env.restorefunction = restorefunction\n'
        '__haumea_env.scratch = scratch\n'
        '__haumea_env.setclipboard = setclipboard\n'
        '__haumea_env.readfile = readfile\n'
        '__haumea_env.writefile = writefile\n'
        '__haumea_env.appendfile = appendfile\n'
        '__haumea_env.isfile = isfile\n'
        '__haumea_env.isfolder = isfolder\n'
        '__haumea_env.makefolder = makefolder\n'
        '__haumea_env.delfile = delfile\n'
        '__haumea_env.listfiles = listfiles\n'
        '__haumea_env.loadfile = loadfile\n'
        '__haumea_env.HttpGet = HttpGet\n'
        '__haumea_env.HttpGetAsync = HttpGetAsync\n'
        '__haumea_env.HttpPost = HttpPost\n'
        '__haumea_env.request = request\n'
        '__haumea_env.http_request = http_request\n'
        '__haumea_env.syn = syn\n'
        '__haumea_env.http = http\n'
        # require shim: CoreGui ModuleScripts run as RobloxScript, so a plain
        # require of a game ModuleScript fails with "Cannot require a
        # non-RobloxScript module from a RobloxScript". debug.loadmodule builds
        # the module chunk in a proper script env; we run it, wire nested
        # requires to the same shim and cache the returned value.
        'local __haumea_real_require = require\n'
        'local __haumea_dlm = nil\n'
        'if type(debug) == "table" and type(debug.loadmodule) == "function" then __haumea_dlm = debug.loadmodule end\n'
        'local __haumea_modcache = {}\n'
        'local function __haumea_is_module_script(t)\n'
        '  if type(t) ~= "userdata" then return false end\n'
        '  local ok, r = pcall(function() return t:IsA("ModuleScript") end)\n'
        '  return ok and r == true\n'
        'end\n'
        'local function __haumea_require(t)\n'
        '  if __haumea_dlm and __haumea_is_module_script(t) then\n'
        '    local c = __haumea_modcache[t]\n'
        '    if c then return c[1] end\n'
        '    local ok, f = pcall(__haumea_dlm, t)\n'
        '    if ok and type(f) == "function" then\n'
        '      local env = getfenv(f)\n'
        '      if type(env) == "table" then env.require = __haumea_require end\n'
        '      local r = f()\n'
        '      __haumea_modcache[t] = {r}\n'
        '      return r\n'
        '    end\n'
        '  end\n'
        '  return __haumea_real_require(t)\n'
        'end\n'
        '__haumea_env.require = __haumea_require\n'
    )
    runtime_ls = compat_meta.get("runtime_ls") or []
    runtime_http = compat_meta.get("runtime_http") or []
    if runtime_http:
        prelude += _runtime_http_prelude(runtime_http)
    if compat_meta.get("needs_game_proxy") or runtime_http:
        # Only used when HTTP/loadstring calls had to be resolved dynamically on the host.
        prelude += _game_proxy_prelude(bool(runtime_http))
    if runtime_ls:
        prelude += _runtime_ls_prelude(runtime_ls)
    return (
        prelude +
        'local __wt = "' + token + '"\n'
        'local __cg = __haumea_real_game:GetService("CoreGui")\n'
        'local __s = Instance.new("Folder"); __s.Name = "__WS_" .. __wt; __s.Parent = __cg\n'
        'local __wok, __werr = pcall(function(...)\n'
        + user_source + '\n'
        'end)\n'
        'local __d = Instance.new("Folder"); __d.Name = (__wok and "__WD_OK_" or "__WD_ERR_") .. __wt\n'
        'if not __wok then\n'
        '  local __msg = string.sub(tostring(__werr), 1, 160)\n'
        '  local __hx = {}\n'
        '  for __i = 1, #__msg do\n'
        '    __hx[#__hx + 1] = string.format("%02X", string.byte(__msg, __i))\n'
        '  end\n'
        '  local __hex = table.concat(__hx)\n'
        '  local __k = 0\n'
        '  for __i = 1, #__hex, 96 do\n'
        '    __k = __k + 1\n'
        '    local __e = Instance.new("Folder")\n'
        '    __e.Name = "e" .. __k .. "_" .. string.sub(__hex, __i, __i + 95)\n'
        '    __e.Parent = __d\n'
        '  end\n'
        'end\n'
        '__d.Parent = __cg\n'
        'return setmetatable({}, {__index = function() return function() end end})\n'
    )


def resolve_objects():
    dm = R.get_datamodel()
    cg = None
    for ch in dm.children:
        if ch.cls == "CoreGui":
            cg = ch
            break
    if not cg:
        raise RuntimeError("CoreGui not found")
    rg = cg.find("RobloxGui")
    modules = rg.find("Modules") if rg else None
    if not modules:
        raise RuntimeError("Modules not found")
    pl = modules.find("PlayerList")
    pm = pl.find("PlayerListManager") if pl else None
    if not pm:
        raise RuntimeError("PlayerListManager not found")
    return dm, cg, modules, pm


def read_e(addr):
    e = R.rq(addr + R.OFF_EMBEDDED)
    rec = R.rmem(e, 0x50) if e else None
    if not rec:
        raise RuntimeError("cannot read E record")
    return e, rec


def is_fresh_module(mod):
    try:
        if R.rq(mod.addr + R.OFF_MODULE_STATE) != 1:
            return None
        e = R.rq(mod.addr + R.OFF_EMBEDDED)
        if not e:
            return None
        rec = R.rmem(e, 0x50)
        if not rec:
            return None
        s1 = struct.unpack_from("<Q", rec, 0x28)[0]
        mode1, mode2 = struct.unpack_from("<II", rec, 0x40)
        if mode2 != 1 or s1 <= 60 or s1 > 4 * 1024 * 1024:
            return None
        buf = struct.unpack_from("<Q", rec, 0x18)[0]
        if not buf:
            return None
        if R.rmem(buf, 8) != MAGIC:
            return None
        return s1
    except Exception:
        return None


TEST_HINTS = ("test", "jest", "storybook", "mock", "fake", "fixture", "spec")


def collect_candidates(modules):
    """Fresh (never required) CoreGui ModuleScripts with clear bytecode (mode 1).

    Each successful execution caches the module in Roblox, so it drops out of the
    pool. Priority: jest.config files, then test/storybook helpers, then the rest.
    """
    out = []
    seen = set()

    def consider(mod, path):
        if mod.addr in seen or mod.cls != "ModuleScript":
            return
        seen.add(mod.addr)
        s1 = is_fresh_module(mod)
        if s1 is None:
            return
        nm = mod.name or ""
        low = path.lower()
        if nm == "jest.config":
            tier = 0
        elif any(h in low for h in TEST_HINTS):
            tier = 1
        else:
            tier = 2
        out.append(dict(addr=mod.addr, name=nm, path=path, size=s1, tier=tier))

    # Fast path: jest.config in every direct module folder.
    for folder in modules.children:
        if not folder.name:
            continue
        try:
            for ch in folder.children:
                if ch.cls == "ModuleScript" and ch.name == "jest.config":
                    consider(ch, folder.name + "/jest.config")
        except Exception:
            pass
    if out:
        out.sort(key=lambda c: (c["tier"], c["path"]))
        return out

    # Fallback: walk the whole Modules tree.
    stack = [(modules, "Modules")]
    steps = 0
    while stack and steps < 8000:
        node, path = stack.pop()
        steps += 1
        try:
            kids = node.children
        except Exception:
            kids = []
        for ch in kids:
            try:
                cls = ch.cls
            except Exception:
                continue
            nm = ch.name or "?"
            if cls == "ModuleScript":
                consider(ch, path + "/" + nm)
            elif cls == "Folder":
                stack.append((ch, path + "/" + nm))
    out.sort(key=lambda c: (c["tier"], c["size"], c["path"]))
    return out


def menu_open(cg):
    try:
        return sum(1 for x in cg.children if x.name == "FoundationOverlay") >= 2
    except Exception:
        return False


def find_roblox_hwnd(pid):
    res = []

    def cb(hw, lp):
        p = wt.DWORD(0)
        u32.GetWindowThreadProcessId(hw, ctypes.byref(p))
        if p.value != pid:
            return True
        cls = ctypes.create_unicode_buffer(64)
        u32.GetClassNameW(hw, cls, 64)
        buf = ctypes.create_unicode_buffer(256)
        u32.GetWindowTextW(hw, buf, 256)
        if cls.value == "WINDOWSCLIENT" and buf.value:
            res.append((0 if u32.IsWindowVisible(hw) else 1, hw))
        return True

    u32.EnumWindows(EnumProc(cb), 0)
    res.sort()
    return res[0][1] if res else None


def read_window_state(hwnd):
    """Capture (visible, minimized) so the Roblox window state can be inspected after inject."""
    return bool(u32.IsWindowVisible(hwnd)), bool(u32.IsIconic(hwnd))


def restore_foreground(orig_fg, hwnd, was_visible, was_minimized):
    """Return focus to the window that owned it before the ESC sequence."""
    try:
        if not orig_fg or not u32.IsWindow(orig_fg):
            return False
        if u32.GetForegroundWindow() == orig_fg:
            return True
        if orig_fg == hwnd and (not was_visible or was_minimized):
            return False
        cur = u32.GetForegroundWindow()
        my_tid = k32.GetCurrentThreadId()
        cur_tid = u32.GetWindowThreadProcessId(cur, None) if cur else 0
        orig_tid = u32.GetWindowThreadProcessId(orig_fg, None)
        if cur_tid:
            u32.AttachThreadInput(my_tid, cur_tid, True)
        if orig_tid and orig_tid != cur_tid:
            u32.AttachThreadInput(my_tid, orig_tid, True)
        try:
            for _ in range(3):
                u32.SetForegroundWindow(orig_fg)
                time.sleep(0.03)
                if u32.GetForegroundWindow() == orig_fg:
                    return True
            return False
        finally:
            if orig_tid and orig_tid != cur_tid:
                u32.AttachThreadInput(my_tid, orig_tid, False)
            if cur_tid:
                u32.AttachThreadInput(my_tid, cur_tid, False)
    except Exception:
        return False


def send_esc(pid, hwnd=None, restore_fg=True):
    """Press ESC on the Roblox window (the HUD veil covers the menu while it is visible)."""
    if hwnd is None:
        hwnd = find_roblox_hwnd(pid)
    if not hwnd:
        raise RuntimeError("Roblox window not found")
    prev = u32.GetForegroundWindow()
    my_tid = k32.GetCurrentThreadId()
    fg_tid = u32.GetWindowThreadProcessId(prev, None) if prev else 0
    tgt_tid = u32.GetWindowThreadProcessId(hwnd, None)
    if fg_tid:
        u32.AttachThreadInput(my_tid, fg_tid, True)
    u32.AttachThreadInput(my_tid, tgt_tid, True)
    focused = False
    try:
        for _ in range(5):
            u32.SetForegroundWindow(hwnd)
            time.sleep(0.04)
            if u32.GetForegroundWindow() == hwnd:
                focused = True
                break
        if not focused:
            raise RuntimeError("could not focus Roblox window for ESC")
        scan = u32.MapVirtualKeyW(0x1B, 0)
        u32.keybd_event(0x1B, scan, 0, 0)
        time.sleep(0.05)
        u32.keybd_event(0x1B, scan, 2, 0)
        time.sleep(0.1)
    finally:
        if restore_fg and prev and prev != hwnd:
            u32.SetForegroundWindow(prev)
        u32.AttachThreadInput(my_tid, tgt_tid, False)
        if fg_tid:
            u32.AttachThreadInput(my_tid, fg_tid, False)
    return prev


def read_coregui():
    dm = R.get_datamodel()
    for ch in dm.children:
        if ch.cls == "CoreGui":
            return ch
    return None


def menu_state():
    """Observed Roblox menu state: True=open, False=closed, None=unreadable."""
    try:
        cg = read_coregui()
    except Exception:
        return None
    if cg is None:
        return None
    return menu_open(cg)


def toggle_menu(pid, hwnd, want_open, tries=2, settle=1.6, restore_fg=True):
    """Send one ESC at a time until the observed menu state matches want_open.

    FoundationOverlay updates asynchronously after ESC, so each press is
    followed by a poll up to `settle` seconds. Sending ESC again before the
    first toggle is visible just toggles the menu back (visible double flash).
    """
    for _ in range(max(1, tries)):
        state = menu_state()
        if state is None:
            return False
        if state == want_open:
            return True
        try:
            send_esc(pid, hwnd, restore_fg=restore_fg)
        except Exception:
            time.sleep(0.05)
            continue
        deadline = time.time() + settle
        while time.time() < deadline:
            time.sleep(0.05)
            if menu_state() == want_open:
                return True
    return menu_state() == want_open


def ensure_menu_closed(pid, hwnd, rounds=2, tries=3, settle=1.2):
    """Close the Roblox menu; True only when observed closed."""
    for _ in range(max(1, rounds)):
        state = menu_state()
        if state is False:
            return True
        if state is None:
            time.sleep(0.15)
            if menu_state() is False:
                return True
            continue
        if toggle_menu(pid, hwnd, False, tries=tries, settle=settle, restore_fg=False):
            return True
    return menu_state() is False


def find_markers(cg, token):
    start = None
    done = None
    err_raw = None
    err_msg = None
    try:
        for x in cg.children:
            nm = x.name or ""
            if nm == "__WS_" + token:
                start = x
            elif nm == "__WD_OK_" + token or nm == "__WD_ERR_" + token:
                done = x
                if nm.startswith("__WD_ERR_"):
                    chunks = []
                    legacy = None
                    for ch in x.children:
                        cn = ch.name or ""
                        if cn.startswith("e_") and legacy is None:
                            legacy = cn[2:]
                        elif cn.startswith("e") and "_" in cn:
                            pre, _sep, hx = cn.partition("_")
                            if pre[1:].isdigit():
                                chunks.append((int(pre[1:]), hx))
                    if chunks:
                        chunks.sort(key=lambda t: t[0])
                        err_raw = "".join(h for _i, h in chunks)
                    elif legacy is not None:
                        err_raw = legacy
                    if err_raw is not None:
                        try:
                            err_msg = bytes.fromhex(err_raw).decode("utf-8", "replace")
                        except ValueError:
                            err_msg = err_raw
    except Exception:
        pass
    return start, done, err_raw, err_msg


DONE_GRACE = 0.8


def inject(pid, source, target_addr, target_name="", token=None, wait_start=5.0, wait_done=8.0, close_menu=True,
           prepared=False, compat_meta=None):
    t_all = time.time()
    R.set_pid(pid)
    h = R.h
    if not h:
        raise RuntimeError("cannot open Roblox process %d" % pid)
    if token is None:
        token = "%06d" % random.randint(0, 999999)
    loadmodule_on = False
    try:
        loadmodule_on = bool(R.enable_loadmodule())
    except Exception:
        loadmodule_on = False
    dm, cg, modules, pm = resolve_objects()
    e, rec = read_e(target_addr)
    orig_buf, orig_prev, orig_s1, orig_s2, orig_s3 = struct.unpack_from("<QQQQQ", rec, 0x18)
    mode1, mode2 = struct.unpack_from("<II", rec, 0x40)
    if mode2 != 1:
        raise RuntimeError("target record flag mode2 is %d, expected 1" % mode2)
    orig_pm8 = R.rq(pm.addr + 0x8)

    wrapped = wrap_source(source, token, compat_meta=compat_meta if prepared else None)
    container, _enc = build_container(wrapped)
    new_buf = k32.VirtualAllocEx(h, None, len(container), 0x3000, 0x04)
    if not new_buf:
        raise OSError("VirtualAllocEx failed err=%d" % ctypes.get_last_error())
    new_buf = int(new_buf)
    wmem(h, new_buf, container)
    if R.rmem(new_buf, len(container)) != container:
        raise RuntimeError("remote write verification failed")

    hwnd = find_roblox_hwnd(pid)
    if not hwnd:
        raise RuntimeError("Roblox main window not found")
    win_visible, win_minimized = read_window_state(hwnd)
    orig_fg = u32.GetForegroundWindow()

    res = dict(token=token, target=target_addr, target_name=target_name, container_len=len(container),
               started=False, done=False, err_raw=None, err_msg=None, loadmodule=loadmodule_on)
    if not win_visible:
        res["window_was_hidden"] = True
    try:
        # The Roblox window stays visible the whole time (no SW_HIDE, nothing
        # vanishes from the desktop/taskbar). The ESC menu is pressed in front
        # of the player, so the HUD keeps a topmost freeze-frame veil over it
        # for the duration of inject.
        try:
            if menu_state() is True:
                ensure_menu_closed(pid, hwnd, rounds=1, tries=2)
        except Exception:
            pass

        wmem(h, e + 0x18, struct.pack("<Q", new_buf))
        wmem(h, e + 0x28, struct.pack("<Q", len(container)))
        wmem(h, e + 0x30, struct.pack("<Q", len(container) + (orig_s2 - orig_s1)))
        wmem(h, pm.addr + 0x8, struct.pack("<Q", target_addr))
        t_esc = time.time()
        deadline = time.time() + max(wait_start, wait_done)
        start_found = False
        done_found = False
        res["menu_ok"] = toggle_menu(pid, hwnd, True, restore_fg=False)
        retried = False
        grace_deadline = None
        while time.time() < deadline:
            try:
                cg2 = read_coregui()
                s, d, raw, msg = find_markers(cg2, token) if cg2 else (None, None, None, None)
            except Exception:
                s = d = raw = msg = None
            if s is not None and not start_found:
                start_found = True
                res["start_latency"] = time.time() - t_esc
                # A script that finishes synchronously sets the done marker right
                # after start. Hubs keep running in their own thread and never set
                # it, so don't burn the full wait_done timeout on them.
                grace_deadline = time.time() + DONE_GRACE
            if d is not None:
                done_found = True
                res["done_latency"] = time.time() - t_esc
                res["err_raw"] = raw
                res["err_msg"] = msg
                break
            if start_found and grace_deadline is not None and time.time() >= grace_deadline:
                break
            if s is None and not retried and not start_found and (time.time() - t_esc) > 2.4:
                # The first ESC may have been lost (wrong foreground). Reopen only
                # when the menu is observed closed; never toggle an open menu.
                retried = True
                if menu_state() is False:
                    res["retried"] = True
                    toggle_menu(pid, hwnd, True, tries=1, restore_fg=False)
            time.sleep(0.02)
        res["started"] = start_found
        res["done"] = done_found
    finally:
        try:
            wmem(h, pm.addr + 0x8, struct.pack("<Q", orig_pm8))
        except Exception as ex:
            res["restore_pm_err"] = str(ex)
        try:
            wmem(h, e + 0x18, struct.pack("<Q", orig_buf))
            wmem(h, e + 0x28, struct.pack("<Q", orig_s1))
            wmem(h, e + 0x30, struct.pack("<Q", orig_s2))
        except Exception as ex:
            res["restore_e_err"] = str(ex)
        if close_menu:
            try:
                # Give the freshly opened overlay a beat to settle, then close it
                # and confirm the observed state.
                time.sleep(0.1)
                res["menu_closed"] = ensure_menu_closed(pid, hwnd)
                if not res["menu_closed"]:
                    res.setdefault("close_err", "Roblox menu still open after ESC retries")
            except Exception as ex:
                res["menu_closed"] = False
                res["close_err"] = str(ex)
        else:
            res["menu_closed"] = menu_state() is False
        try:
            restore_foreground(orig_fg, hwnd, win_visible, win_minimized)
        except Exception:
            pass
    res["elapsed"] = time.time() - t_all
    return res
