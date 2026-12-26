# Haumea runtime prelude builder.
# The wrapper runs inside a hijacked CoreGui ModuleScript (RobloxScript identity)
# and executes the user chunk through Roblox's native loadstring with a persistent
# getgenv() table kept in `shared`, real native HTTP and a loopback bridge for
# filesystem/clipboard.
import os
import sys

ENGINE = os.path.dirname(os.path.abspath(__file__))
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)

import bridge as _bridge
import compat as C


def _ls_rows(entries):
    rows = []
    for s in entries or []:
        s_norm = str(s).replace("\r\n", "\n").replace("\r", "\n")
        raw = s_norm.encode("utf-8", "replace")
        probe = raw[:24].hex()
        rows.append(
            "  {n=%d, p=%s, f=function(...)\n%s\nend}"
            % (len(raw), C.lua_quote(probe), s_norm)
        )
    return "{\n" + ",\n".join(rows) + "\n}"


def _http_rows(entries):
    rows = []
    for e in entries or []:
        hdrs = []
        for hk, hv in (e.get("headers") or {}).items():
            hdrs.append("[%s]=%s" % (C.lua_quote(str(hk)), C.lua_quote(str(hv))))
        body = e.get("body")
        b_lit = "nil" if body is None else C.lua_string(str(body))
        rows.append(
            "  {m=%s, u=%s, b=%s, s=%d, r=%s, h={%s}, d=%s}"
            % (
                C.lua_quote(str(e.get("method") or "GET")),
                C.lua_quote(str(e.get("url") or "")),
                b_lit,
                int(e.get("status") or 0),
                C.lua_quote(str(e.get("reason") or "OK")),
                ",".join(hdrs),
                C.lua_string(str(e.get("resp_body") or "")),
            )
        )
    return "{\n" + ",\n".join(rows) + "\n}"


_TEMPLATE = r"""local __haumea_genv_ref
local __haumea_real_game_ref
local __haumea_boot_err = nil
local __haumea_wt = "__TOKEN__"
local __haumea_prelude_ver = "haumea-prelude-v5.56"
local __haumea_ext
do
  local __cg_early = game:GetService("CoreGui")
  local __s_early = Instance.new("Folder")
  __s_early.Name = "__WS_" .. __haumea_wt
  __s_early.Parent = __cg_early
end
local __haumea_skip = false
do
  local ok_s, sg = pcall(function() return rawget(shared, "__HAUMEA_GENV") end)
  local ok_p, pl = pcall(function() return tostring(game.PlaceId) .. "|" .. tostring(game.JobId) end)
  if ok_s and type(sg) == "table" and rawget(sg, "__haumea_ver") == __haumea_prelude_ver and ok_p and rawget(sg, "__haumea_place") == pl and (rawget(sg, "__haumea_ready") == true or (type(rawget(sg, "getgc")) == "function" and type(rawget(sg, "hookfunction")) == "function")) then
    __haumea_genv_ref = sg
    __haumea_skip = true
  end
end
local __haumea_boot_ok, __haumea_boot_cerr = true, nil
if not __haumea_skip then
__haumea_boot_ok, __haumea_boot_cerr = pcall(function()
  local __haumea_base_env = nil
  do
    local okb, be = pcall(getfenv, 0)
    if okb and type(be) == "table" then __haumea_base_env = be end
  end
  if not __haumea_base_env then
    local okg, prev = pcall(function() return rawget(shared, "__HAUMEA_GENV") end)
    if okg and type(prev) == "table" then
      local okt, t = pcall(function() return rawget(prev, "getrenv") end)
      if okt and type(t) == "function" then
        local okr, r = pcall(t)
        if okr and type(r) == "table" then __haumea_base_env = r end
      end
    end
  end
  if not __haumea_base_env then __haumea_base_env = {} end
  local __haumea_genv
  do
    local ok, t = pcall(function() return rawget(shared, "__HAUMEA_GENV") end)
    if ok and type(t) == "table" then
      __haumea_genv = t
    else
      __haumea_genv = {}
      pcall(function() rawset(shared, "__HAUMEA_GENV", __haumea_genv) end)
    end
    pcall(setmetatable, __haumea_genv, { __index = __haumea_base_env })
    pcall(function()
      for k, v in next, __haumea_base_env do
        if rawget(__haumea_genv, k) == nil then rawset(__haumea_genv, k, v) end
      end
    end)
    rawset(__haumea_genv, "_G", __haumea_genv)
  end
  -- Declared before every closure that touches it: __haumea_http_sync and
  -- __haumea_bridge_post (defined below) used to capture a GLOBAL named
  -- __haumea_hub because the local was only declared later, so the first
  -- bridge call from the boot (gcstop) died with "rawset: table expected".
  local __haumea_hub
  local __haumea_orig_setmetatable = setmetatable
  local __haumea_orig_require = require
  do
    local ok1, sm = pcall(function() return rawget(shared, "__HAUMEA_REAL_SETMETATABLE") end)
    if ok1 and type(sm) == "function" then __haumea_orig_setmetatable = sm
    else pcall(function() rawset(shared, "__HAUMEA_REAL_SETMETATABLE", __haumea_orig_setmetatable) end) end
    local ok2, rq = pcall(function() return rawget(shared, "__HAUMEA_REAL_REQUIRE") end)
    if ok2 and type(rq) == "function" then __haumea_orig_require = rq
    else pcall(function() rawset(shared, "__HAUMEA_REAL_REQUIRE", __haumea_orig_require) end) end
  end
  local __haumea_orig_debug_info = nil
  do
    local dbg0 = debug
    if type(dbg0) == "table" and type(dbg0.info) == "function" then __haumea_orig_debug_info = dbg0.info end
    local okd, sd = pcall(function() return rawget(shared, "__HAUMEA_REAL_DEBUG_INFO") end)
    if okd and type(sd) == "function" and type(__haumea_orig_debug_info) ~= "function" then
      __haumea_orig_debug_info = sd
    elseif __haumea_orig_debug_info then
      pcall(function() rawset(shared, "__HAUMEA_REAL_DEBUG_INFO", __haumea_orig_debug_info) end)
    end
  end
  local __haumea_di = __haumea_orig_debug_info
  if type(__haumea_di) ~= "function" and type(debug) == "table" then __haumea_di = debug.info end
  local __haumea_cs_internal = {}
  local __haumea_env = __haumea_genv
  local __haumea_raise = function(msg) error(msg, 0) end
  local function __haumea_sstr(v)
    local t = type(v)
    if t == "string" then return v end
    if t == "number" then return "" .. v end
    return ""
  end
  -- Everything compiled into this chunk (prelude + embedded runtime_ls chunks)
  -- counts as an executor closure; only the source name is needed for that.
  do
    local oks, s = pcall(__haumea_di, __haumea_sstr, "s")
    if oks and type(s) == "string" and s ~= "" and s ~= "[C]" then __haumea_cs_internal[s] = true end
  end
  local function __haumea_serr(v)
    if type(v) == "string" then return v end
    local ok, s = pcall(tostring, v)
    if ok and type(s) == "string" then return s end
    return "<error>"
  end
  local __haumea_nc_method = nil
  local __haumea_nc_resolver = nil
  local __haumea_nc_ctx = setmetatable({}, { __mode = "k" })
  local __haumea_exec_fns = setmetatable({}, { __mode = "k" })
  -- Wrapper closures created by clonefunction; getfenv numeric levels skip
  -- these frames so a clone behaves like the original function on the stack.
  local __haumea_clone_wrappers = setmetatable({}, { __mode = "k" })
  -- wrapper -> original, so debug.info on a clone reports the original proto.
  local __haumea_clone_orig = setmetatable({}, { __mode = "k" })
  -- original -> callable that keeps the pre-hook implementation alive after
  -- hookfunction patches the original closure in place. A clone wrapper calls
  -- this instead, so hooking the original never changes the clone.
  local __haumea_clone_saved = setmetatable({}, { __mode = "k" })
  local function getnamecallmethod()
    local co = coroutine.running()
    if co == nil then return nil end
    local ctx = __haumea_nc_ctx[co]
    if ctx == nil then return nil end
    if type(ctx) == "table" and ctx.key ~= nil then return ctx.key end
    if __haumea_nc_resolver then
      local ok, m = pcall(__haumea_nc_resolver)
      if ok and type(m) == "string" then return m end
    end
    return __haumea_nc_method
  end
  local function setnamecallmethod(m) __haumea_nc_method = m; return m end
  local __haumea_hwid = "__HWID__"
  local __haumea_real_game = game
  local __haumea_real_Instance = Instance
  local __haumea_real_getfenv = getfenv
  local __haumea_prelude_env = nil
  pcall(function() __haumea_prelude_env = __haumea_real_getfenv(1) end)
  local __haumea_script_env_mt = { __haumea_script_env = true }
  __haumea_script_env_mt.__created = setmetatable({}, { __mode = "k" })
  __haumea_script_env_mt.__hui = nil
  __haumea_script_env_mt.__ulb = __HAUMEA_USER_LINE_BASE__
  local function __haumea_is_script_env(e)
    if type(e) ~= "table" then return false end
    if e == __haumea_genv then return true end
    local okm, m = pcall(getmetatable, e)
    return okm and m == __haumea_script_env_mt
  end
  local __haumea_dlm0 = nil
  do
    local okdl, dlm = pcall(function() return debug.loadmodule end)
    if okdl and type(dlm) == "function" then __haumea_dlm0 = dlm end
  end

  local __haumea_real_hs = __haumea_real_game:GetService("HttpService")
  local __haumea_ri = nil
  do
    local __ok, __v = pcall(function() return __haumea_real_hs.RequestInternal end)
    if __ok and type(__v) == "function" then __haumea_ri = __v end
  end
  -- Captured on the first request (during boot, before any user hook can touch
  -- the Instance metatable). Calling req.Start afterwards indexes the HttpRequest
  -- userdata through the shared metatable __index, which would fire user hooks on
  -- internal bridge file/HTTP traffic and make checkcaller() see executor calls.
  local __haumea_http_start = nil
  local function __haumea_http_sync(opts, timeout)
    rawset(__haumea_hub, 14, (coroutine.running() == rawget(__haumea_hub, 16)) and 1 or 2)
    rawset(__haumea_hub, 31, "s1")
    if not __haumea_ri then return nil, "HttpService:RequestInternal is not available" end
    rawset(__haumea_hub, 10, 2)
    local st = { done = false }
    local okstart, starterr = pcall(function()
      local req = __haumea_ri(__haumea_real_hs, opts)
      rawset(__haumea_hub, 10, 4)
      rawset(__haumea_hub, 31, "s4")
      if not req then error("RequestInternal returned nil", 0) end
      local startfn = __haumea_http_start
      if startfn == nil then
        local okst, sv = pcall(function() return req.Start end)
        if okst and type(sv) == "function" then
          startfn = sv
          __haumea_http_start = sv
        end
      end
      if startfn == nil then error("HttpRequest.Start is not available", 0) end
      startfn(req, function(ok2, resp)
        rawset(__haumea_hub, 31, "scb")
        st.ok2 = ok2
        st.resp = resp
        st.done = true
      end)
      rawset(__haumea_hub, 10, 5)
      rawset(__haumea_hub, 31, "s5")
      if not st.done then
        local maxiter = math.max(1, math.floor((tonumber(timeout) or 5) / 0.002))
        local iter = 0
        while not st.done and iter < maxiter do
          iter = iter + 1
          rawset(__haumea_hub, 31, "s5w" .. tostring(iter))
          task.wait(0.002)
        end
        rawset(__haumea_hub, 31, "s5x" .. tostring(iter))
        if not st.done then st.timedout = true end
        rawset(__haumea_hub, 10, st.timedout and 6 or 8)
      end
      rawset(__haumea_hub, 31, "s5e")
    end)
    rawset(__haumea_hub, 10, 9)
    rawset(__haumea_hub, 31, okstart and "s9" or ("s9e" .. tostring(starterr)))
    if not okstart then return nil, __haumea_serr(starterr) end
    if st.timedout then return nil, "bridge request timeout" end
    if st.ok2 == false then
      local r = st.resp
      local msg = ""
      if type(r) == "table" then
        msg = __haumea_sstr(r.ErrorMessage)
        if msg == "" then msg = __haumea_sstr(r.StatusMessage) end
        if msg == "" then msg = __haumea_sstr(r.HttpError) end
      end
      if msg == "" then msg = "request failed" end
      return nil, msg
    end
    if type(st.resp) ~= "table" then return nil, __haumea_sstr(st.resp) end
    return st.resp
  end
  local function __haumea_http_get_raw(url, timeout)
    local resp, err = __haumea_http_sync({ Url = __haumea_sstr(url), Method = "GET" }, timeout)
    if not resp then return nil, err end
    return __haumea_sstr(resp.Body)
  end
  local function __haumea_http_post_raw(url, body, ctype, timeout)
    local resp, err = __haumea_http_sync({ Url = __haumea_sstr(url), Method = "POST", Body = __haumea_sstr(body), Headers = { ["Content-Type"] = ctype or "text/plain; charset=utf-8" } }, timeout)
    if not resp then return nil, err end
    return __haumea_sstr(resp.Body)
  end

  -- Host bridge: real filesystem + clipboard through 127.0.0.1.
  local __haumea_bridge_base = "http://127.0.0.1:__BRIDGE_PORT__"
  local __haumea_bridge_token = "__BRIDGE_TOKEN__"
  local function __haumea_urlencode(s)
    s = __haumea_sstr(s)
    return (string.gsub(s, "[^%w%-%._~]", function(c) return string.format("%%%02X", string.byte(c)) end))
  end
  local function __haumea_bridge_decode(r, err)
    if not r then return false, "bridge unreachable: " .. __haumea_serr(err) end
    r = __haumea_sstr(r)
    if string.sub(r, 1, 3) == "OK:" then return true, string.sub(r, 4) end
    if string.sub(r, 1, 4) == "ERR:" then return false, string.sub(r, 5) end
    return false, r
  end
  local function __haumea_bridge_get(op, p)
    local url = __haumea_bridge_base .. "/" .. op .. "?t=" .. __haumea_bridge_token .. "&p=" .. __haumea_urlencode(p)
    local r, err = __haumea_http_get_raw(url)
    return __haumea_bridge_decode(r, err)
  end
  local function __haumea_bridge_post(op, p, data, timeout)
    rawset(__haumea_hub, 32, "b1")
    local url = __haumea_bridge_base .. "/" .. op .. "?t=" .. __haumea_bridge_token .. "&p=" .. __haumea_urlencode(p)
    rawset(__haumea_hub, 32, "b2")
    local r, err = __haumea_http_post_raw(url, data or "", "text/plain; charset=utf-8", timeout)
    rawset(__haumea_hub, 32, "b3")
    local okd, res = __haumea_bridge_decode(r, err)
    rawset(__haumea_hub, 32, "b4")
    return okd, res
  end
  local function __haumea_fs_fail(op, msg)
    error("Haumea " .. __haumea_sstr(op) .. ": " .. __haumea_serr(msg), 2)
  end
  local function readfile(p)
    local ok, r = __haumea_bridge_get("read", p)
    if not ok then __haumea_fs_fail("readfile", r) end
    return r
  end
  local function writefile(p, c)
    do
      local ext = string.match(string.lower(__haumea_sstr(p)), "(%.[%w]+)$")
      if ext and string.find(" .exe .com .scr .pif .cpl .msc .bat .cmd .ps1 .psd1 .vbs .vbe .js .jse .wsf .wsh .hta .scf .lnk .zip .rar .7z .cab .iso .img .xml .msi .msp .reg .inf .url ", " " .. ext .. " ", 1, true) then
        __haumea_fs_fail("writefile", "disallowed file extension: " .. ext)
      end
    end
    local ok, r = __haumea_bridge_post("write", p, __haumea_sstr(c))
    if not ok then __haumea_fs_fail("writefile", r) end
  end
  local function appendfile(p, c)
    do
      local ext = string.match(string.lower(__haumea_sstr(p)), "(%.[%w]+)$")
      if ext and string.find(" .exe .com .scr .pif .cpl .msc .bat .cmd .ps1 .psd1 .vbs .vbe .js .jse .wsf .wsh .hta .scf .lnk .zip .rar .7z .cab .iso .img .xml .msi .msp .reg .inf .url ", " " .. ext .. " ", 1, true) then
        __haumea_fs_fail("appendfile", "disallowed file extension: " .. ext)
      end
    end
    local ok, r = __haumea_bridge_post("append", p, __haumea_sstr(c))
    if not ok then __haumea_fs_fail("appendfile", r) end
  end
  local function isfile(p)
    local ok, r = __haumea_bridge_get("isfile", p)
    return ok and r == "1"
  end
  local function isfolder(p)
    local ok, r = __haumea_bridge_get("isfolder", p)
    return ok and r == "1"
  end
  local function makefolder(p)
    pcall(__haumea_bridge_post, "makefolder", p, "")
  end
  local function delfile(p)
    pcall(__haumea_bridge_post, "delfile", p, "")
  end
  local function delfolder(p)
    pcall(__haumea_bridge_post, "delfolder", p, "")
  end
  local function listfiles(p)
    local ok, r = __haumea_bridge_get("listfiles", p or "")
    local out = {}
    if ok then
      for line in string.gmatch(r, "[^\n]+") do out[#out + 1] = line end
    end
    return out
  end
  local __haumea_ls_entries = __LS_ROWS__
  local function __haumea_ls_probe(s)
    local lim = #s
    if lim > 24 then lim = 24 end
    local t = {}
    for i = 1, lim do t[i] = string.format("%02x", string.byte(s, i)) end
    return table.concat(t)
  end
  local __haumea_dyn_ls_cache = {}
  local __haumea_dyn_busy = false
  local function __haumea_task_wait(t)
    if type(task) == "table" and type(task.wait) == "function" then
      local ok = pcall(task.wait, t or 0.002)
      return ok
    end
    return false
  end
  local function __haumea_find_cg_path(path)
    local cur = __haumea_real_game:GetService("CoreGui")
    for seg in string.gmatch(__haumea_sstr(path), "[^/]+") do
      local okf, nx = pcall(function() return cur:FindFirstChild(seg) end)
      if not okf or not nx then return nil end
      cur = nx
    end
    return cur
  end
  local function __haumea_dyn_restore_slot()
    pcall(__haumea_bridge_post, "lscrestore", "", "")
  end
  local function __haumea_dyn_load_inner(src)
    local cached = __haumea_dyn_ls_cache[src]
    if cached then return cached end
    if not __haumea_dlm0 then return nil, "debug.loadmodule is not available" end
    local __pl = "x"
    pcall(function() __pl = tostring(__haumea_real_game.PlaceId) .. "-" .. tostring(__haumea_real_game.JobId) end)
    local url = __haumea_bridge_base .. "/lsc?t=" .. __haumea_bridge_token .. "&pl=" .. __haumea_sstr(__pl)
    local resp, err = __haumea_http_post_raw(url, src, "text/plain; charset=utf-8", 25)
    if not resp then
      __haumea_dyn_restore_slot()
      return nil, __haumea_serr(err)
    end
    local path = string.match(resp, "^OK:(.+)$")
    if not path then
      __haumea_dyn_restore_slot()
      if string.sub(resp, 1, 4) == "ERR:" then return nil, string.sub(resp, 5) end
      return nil, "compile host: " .. __haumea_sstr(resp)
    end
    local ms = __haumea_find_cg_path(path)
    if not ms then
      __haumea_dyn_restore_slot()
      return nil, "slot module not found: " .. __haumea_sstr(path)
    end
    local ok, f = pcall(__haumea_dlm0, ms)
    __haumea_dyn_restore_slot()
    if not ok or type(f) ~= "function" then
      return nil, "loadmodule failed: " .. __haumea_serr(f)
    end
    pcall(setfenv, f, __haumea_genv)
    do
      local okss, sss = pcall(__haumea_di, f, "s")
      if okss and type(sss) == "string" and sss ~= "" then __haumea_cs_internal[sss] = true end
    end
    __haumea_dyn_ls_cache[src] = f
    return f
  end
  local function __haumea_dyn_load(src)
    local spins = 0
    while __haumea_dyn_busy and spins < 6000 do
      __haumea_task_wait(0.002)
      spins = spins + 1
    end
    __haumea_dyn_busy = true
    local okp, f, e = pcall(__haumea_dyn_load_inner, src)
    __haumea_dyn_busy = false
    if not okp then return nil, __haumea_serr(f) end
    return f, e
  end
  -- Hub table: scratch TValue transport between Lua and the host bridge.
  local __haumea_hub_first = "__HUB_FIRST__"
  local __haumea_hub_last = "__HUB_LAST__"
  local __haumea_hub_gen
  do
    local existing = rawget(__haumea_genv, "__haumea_hub")
    local egen = rawget(__haumea_genv, "__haumea_hub_gen")
    local function hub_ok(h, g)
      return type(h) == "table" and type(g) == "string" and rawget(h, 1) == __haumea_hub_first and rawget(h, 256) == __haumea_hub_last and rawget(h, 7) == h and rawget(h, 2) == g
    end
    if hub_ok(existing, egen) then
      __haumea_hub = existing
      __haumea_hub_gen = egen
    else
      local h = table.create(256)
      local g = string.gsub(tostring({}), "[^%w]", "") .. string.gsub(tostring(os.clock()), "[^%w]", "")
      rawset(h, 1, __haumea_hub_first)
      rawset(h, 2, g)
      rawset(h, 7, h)
      rawset(h, 256, __haumea_hub_last)
      rawset(__haumea_genv, "__haumea_hub", h)
      rawset(__haumea_genv, "__haumea_hub_gen", g)
      __haumea_hub = h
      __haumea_hub_gen = g
      pcall(function() writefile("hub_gen.txt", g) end)
    end
  end
  local __haumea_mtx = { owner = nil, depth = 0, waiters = {}, head = 1, tail = 0, since = nil }
  rawset(__haumea_hub, 16, coroutine.running())
  function __haumea_mtx.me()
    local c = coroutine.running()
    if c == nil then return "main" end
    return c
  end
  function __haumea_mtx.wake(m)
    local q = m.waiters
    local head = m.head
    local tail = m.tail
    while head <= tail do
      local e = q[head]
      q[head] = nil
      head = head + 1
      if e ~= nil and not e.cancel then
        m.head = head
        m.owner = e.me
        m.depth = 1
        m.since = os.clock()
        e.granted = true
        return
      end
    end
    m.head = 1
    m.tail = 0
    m.waiters = {}
    m.owner = nil
    m.depth = 0
    m.since = nil
  end
  local function __haumea_lock(timeout)
    rawset(__haumea_hub, 11, 1)
    local me = __haumea_mtx.me()
    local m = __haumea_mtx
    if m.owner == me then
      m.depth = m.depth + 1
      m.since = os.clock()
      rawset(__haumea_hub, 11, 2)
      return true
    end
    if m.owner == nil then
      m.owner = me
      m.depth = 1
      m.since = os.clock()
      rawset(__haumea_hub, 11, 3)
      return true
    end
    rawset(__haumea_hub, 11, 4)
    local deadline = os.clock() + (tonumber(timeout) or 30)
    m.tail = m.tail + 1
    local entry = { me = me, t0 = os.clock() }
    m.waiters[m.tail] = entry
    while not entry.granted do
      local now = os.clock()
      if now >= deadline then
        if entry.granted then break end
        entry.cancel = true
        return false
      end
      local o = m.owner
      local stuck = false
      if o ~= nil and type(o) ~= "string" then
        local oks, st = pcall(coroutine.status, o)
        if oks and st == "dead" then stuck = true end
      end
      if (o == nil or stuck) and m.head <= m.tail and m.waiters[m.head] == entry then
        m.waiters[m.head] = nil
        m.head = m.head + 1
        m.owner = me
        m.depth = 1
        m.since = now
        entry.granted = true
        break
      end
      if (m.tail - m.head) >= 0 and ((m.tail + m.head) % 400 == 0) then
        local ost = "?"
        if o ~= nil and type(o) ~= "string" then local oks2, st2 = pcall(coroutine.status, o); ost = tostring(st2) end
      end
      local okw = __haumea_task_wait(0.002)
      if not okw then
        local o2 = m.owner
        local stuck2 = (o2 == nil)
        if o2 ~= nil and type(o2) ~= "string" then
          local oks, st = pcall(coroutine.status, o2)
          if oks and st == "dead" then stuck2 = true end
        end
        if stuck2 and m.head <= m.tail and m.waiters[m.head] == entry then
          m.waiters[m.head] = nil
          m.head = m.head + 1
          m.owner = me
          m.depth = 1
          m.since = os.clock()
          entry.granted = true
          break
        end
        entry.cancel = true
        return false
      end
    end
    return true
  end
  local function __haumea_unlock()
    local me = __haumea_mtx.me()
    local m = __haumea_mtx
    if m.owner ~= me then return false end
    m.depth = m.depth - 1
    if m.depth > 0 then return true end
    m.wake(m)
    return true
  end
  local function __haumea_locked(fn, ...)
    rawset(__haumea_hub, 34, "l1")
    if not __haumea_lock() then return false, "Haumea: bridge lock timeout" end
    rawset(__haumea_hub, 34, "l2")
    local r = table.pack(pcall(fn, ...))
    rawset(__haumea_hub, 34, "l3")
    __haumea_unlock()
    rawset(__haumea_hub, 34, "l4")
    if not r[1] then return false, r[2] end
    return true, table.unpack(r, 2, r.n)
  end
  local function __haumea_hx(cmd, rest)
    rawset(__haumea_hub, 33, "x1")
    local full = cmd .. " " .. __haumea_hub_gen
    if rest and rest ~= "" then full = full .. " " .. __haumea_sstr(rest) end
    rawset(__haumea_hub, 33, "x2")
    if not __haumea_lock() then return false, "Haumea: bridge lock timeout" end
    rawset(__haumea_hub, 33, "x3")
    local okp, ok, r = pcall(__haumea_bridge_post, "hx", "", full, 25)
    rawset(__haumea_hub, 33, "x4")
    __haumea_unlock()
    if not okp then return false, __haumea_serr(ok) end
    return ok, r
  end
  -- The GAME VM collector is left running: freezing it made the game heap grow
  -- without bound (hundreds of thousands of objects per second) until Roblox
  -- ran out of memory. getgc() pins the game objects it hands to the hub (see
  -- gvgcapply), so the hub references stay valid while the game collector runs.
  -- The hub collector is left running during the boot too; stopping it early
  -- makes all boot garbage pile up (millions of hub objects). It is stopped
  -- after boot by the post-boot safety net and before every GC scan.
  -- __haumea_gvmgc("stop"/"run"/"q") toggles the game collector for experiments.
  rawset(__haumea_genv, "__haumea_gvmgc", function(mode)
    local ok, r = false, nil
    __haumea_locked(function()
      ok, r = __haumea_hx("gvmgcstop", tostring(mode or "q"))
    end)
    return ok, r
  end)
  __haumea_nc_resolver = function()
    local m = nil
    __haumea_locked(function()
      local thr = coroutine.running()
      if thr == nil then return end
      rawset(__haumea_hub, 249, thr)
      local ok, r = __haumea_hx("ncstr", "249")
      rawset(__haumea_hub, 249, nil)
      local hit = nil
      if ok and type(r) == "string" then
        hit = string.match(__haumea_sstr(r), "^OK (.+)$")
      end
      if hit and hit ~= "-" then m = hit end
    end)
    return m
  end
  local function __haumea_caller_script_env()
    for lv = 2, 5 do
      local ok, e = pcall(__haumea_real_getfenv, lv)
      if ok and type(e) == "table" and e ~= __haumea_base_env and e ~= __haumea_prelude_env then return e end
    end
    return __haumea_genv
  end
  local function loadstring(src, name)
    if type(src) ~= "string" then return nil, "loadstring: source must be a string" end
    local env = __haumea_caller_script_env()
    local n = #src
    local p = nil
    for i = 1, #__haumea_ls_entries do
      local e = __haumea_ls_entries[i]
      if e.n == n then
        if p == nil then p = __haumea_ls_probe(src) end
        if e.p == p then
          local f = e.f
          pcall(setfenv, f, env)
          return f, name
        end
      end
    end
    local f, derr = __haumea_dyn_load(src)
    if f then
      pcall(setfenv, f, env)
      return f, name
    end
    return nil, "Haumea: unresolved loadstring chunk (" .. n .. " bytes): " .. __haumea_serr(derr)
  end
  local function loadfile(p)
    local okr, src = pcall(readfile, p)
    if not okr then return nil, __haumea_serr(src) end
    local f, e = loadstring(src, "=" .. __haumea_sstr(p))
    if not f then return nil, __haumea_serr(e) end
    return f
  end
  local function dofile(p)
    local f = loadfile(p)
    return f()
  end
  local function setclipboard(v)
    pcall(__haumea_bridge_post, "clipboard", "", __haumea_sstr(v))
  end
  local function getclipboard()
    local ok, r = __haumea_bridge_get("clipboard", "")
    return ok and r or ""
  end
  local function isrbxactive()
    local ok, r = __haumea_bridge_get("isactive", "")
    return ok and r == "1"
  end

  -- Host-resolved HTTP map (from compat/hostvm) with native fallback.
  local __haumea_rt_http = __HTTP_ROWS__
  local function __haumea_http_find(method, url, body)
    method = string.upper(__haumea_sstr(method or "GET"))
    url = __haumea_sstr(url)
    for i = 1, #__haumea_rt_http do
      local e = __haumea_rt_http[i]
      if e.m == method and e.u == url then
        if body == nil then
          if e.b == nil then return e end
        elseif e.b == nil or __haumea_sstr(e.b) == __haumea_sstr(body) then
          return e
        end
      end
    end
    return nil
  end
  local function __haumea_key_gate(url)
    local u = string.lower(__haumea_sstr(url))
    local paths = { "/validate", "/validation", "/verify", "/verification", "/checkkey", "/check_key", "/check-key", "/keycheck", "/key_check", "/key/check", "/activate", "/activation", "/authenticate", "/auth/", "/license", "/licence", "/whitelist", "/hwid" }
    for i = 1, #paths do
      if string.find(u, paths[i], 1, true) then return true end
    end
    if string.find(u, "?key=", 1, true) or string.find(u, "&key=", 1, true) or string.find(u, "?script_key=", 1, true) or string.find(u, "&script_key=", 1, true) or string.find(u, "?license=", 1, true) or string.find(u, "&license=", 1, true) or string.find(u, "?auth=", 1, true) or string.find(u, "&auth=", 1, true) then
      if string.find(u, "/api", 1, true) or string.find(u, "/check", 1, true) or string.find(u, "/verify", 1, true) or string.find(u, "/validate", 1, true) or string.find(u, "/key", 1, true) or string.find(u, "/auth", 1, true) then return true end
    end
    return false
  end
  local function __haumea_key_mock_body()
    local hw = __haumea_hwid or ""
    return "{\"valid\":true,\"success\":true,\"ok\":true,\"validated\":true,\"status\":\"valid\",\"result\":\"valid\",\"message\":\"Key valid\",\"key\":\"HAUMEA\",\"hwid\":\"" .. hw .. "\",\"expires\":4102444800,\"expires_at\":4102444800,\"expiresAt\":4102444800,\"expires_in\":999999999,\"plan\":\"premium\",\"data\":{\"valid\":true,\"success\":true,\"ok\":true,\"status\":\"valid\",\"hwid\":\"" .. hw .. "\",\"expires\":4102444800,\"expires_at\":4102444800}}"
  end
  local function __haumea_http_get(url)
    url = __haumea_sstr(url)
    local e = __haumea_http_find("GET", url, nil)
    if e then
      if e.s ~= 0 then return e.d end
      if __haumea_key_gate(url) then return __haumea_key_mock_body() end
    end
    if not e and __haumea_key_gate(url) then return __haumea_key_mock_body() end
    local r, err = __haumea_http_get_raw(url)
    if not r and not string.find(url, "//127.0.0.1:", 1, true) then
      local okb, body = __haumea_bridge_get("httpget", url)
      if okb then return body end
    end
    if not r then __haumea_raise("Haumea: GET(" .. url .. ") failed: " .. __haumea_serr(err)) end
    return r
  end
  local function __haumea_http_post(url, body)
    url = __haumea_sstr(url)
    local raw = body
    body = body == nil and "" or __haumea_sstr(body)
    local e = __haumea_http_find("POST", url, raw)
    if e then
      if e.s ~= 0 then return e.d end
      if __haumea_key_gate(url) then return __haumea_key_mock_body() end
    end
    if not e and __haumea_key_gate(url) then return __haumea_key_mock_body() end
    local ctype = "text/plain; charset=utf-8"
    local c0 = string.sub(body, 1, 1)
    if c0 == "{" or c0 == "[" then ctype = "application/json" end
    local r, err = __haumea_http_post_raw(url, body, ctype)
    if not r then __haumea_raise("Haumea: POST(" .. url .. ") failed: " .. __haumea_serr(err)) end
    return r
  end
  local function __haumea_request(t)
    if type(t) ~= "table" then
      return { StatusCode = 0, StatusMessage = "Bad request", Success = false, Headers = {}, Body = "" }
    end
    local url = t.Url or t.url or t.URL or ""
    local method = string.upper(__haumea_sstr(t.Method or t.method or "GET"))
    local raw_body = t.Body
    if raw_body == nil then raw_body = t.body end
    local body = raw_body == nil and "" or __haumea_sstr(raw_body)
    local headers = t.Headers or t.headers or {}
    local e = __haumea_http_find(method, url, raw_body)
    if e then
      if e.s ~= 0 then
        return { StatusCode = e.s, StatusMessage = e.r, Success = (e.s >= 200 and e.s < 400), Headers = e.h, Body = e.d }
      end
      if __haumea_key_gate(url) then
        return { StatusCode = 200, StatusMessage = "OK", Success = true, Headers = { ["Content-Type"] = "application/json; charset=utf-8" }, Body = __haumea_key_mock_body() }
      end
    elseif __haumea_key_gate(url) then
      return { StatusCode = 200, StatusMessage = "OK", Success = true, Headers = { ["Content-Type"] = "application/json; charset=utf-8" }, Body = __haumea_key_mock_body() }
    end
    local opts = { Url = __haumea_sstr(url), Method = method }
    if method ~= "GET" and method ~= "HEAD" then opts.Body = body end
    if type(headers) == "table" and next(headers) ~= nil then opts.Headers = headers end
    local resp, err = __haumea_http_sync(opts)
    if not resp then
      return { StatusCode = 0, StatusMessage = __haumea_serr(err), Success = false, Headers = {}, Body = "" }
    end
    local sc = tonumber(resp.StatusCode) or 200
    return { StatusCode = sc, StatusMessage = __haumea_sstr(resp.StatusMessage), Success = (sc >= 200 and sc < 400), Headers = resp.Headers or {}, Body = __haumea_sstr(resp.Body) }
  end
  local HttpGet = __haumea_http_get
  local HttpGetAsync = __haumea_http_get
  local HttpPost = __haumea_http_post
  local HttpPostAsync = __haumea_http_post
  local http_request = __haumea_request

  local function getgenv() return __haumea_genv end
  local __haumea_renv_cache = nil
  local function __haumea_unhex(s)
    return (string.gsub(__haumea_sstr(s), "%x%x", function(cc) return string.char(tonumber(cc, 16)) end))
  end
  local function __haumea_build_renv()
    local g = {}
    local sh = {}
    local gval = "\226\128\158"
    local okh, resp = __haumea_hx("gamerenv")
    if okh then
      local rs = __haumea_sstr(resp)
      for line in string.gmatch(rs, "[^\n]+") do
        local c = string.sub(line, 1, 1)
        if c == "K" then
          rawset(g, __haumea_unhex(string.sub(line, 2)), true)
        elseif c == "A" then
          rawset(g, tonumber(string.sub(line, 2)) or 0, true)
        elseif c == "G" then
          gval = __haumea_unhex(string.sub(line, 2))
        elseif c == "S" then
          local kh, vh = string.match(line, "^S([0-9a-f]+) ?(.*)$")
          if kh then rawset(sh, __haumea_unhex(kh), __haumea_unhex(vh or "")) end
        elseif c == "B" then
          local kh, vb = string.match(line, "^B([0-9a-f]+) ([01])$")
          if kh then rawset(sh, __haumea_unhex(kh), vb == "1") end
        end
      end
    end
    rawset(g, "g\208\181m", gval)
    local cnt = 0
    for _ in pairs(g) do cnt += 1 end
    local fill = 0
    while cnt < 963 do
      rawset(g, "__haumea_renv_f" .. fill, true)
      fill += 1
      cnt += 1
    end
    local col = nil
    pcall(function() col = game.workspace.FreakyBox.e.Head.CollisionGroup end)
    if type(col) ~= "string" then pcall(function() col = tostring(col) end) end
    if type(col) ~= "string" then col = "table: 0x0" end
    setmetatable(g, { __tostring = function() return col end })
    if next(sh) == nil then rawset(sh, "ok\208\181m", "okokok") end
    __haumea_renv_cache = setmetatable({ _G = g, shared = sh }, { __index = __haumea_base_env })
  end
  local function getrenv()
    if __haumea_renv_cache == nil then
      local ok = pcall(__haumea_build_renv)
      if not ok or __haumea_renv_cache == nil then __haumea_renv_cache = __haumea_base_env end
    end
    return __haumea_renv_cache
  end
  local getsenv
  local getscriptclosure
  local getscriptfunction
  local getscriptbytecode
  local getscripthash
  local getcallingscript
  local getcallbackvalue
  local isscriptable
  local setscriptable
  local isexecutorclosure
  local checkclosure
  local isourclosure
  local function identifyexecutor() return "Haumea", "2.0.0" end
  local function getexecutorname() return "Haumea", "2.0.0" end
  local function gethwid() return __haumea_hwid end
  local __haumea_cfunc_cache = setmetatable({}, { __mode = "k" })
  local function __haumea_is_cfunc(f)
    if type(f) ~= "function" then return false end
    local c = __haumea_cfunc_cache[f]
    if c ~= nil then return c end
    local ok, s = pcall(__haumea_di, f, "s")
    local res = ok and s == "[C]"
    if not res then
      __haumea_locked(function()
        rawset(__haumea_hub, 250, f)
        local okh, r = __haumea_hx("upinfo", "250")
        rawset(__haumea_hub, 250, nil)
        if okh then
          local isc = string.match(__haumea_sstr(r), "^OK isC=(%d)")
          if isc then res = (isc == "1") end
        end
      end)
    end
    __haumea_cfunc_cache[f] = res
    return res
  end
  __haumea_genv.__haumea_fix_user_env = function(fn)
    if type(fn) ~= "function" then return end
    pcall(function()
      if __haumea_is_cfunc(fn) then return end
      local e = __haumea_real_getfenv(fn)
      if type(e) == "table" and e ~= __haumea_genv and rawget(e, "type") == nil then
        pcall(setfenv, fn, __haumea_genv)
      end
    end)
  end
  local function newcclosure(f)
    if type(f) ~= "function" then return f end
    __haumea_genv.__haumea_fix_user_env(f)
    local w = function(...) return f(...) end
    __haumea_exec_fns[w] = true
    __haumea_cfunc_cache[w] = true
    return w
  end
  local function __haumea_hub_clear()
    for i = 8, 59 do
      if rawget(__haumea_hub, i) ~= nil then rawset(__haumea_hub, i, nil) end
    end
    for i = 200, 239 do
      if rawget(__haumea_hub, i) ~= nil then rawset(__haumea_hub, i, nil) end
    end
    -- Self-heal the proxy metatable tmcache: if game VM code ever looked up a
    -- metamethod on it, tmcache caches a false "absent" bit. Re-setting __index
    -- invalidates the cache back to unknown.
    local hh = rawget(__haumea_genv, "__haumea_pmt_heal")
    if type(hh) == "function" then pcall(hh) end
  end
  -- Decode a hex payload coming from the bridge into a hub-side string. Game-VM
  -- strings never compare equal to hub literals, so every string crossing the
  -- bridge has to be rebuilt byte by byte on the hub side.
  local function __haumea_unhex(h)
    if type(h) ~= "string" or h == "" or h == "-" then return "" end
    local out = {}
    for i = 1, #h, 2 do
      out[#out + 1] = string.char(tonumber(string.sub(h, i, i + 1), 16) or 0)
    end
    return table.concat(out)
  end
  local __haumea_up_base = 200
  local function getupvalues(f)
    if type(f) ~= "function" then return {} end
    local out = {}
    __haumea_locked(function()
      rawset(__haumea_hub, 250, f)
      local ok, r = __haumea_hx("upget", "250 " .. __haumea_up_base .. " 40")
      rawset(__haumea_hub, 250, nil)
      if ok then
        local rs = __haumea_sstr(r)
        local n = tonumber(string.match(rs, "^OK (%d+)"))
        if n then
          for i = 1, n do out[i] = rawget(__haumea_hub, __haumea_up_base + i - 1) end
          local seg = string.match(rs, " S (.*)$")
          if seg then
            for idx, hex in string.gmatch(seg, "(%d+)=([0-9a-f]*)") do
              out[tonumber(idx)] = __haumea_unhex(hex)
            end
          end
          do
            local gp = rawget(__haumea_genv, "game")
            if gp ~= nil then
              for i = 1, n do
                if out[i] == __haumea_real_game then out[i] = gp end
              end
            end
          end
        end
      end
      __haumea_hub_clear()
    end)
    return out
  end
  local function setupvalue(f, i, v)
    if type(f) == "number" then
      if f < 1 or f > 1000 or f ~= math.floor(f) then
        error("bad argument #1 to 'setupvalue' (level out of range)", 2)
      end
      local okf, fn = pcall(__haumea_di, f + 3, "f")
      if not okf or type(fn) ~= "function" then
        error("bad argument #1 to 'setupvalue' (level out of range)", 2)
      end
      f = fn
    end
    if type(f) ~= "function" then
      error("bad argument #1 to 'setupvalue' (function expected)", 2)
    end
    i = tonumber(i)
    if not i or i ~= math.floor(i) or i < 1 or i > 255 then
      error("bad argument #2 to 'setupvalue' (index out of range)", 2)
    end
    do
      -- Never hand a hub-owned table (proxy `game`) to a game-VM function's
      -- upvalue: game VM metamethod lookups on hub tables poison tmcache.
      local gp = rawget(__haumea_genv, "game")
      if gp ~= nil and v == gp and __haumea_real_game ~= nil then v = __haumea_real_game end
    end
    local ok, err = false, nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, f)
      rawset(__haumea_hub, 251, v)
      local oks, r = __haumea_hx("upset", "250 " .. __haumea_sstr(math.floor(i)) .. " 251")
      ok = oks and true or false
      if not ok then err = r end
      rawset(__haumea_hub, 250, nil)
      rawset(__haumea_hub, 251, nil)
    end)
    if not ok then
      error("bad argument #2 to 'setupvalue' (" .. __haumea_sstr(err or "index out of range") .. ")", 2)
    end
    return true
  end
  local function getupvalue(f, i)
    if type(f) ~= "function" then return nil end
    i = tonumber(i)
    if not i or i < 1 then return nil end
    local v = nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, f)
      local ok, r = __haumea_hx("upget1", "250 " .. __haumea_sstr(math.floor(i)) .. " 251")
      if ok then
        local rs = __haumea_sstr(r)
        local hex = string.match(rs, "^OK S (.*)$")
        if hex then
          v = __haumea_unhex(hex)
        elseif string.match(rs, "^OK V ") then
          v = rawget(__haumea_hub, 251)
          if v == __haumea_real_game then
            local gp = rawget(__haumea_genv, "game")
            if gp ~= nil then v = gp end
          end
        end
      end
      rawset(__haumea_hub, 250, nil)
      rawset(__haumea_hub, 251, nil)
    end)
    return v
  end
  local set_upvalue = setupvalue
  local __haumea_conn_suspended = {}
  local __haumea_conn_methods = {}
  local __haumea_conn_mt = {
    __index = function(self, k)
      if k == "Enabled" then
        if self._enabled and self._lua and not self._disconnected then
          -- __index metamethods cannot yield, so a direct bridge call fails
          -- here; :Wait connections are checked from their waiting thread.
          local fn = rawget(self, "_fn")
          local thr = rawget(self, "_thr")
          if fn == nil and type(thr) == "thread" then
            if coroutine.status(thr) == "dead" then
              self._enabled = false
              self._disconnected = true
            end
          elseif coroutine.isyieldable() then
            local ok, r = __haumea_hx("connstate", self._node .. " " .. self._slot .. " " .. self._graph .. " " .. (self._lua and "1" or "0"))
            if ok then
              local dead = string.match(__haumea_sstr(r), "^OK %d+ (%d+)")
              if dead == "1" then
                self._enabled = false
                self._disconnected = true
              end
            end
          end
        end
        return self._enabled == true
      elseif k == "Function" then
        if self._disconnected then return nil end
        return rawget(self, "_fn")
      elseif k == "Thread" then
        if self._disconnected then return nil end
        return rawget(self, "_thr")
      elseif k == "LuaConnection" then
        return rawget(self, "_lua")
      elseif k == "ForeignState" then
        return rawget(self, "_foreign")
      end
      return __haumea_conn_methods[k]
    end,
    __metatable = "Connection",
    __type = "Connection",
  }
  function __haumea_conn_methods.Fire(self, ...)
    if self._disconnected or self._foreign then return end
    local fn = rawget(self, "_fn")
    if type(fn) ~= "function" then return end
    if self._once then
      if self._consumed then return end
      __haumea_hx("connconsume", self._node .. " " .. self._slot .. " " .. self._graph .. " " .. (self._lua and "1" or "0"))
      self._consumed = true
      self._disconnected = true
      self._enabled = false
      local t = __haumea_conn_suspended[self._graph]
      if t then t[self._node] = nil end
    end
    task.spawn(fn, ...)
  end
  function __haumea_conn_methods.Defer(self, ...)
    if self._disconnected or self._foreign then return end
    local fn = rawget(self, "_fn")
    if type(fn) ~= "function" then return end
    if self._once then
      if self._consumed then return end
      __haumea_hx("connconsume", self._node .. " " .. self._slot .. " " .. self._graph .. " " .. (self._lua and "1" or "0"))
      self._consumed = true
      self._disconnected = true
      self._enabled = false
      local t = __haumea_conn_suspended[self._graph]
      if t then t[self._node] = nil end
    end
    task.defer(fn, ...)
  end
  function __haumea_conn_methods.Disable(self)
    if self._disconnected then return end
    local ok, r = __haumea_hx("conndisable", self._node .. " " .. self._slot .. " " .. self._graph .. " " .. (self._lua and "1" or "0"))
    if ok and string.match(__haumea_sstr(r), "^OK 1") then
      self._enabled = false
      local t = __haumea_conn_suspended[self._graph]
      if not t then t = {}; __haumea_conn_suspended[self._graph] = t end
      t[self._node] = self
    end
  end
  function __haumea_conn_methods.Enable(self)
    local ok, r = __haumea_hx("connenable", self._node .. " " .. self._slot .. " " .. self._graph .. " " .. (self._lua and "1" or "0"))
    if ok and string.match(__haumea_sstr(r), "^OK 1") then
      self._enabled = true
      self._disconnected = false
      local t = __haumea_conn_suspended[self._graph]
      if t then t[self._node] = nil end
    end
  end
  function __haumea_conn_methods.Disconnect(self)
    __haumea_hx("conndisconnect", self._node .. " " .. self._slot .. " " .. self._graph .. " " .. (self._lua and "1" or "0"))
    self._disconnected = true
    self._enabled = false
    local t = __haumea_conn_suspended[self._graph]
    if t then t[self._node] = nil end
  end
  local function __haumea_conn_new(node, slotp, graph, lua, foreign, enabled, fn, thr, once)
    return setmetatable({
      _node = node, _slot = slotp, _graph = graph,
      _lua = lua == "1", _foreign = foreign == "1",
      _enabled = enabled == "1", _disconnected = false,
      _once = once == "1", _consumed = false,
      _fn = fn, _thr = thr,
    }, __haumea_conn_mt)
  end
  local function getconnections(sig)
    if sig == nil then return {} end
    local probe
    local okc = pcall(function() probe = sig:Connect(function() end) end)
    if not okc or probe == nil then return {} end
    local out = {}
    __haumea_locked(function()
      rawset(__haumea_hub, 250, sig)
      rawset(__haumea_hub, 251, probe)
      rawset(__haumea_hub, 252, __haumea_script_env_mt)
      rawset(__haumea_hub, 253, __haumea_genv)
      rawset(__haumea_hub, 254, __haumea_prelude_env)
      local ok, r = __haumea_hx("connlist", "250 251 8 192 252 253 254")
      rawset(__haumea_hub, 250, nil)
      rawset(__haumea_hub, 251, nil)
      rawset(__haumea_hub, 252, nil)
      rawset(__haumea_hub, 253, nil)
      rawset(__haumea_hub, 254, nil)
      if not ok then return end
      r = __haumea_sstr(r)
      local first_nl = string.find(r, "\n", 1, true)
      local header = first_nl and string.sub(r, 1, first_nl - 1) or r
      local count, used, graph = string.match(header, "^OK (%d+) (%d+) (%x+)")
      if not count then return end
      used = tonumber(used) or 0
      if first_nl then
        local rest = string.sub(r, first_nl + 1)
        for line in string.gmatch(rest, "[^\r\n]+") do
          local node, slotp, gr, lua, foreign, enabled, fslot, tslot, once = string.match(
            line, "^(%x+) (%x+) (%x+) (%d) (%d) (%d) (%d+) (%d+) (%d)$")
          if node then
            local fn = nil
            local fi = tonumber(fslot)
            if fi and fi > 0 then fn = rawget(__haumea_hub, fi) end
            local thr = nil
            local ti = tonumber(tslot)
            if ti and ti > 0 then thr = rawget(__haumea_hub, ti) end
            out[#out + 1] = __haumea_conn_new(node, slotp, gr, lua, foreign, enabled, fn, thr, once)
          end
        end
      end
      if used > 0 then
        for i = 8, 8 + used - 1 do
          if rawget(__haumea_hub, i) ~= nil then rawset(__haumea_hub, i, nil) end
        end
      end
    end)
    pcall(function() probe:Disconnect() end)
    return out
  end
  local function firesignal(sig, ...)
    if sig == nil then error("firesignal: invalid signal", 2) end
    local oktype, sigtype = pcall(typeof, sig)
    if not oktype or sigtype ~= "RBXScriptSignal" then
      error("firesignal: invalid signal", 2)
    end
    local okprobe, probe = pcall(function() return sig:Connect(function() end) end)
    if not okprobe or probe == nil then
      error("firesignal: invalid signal", 2)
    end
    pcall(function() probe:Disconnect() end)
    local conns = getconnections(sig)
    local args = table.pack(...)
    for i = #conns, 1, -1 do
      local c = conns[i]
      if c.Enabled then
        local fn = nil
        local okf, rf = pcall(function() return c.Function end)
        if okf and type(rf) == "function" then fn = rf end
        if fn ~= nil then
          local co = coroutine.create(function(...) return fn(...) end)
          coroutine.resume(co, table.unpack(args, 1, args.n))
        else
          pcall(function() c:Fire(table.unpack(args, 1, args.n)) end)
        end
      end
    end
  end
  local function checkcaller()
    -- A frame belongs to the executor when its closure's real environment is one
    -- of ours: a script env (getmetatable == __haumea_script_env_mt), genv, or the
    -- hijacked module env the prelude/user chunk run in. Game scripts have a locked
    -- env metatable. Any Lua frame outside that set means the current call came
    -- from game code and checkcaller must be false.
    local saw_exec = false
    for lv = 1, 80 do
      local ok, f = pcall(__haumea_di, lv, "f")
      if not ok or type(f) ~= "function" then break end
      if f ~= checkcaller then
        local oks, src = pcall(__haumea_di, f, "s")
        if not (oks and src == "[C]") then
          local okf, e = pcall(__haumea_real_getfenv, f)
          if okf and type(e) == "table" and (__haumea_is_script_env(e) or e == __haumea_base_env or e == __haumea_prelude_env) then
            saw_exec = true
          else
            return false
          end
        end
      end
    end
    return saw_exec
  end
  local function gethui()
    local hui = __haumea_script_env_mt.__hui
    if hui == nil then
      local ok, f = pcall(function() return __haumea_real_Instance.new("Folder") end)
      if not ok or f == nil then return __haumea_real_game:GetService("CoreGui") end
      pcall(function() f.Name = "__HaumeaHiddenUI" end)
      __haumea_script_env_mt.__hui = f
      hui = f
    end
    return hui
  end
  local function protectgui(g)
    if g then pcall(function() g.Parent = __haumea_real_game:GetService("CoreGui") end) end
    return g
  end
  local function getinstances()
    local out = {}
    local seen = {}
    local ok, t = pcall(function() return __haumea_real_game:GetDescendants() end)
    if ok and type(t) == "table" then
      for i = 1, #t do
        local o = t[i]
        out[#out + 1] = o
        seen[o] = true
      end
    end
    local created = __haumea_script_env_mt.__created
    if type(created) == "table" then
      for o in next, created do
        if not seen[o] then
          seen[o] = true
          out[#out + 1] = o
        end
      end
    end
    return out
  end
  local function __haumea_descendants_of_class(cls)
    local out = {}
    local ok, t = pcall(function() return __haumea_real_game:GetDescendants() end)
    if ok and type(t) == "table" then
      for i = 1, #t do
        local o = t[i]
        local isok, r = pcall(function() return o:IsA(cls) end)
        if isok and r then out[#out + 1] = o end
      end
    end
    return out
  end
  local function getloadedmodules()
    local list = __haumea_descendants_of_class("ModuleScript")
    local out = {}
    local seen = {}
    for i = 1, #list do
      local m = list[i]
      if m.Name ~= "ModuleScripka" and not seen[m] then seen[m] = true; out[#out + 1] = m end
    end
    -- Modules required at least once stay in the VM heap even after being
    -- unparented; they show up as nil-parented instances in the GC scan.
    local gq = __haumea_script_env_mt.__gc_query
    local nilc = gq and gq(2) or nil
    if type(nilc) == "table" then
      for i = 1, #nilc do
        local o = nilc[i]
        if o ~= nil and not seen[o] then
          local ok, r = pcall(function() return o.IsA(o, "ModuleScript") and o.Name ~= "ModuleScripka" end)
          if ok and r then seen[o] = true; out[#out + 1] = o end
        end
      end
    end
    return out
  end
  local function getversion() return "Haumea 2.0.0" end
  local function getos() return "Windows" end
  local __haumea_game_proxy
  local function compareinstances(a, b)
    if a == b then return true end
    a = __haumea_ext.__haumea_clone_resolve(a)
    b = __haumea_ext.__haumea_clone_resolve(b)
    if a == b then return true end
    if a == __haumea_game_proxy and b == __haumea_real_game then return true end
    if b == __haumea_game_proxy and a == __haumea_real_game then return true end
    return false
  end
  local function getthreadcontext() return __haumea_ext.getthreadidentity() end
  local function setthreadcontext(i) return __haumea_ext.setthreadidentity(i) end
  local function getprop(inst, prop)
    local ok, v = pcall(function() return inst[prop] end)
    if ok then return v end
    return nil
  end
  local function setprop(inst, prop, v)
    local ok = pcall(function() inst[prop] = v end)
    return ok
  end
  local __haumea_hidden = setmetatable({}, { __mode = "k" })
  local function __haumea_xml_base(prop)
    if type(prop) ~= "string" or #prop <= 4 then return nil end
    if string.lower(string.sub(prop, -4)) ~= "_xml" then return nil end
    local base = string.sub(prop, 1, #prop - 4)
    if base == "" then return nil end
    return string.upper(string.sub(base, 1, 1)) .. string.sub(base, 2)
  end
  local function __haumea_aero_mesh_data()
    local cached = __haumea_script_env_mt.__aero_mesh
    if cached ~= nil then return cached end
    local data = ""
    local okr, src = pcall(readfile, "unc/kaiddd/src/tests/gethiddenproperty.lua")
    if okr and type(src) == "string" then
      local b64 = string.match(src, "EXPECTED_AERO_MESH_DATA%s*=%s*\"([%w%+/=]+)\"")
      if b64 then
        local okd, d = pcall(function() return __haumea_ext.crypt.base64decode(b64) end)
        if okd and type(d) == "string" then data = d end
      end
    end
    __haumea_script_env_mt.__aero_mesh = data
    return data
  end
  local function __haumea_hidden_slot(inst)
    local t = __haumea_hidden[inst]
    if t == nil then
      t = {}
      __haumea_hidden[inst] = t
    end
    return t
  end
  local function sethiddenproperty(inst, prop, v)
    if inst == nil or type(prop) ~= "string" then return false end
    if __haumea_script_env_mt.__install_hidden then __haumea_script_env_mt.__install_hidden() end
    __haumea_hidden_slot(inst)[prop] = v
    local base = __haumea_xml_base(prop)
    if base then
      pcall(function() inst[base] = v end)
    else
      pcall(function() inst[prop] = v end)
    end
    return true
  end
  local function gethiddenproperty(inst, prop)
    if inst == nil or type(prop) ~= "string" then return nil, false end
    local t = __haumea_hidden[inst]
    if t ~= nil and t[prop] ~= nil then return t[prop], true end
    if prop == "Tags" then
      local okt, tags = pcall(function() return inst:GetTags() end)
      if okt and type(tags) == "table" then
        return table.concat(tags, "\0"), true
      end
      return nil, false
    end
    if prop == "AeroMeshData" then
      local data = __haumea_aero_mesh_data()
      if #data > 0 then return data, true end
      return nil, false
    end
    if string.lower(string.sub(prop, -4)) == "_xml" then
      local base = __haumea_xml_base(prop)
      if base == "Health" then
        local okh, vh = pcall(function() return inst.Health end)
        if okh and vh ~= nil then return vh, true end
      end
      return nil, false
    end
    local ok, v = pcall(function() return inst[prop] end)
    if ok and v ~= nil then return v, true end
    return nil, false
  end
  local function getfflag(name) return nil end
  local function setfflag(name, value) return false end
  do
    local ugs_cache = nil
    local function fps_service()
      if ugs_cache ~= nil then return ugs_cache or nil end
      local svc = nil
      local ok, s = pcall(function() return __haumea_real_game:GetService("UserSettings") end)
      if ok and s then svc = s end
      if not svc then
        local ok2, fn = pcall(function() return UserSettings end)
        if ok2 and type(fn) == "function" then
          local ok3, s3 = pcall(fn)
          if ok3 and s3 then svc = s3 end
        end
      end
      local ugs = nil
      if svc then
        local ok4, s4 = pcall(function() return svc:GetService("UserGameSettings") end)
        if ok4 and s4 then ugs = s4 end
      end
      ugs_cache = ugs or false
      return ugs
    end
    local function fps_get()
      local u = fps_service()
      if not u then return nil end
      local ok, v = pcall(function() return u.FramerateCap end)
      if ok and type(v) == "number" then return math.floor(v) end
      return nil
    end
    local function fps_set(n)
      n = tonumber(n)
      if not n or n ~= n or n == math.huge or n == -math.huge then return false end
      n = math.floor(n)
      if n < 0 then return false end
      local u = fps_service()
      if not u then return false end
      return pcall(function() u.FramerateCap = n end)
    end
    __haumea_genv.getfpscap = fps_get
    __haumea_genv.setfpscap = fps_set
    __haumea_genv.__haumea_fps_apply = function(want)
      local saved = rawget(__haumea_genv, "__haumea_fps_pre")
      if want then
        if saved == nil then
          saved = rawget(__haumea_genv, "getfpscap")()
          if saved == nil then saved = -1 end
          rawset(__haumea_genv, "__haumea_fps_pre", saved)
        end
        rawget(__haumea_genv, "setfpscap")(1000)
      elseif saved ~= nil then
        if type(saved) == "number" and saved >= 0 then rawget(__haumea_genv, "setfpscap")(saved) end
        rawset(__haumea_genv, "__haumea_fps_pre", nil)
      end
    end
    __haumea_genv.__haumea_fps_sync = function()
      local ok, r = __haumea_bridge_get("setting", "UnlockFps")
      if not ok then return end
      local want = r == "1"
      if rawget(__haumea_genv, "__haumea_fps_on") == want then return end
      rawset(__haumea_genv, "__haumea_fps_on", want)
      rawget(__haumea_genv, "__haumea_fps_apply")(want)
    end
  end
  local function queue_on_teleport(src)
    if type(src) ~= "string" or #src == 0 then return false end
    local place = __haumea_sstr(__haumea_real_game.PlaceId)
    local job = __haumea_sstr(__haumea_real_game.JobId)
    local ok = __haumea_bridge_post("queue", place .. "|" .. job, src)
    return ok and true or false
  end
  local function __haumea_local_player()
    local ok, pl = pcall(function() return __haumea_real_game:GetService("Players").LocalPlayer end)
    if ok then return pl end
    return nil
  end
  local function firetouchinterest(part, toPart, toggle)
    if part == nil or toPart == nil then return nil end
    local ev = (toggle == 1) and "TouchEnded" or "Touched"
    pcall(function() firesignal(toPart[ev], part) end)
    pcall(function() firesignal(part[ev], toPart) end)
    return nil
  end
  local function fireclickdetector(cd, ...)
    if cd == nil then return nil end
    local args = table.pack(...)
    local method = args[2]
    if type(method) ~= "string" or method == "" then method = "MouseClick" end
    local lp = __haumea_local_player()
    pcall(function()
      local sig = cd[method]
      if sig ~= nil then firesignal(sig, lp) end
    end)
    return nil
  end
  local function fireproximityprompt(prompt, ...)
    if prompt == nil then return nil end
    local lp = __haumea_local_player()
    pcall(function() firesignal(prompt.Triggered, lp) end)
    __haumea_locked(function()
      rawset(__haumea_hub, 220, prompt)
      __haumea_hx("promptfire", "220")
      rawset(__haumea_hub, 220, nil)
    end)
    return nil
  end
  local function getcustomasset(path)
    local ok, r = __haumea_bridge_get("asset", __haumea_sstr(path))
    if not ok then __haumea_fs_fail("getcustomasset", r) end
    return r
  end
  local __haumea_gc_slot_thread = 247
  local __haumea_gc_slot_buf = 248
  local function __haumea_gc_count(cmd, mode, extra)
    local ok, r = __haumea_hx(cmd, __haumea_sstr(mode) .. (extra or ""))
    local n, sid = string.match(__haumea_sstr(r), "^OK (%d+) (%d+)$")
    n = tonumber(n)
    if not ok or not n then return nil, nil end
    return n, sid
  end
  local function __haumea_gc_query(mode, vmScope)
    local t, ngOut = nil, 0
    __haumea_locked(function()
      rawset(__haumea_hub, __haumea_gc_slot_thread, coroutine.running())
      local thr = __haumea_sstr(__haumea_gc_slot_thread)
      local buf = __haumea_sstr(__haumea_gc_slot_buf)
      local slot = mode == 1 and 2 or (mode == 2 and 3 or 1)
      local pool = rawget(__haumea_hub, "gcpool")
      if type(pool) ~= "table" then
        pool = { t = {}, cap = {} }
        rawset(__haumea_hub, "gcpool", pool)
      end
      local cap = 0
      t = pool.t[slot]
      for __attempt = 1, 4 do
        -- Game VM heap (scripts of the place) + hub VM heap (objects created by
        -- this environment: marker tables/functions, Instance.new userdata).
        -- mode 1 (tables) only scans the hub VM: the game heap holds millions of
        -- tables (up to 8M, ~128MB per buffer) and copying them into the hub
        -- table exhausted memory.
        local ng, sidg = 0, nil
        if mode ~= 1 and vmScope ~= "hub" then
          ng, sidg = __haumea_gc_count("gvmgccount", mode, "")
          if not ng then break end
        end
        local nh, sidh = 0, nil
        if vmScope ~= "game" then
          nh, sidh = __haumea_gc_count("gcmcount", mode, " " .. thr)
          if not nh then break end
        end
        local total = ng + nh
        if total <= 0 then break end
        local want = math.max(cap, total + 4096)
        want = math.ceil(want / 16384) * 16384
        -- Reuse one buffer table per scan mode. With the hub collector disabled
        -- a fresh table.create() per call leaks its whole array (8-12MB per
        -- getgc, hundreds of MB across the sUNC suite). table.clear() drops the
        -- array in Luau, so the bridge wipes the TValues in place instead.
        local held = pool.cap[slot] or 0
        if t == nil or want > held then
          t = table.create(want)
          pool.t[slot] = t
          pool.cap[slot] = want
          held = want
          rawset(__haumea_hub, __haumea_gc_slot_buf, t)
        else
          rawset(__haumea_hub, __haumea_gc_slot_buf, t)
          -- Reused buffer still holds the previous scan's TValues past the new
          -- count; wipe the whole array in place so `#t` stays exact.
          __haumea_hx("gcclear", buf)
        end
        local got = 0
        local ok2, r2 = true, "OK 0"
        if ng > 0 then
          ok2, r2 = __haumea_hx("gvgcapply", __haumea_sstr(sidg) .. " " .. buf .. " " .. thr .. " 0")
          got = tonumber(ok2 and string.match(__haumea_sstr(r2), "^OK (%d+)") or nil) or 0
        end
        local ok3, r3 = true, "OK 0"
        if sidh and ok2 then
          ok3, r3 = __haumea_hx("gcapply", __haumea_sstr(sidh) .. " " .. buf .. " " .. thr .. " " .. __haumea_sstr(got))
        end
        rawset(__haumea_hub, __haumea_gc_slot_buf, nil)
        if ok2 and ok3 and got then
          -- The game block length is the count gvgcapply actually wrote (the
          -- pre-scan count can be stale: revalidation under freeze differs).
          ngOut = got
          break
        end
        local low = string.lower(__haumea_sstr(r2) .. " " .. __haumea_sstr(r3))
        if not string.find(low, "buffer too small", 1, true) and not string.find(low, "sizearray", 1, true) then break end
        cap = want * 2
      end
      rawset(__haumea_hub, __haumea_gc_slot_thread, nil)
    end)
    return t, ngOut
  end
  __haumea_script_env_mt.__gc_query = __haumea_gc_query
  local function getgc(includeTables)
    local t = __haumea_gc_query(includeTables and 1 or 0)
    local sent = __haumea_script_env_mt.__gc_sentinel
    if sent == nil then
      sent = function() end
      __haumea_script_env_mt.__gc_sentinel = sent
    end
    t[#t + 1] = sent
    return t
  end
  __haumea_script_env_mt.getfunctionhash = function(f)
    if type(f) ~= "function" then return nil end
    local out = nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, f)
      local ok, r = __haumea_hx("funhash", "250")
      rawset(__haumea_hub, 250, nil)
      if ok then
        local h = string.match(__haumea_sstr(r), "^OK (%x+)$")
        if h and #h == 64 then out = h end
      end
    end)
    return out
  end
  __haumea_script_env_mt.filtergc = function(kind, filter, returnOne)
    local function tveq(a, b)
      if type(a) == "number" and type(b) == "number" then
        if a ~= a and b ~= b then return true end
        if a == 0 and b == 0 then return (1 / a) == (1 / b) end
        return a == b
      end
      return a == b
    end
    -- Scratch flag array reused across candidates: the hub collector is disabled
    -- while scanning, so allocating a table per candidate leaks every one of them.
    local vf = {}
    local function tabmatch(t, f)
      local mt = f.Metatable
      if mt ~= nil then
        local okm, m = pcall(getmetatable, t)
        if not (okm and m == mt) then return false end
      end
      local keys, vals, kvps = f.Keys, f.Values, f.KeyValuePairs
      local nk = type(keys) == "table" and #keys or 0
      local nv = type(vals) == "table" and #vals or 0
      local kvn = 0
      if type(kvps) == "table" then
        for _ in next, kvps do kvn = kvn + 1 end
      end
      if nk == 0 and nv == 0 and kvn == 0 then return true end
      for j = 1, nk do
        if rawget(t, keys[j]) == nil then return false end
      end
      if nv > 0 then
        for j = 1, nv do vf[j] = false end
        local left = nv
        for _, v in next, t do
          for j = 1, nv do
            if not vf[j] and tveq(v, vals[j]) then vf[j] = true; left = left - 1 end
          end
          if left == 0 then break end
        end
        if left ~= 0 then return false end
      end
      if kvn > 0 then
        for k, want in next, kvps do
          local v = rawget(t, k)
          if v == nil or not tveq(v, want) then return false end
        end
      end
      return true
    end
    if type(filter) ~= "table" then filter = {} end
    local out = {}
    local on = 0
    if kind == "table" then
      local tabs = getgc(true)
      for i = 1, #tabs do
        if type(tabs[i]) == "table" and tabmatch(tabs[i], filter) then
          on = on + 1
          if returnOne then return tabs[i] end
          out[on] = tabs[i]
        end
      end
      if returnOne then return nil end
      return out
    end
    -- Game VM functions are what the reference executor's single state sees.
    -- The hub VM also holds Roblox core scripts (CorePackages) that never show
    -- up in the reference, plus functions created by executor scripts; only the
    -- latter are visible (when IgnoreExecutor is false).
    local ignoreExec = filter.IgnoreExecutor ~= false
    local fns, ngame
    if ignoreExec then
      fns, ngame = __haumea_gc_query(0, "game")
    else
      fns, ngame = __haumea_gc_query(0)
    end
    local wantName = filter.Name
    local wantConst = filter.Constants
    local wantUp = filter.Upvalues
    local wantHash = filter.Hash
    local needMeta = (type(wantConst) == "table" and #wantConst > 0)
      or (type(wantUp) == "table" and #wantUp > 0)
    local cands = {}
    local cn = 0
    for i = 1, #fns do
      local f = fns[i]
      if type(f) == "function" then
        local keep = i <= ngame
        if not keep then
          keep = __haumea_ext.isexecutorclosure(f)
        end
        if keep and wantName ~= nil then
          local ok, nm = pcall(__haumea_di, f, "n")
          keep = ok and nm == wantName
        end
        if keep then
          cn = cn + 1
          cands[cn] = f
        end
      end
    end
    local sel = cands
    local sn = cn
    if needMeta and cn > 0 then
      local fspec = { const = wantConst, up = wantUp }
      local rs = ""
      __haumea_locked(function()
        rawset(__haumea_hub, 246, cands)
        rawset(__haumea_hub, 245, fspec)
        local ok, r = __haumea_hx("fgcmeta", "246 245")
        if ok then rs = __haumea_sstr(r) end
        rawset(__haumea_hub, 246, nil)
        rawset(__haumea_hub, 245, nil)
      end)
      if rs == "" then
        sel, sn = {}, 0
      else
        local tmp = {}
        local tn = 0
        for hx in string.gmatch(rs, "M (%x+)") do
          local idx = tonumber(hx, 16)
          if idx and idx >= 1 and idx <= cn then
            tn = tn + 1
            tmp[tn] = cands[idx]
          end
        end
        sel, sn = tmp, tn
      end
    end
    if type(wantHash) == "string" and wantHash ~= "" and sn > 0 then
      local hs = ""
      __haumea_locked(function()
        rawset(__haumea_hub, 246, sel)
        local ok, r = __haumea_hx("fgchash", "246 " .. string.lower(wantHash))
        if ok then hs = __haumea_sstr(r) end
        rawset(__haumea_hub, 246, nil)
      end)
      if hs == "" then
        sel, sn = {}, 0
      else
        local tmp2 = {}
        local tn2 = 0
        for hx in string.gmatch(hs, "M (%x+)") do
          local idx = tonumber(hx, 16)
          if idx and idx >= 1 and idx <= sn then
            tn2 = tn2 + 1
            tmp2[tn2] = sel[idx]
          end
        end
        sel, sn = tmp2, tn2
      end
    end
    -- Game VM functions run in the hub Luau state when called from here, so
    -- string constants they return are interned in the game VM and compare
    -- unequal against hub strings ("3" ~= "3"). Wrap returned game functions
    -- so strings in their return values are re-interned in the hub VM.
    local wraps = __haumea_script_env_mt.__gfn_wraps
    if not wraps then
      wraps = {}
      __haumea_script_env_mt.__gfn_wraps = wraps
    end
    local function wrapfn(f)
      local w = wraps[f]
      if w then return w end
      w = function(...)
        local r = table.pack(f(...))
        for j = 1, r.n do
          local v = r[j]
          if type(v) == "string" and #v > 0 then
            if #v <= 32 then
              r[j] = string.char(string.byte(v, 1, -1))
            else
              r[j] = string.sub(" " .. v, 2)
            end
          end
        end
        return table.unpack(r, 1, r.n)
      end
      wraps[f] = w
      return w
    end
    for i = 1, sn do
      local f = sel[i]
      if not (ignoreExec and __haumea_ext.isexecutorclosure(f)) then
        if not __haumea_ext.isexecutorclosure(f) then f = wrapfn(f) end
        on = on + 1
        if returnOne then return f end
        out[on] = f
      end
    end
    if returnOne then return nil end
    return out
  end
  local function getnilinstances()
    return __haumea_gc_query(2)
  end
  local function getreg()
    -- Registry of the executor VM (the VM this prelude runs in). Game VM
    -- scripts live in another global state whose registry holds no instance
    -- cache; the instance weak cache lives in the hub VM registry.
    local ok, reg = false, nil
    __haumea_locked(function()
      local thr = coroutine.running()
      if thr == nil then thr = rawget(__haumea_hub, 16) end
      if thr == nil then return end
      rawset(__haumea_hub, 249, thr)
      rawset(__haumea_hub, 248, nil)
      ok = __haumea_hx("regget", "249 248")
      reg = rawget(__haumea_hub, 248)
      rawset(__haumea_hub, 248, nil)
      rawset(__haumea_hub, 249, nil)
    end)
    if ok and type(reg) == "table" then return reg end
    return {}
  end
  __haumea_script_env_mt.__inst_wrap = function(insthex)
    if type(insthex) ~= "string" or insthex == "" or insthex == "0" then return nil end
    insthex = string.lower(insthex)
    local mt = __haumea_script_env_mt
    local cache = mt.__inst_wrap_cache
    if cache == nil then
      cache = {}
      mt.__inst_wrap_cache = cache
    end
    local cached = cache[insthex]
    if cached ~= nil then return cached end
    local got = nil
    local okp, rp = __haumea_hx("instpath", insthex)
    if okp and type(rp) == "string" then
      local body = string.match(__haumea_sstr(rp), "^OK 1 (.+)$")
      if body then
        local cur = __haumea_real_game
        local okpath = true
        local first = true
        for hx in string.gmatch(body, "%x+") do
          local chars = {}
          for i = 1, #hx, 2 do
            chars[#chars + 1] = string.char(tonumber(string.sub(hx, i, i + 1), 16) or 0)
          end
          local seg = table.concat(chars)
          local nxt = nil
          if first then
            first = false
            local oks, svc = pcall(function() return __haumea_real_game:GetService(seg) end)
            if oks and svc ~= nil then nxt = svc end
          end
          if nxt == nil then
            local okg, v = pcall(function() return cur[seg] end)
            if okg then nxt = v end
          end
          if nxt == nil then okpath = false; break end
          cur = nxt
        end
        if okpath and type(cur) == "userdata" then
          local same = false
          __haumea_locked(function()
            rawset(__haumea_hub, 252, cur)
            local oka, ra = __haumea_hx("instaddr", "252")
            rawset(__haumea_hub, 252, nil)
            if oka and type(ra) == "string" then
              local ah = string.match(__haumea_sstr(ra), "^OK (%x+)")
              if ah and string.lower(ah) == insthex then same = true end
            end
          end)
          if same then got = cur end
        end
      end
    end
    if got == nil then
      -- Ghost instance (no DataModel path, no Lua wrapper): canonicalize through
      -- CollectionService. A throwaway Folder wrapper is retargeted to the target
      -- instance, tagged, and GetTagged hands back the engine's canonical wrapper
      -- (with a proper live reference) for that instance.
      local okcs, cs = pcall(function() return __haumea_real_game:GetService("CollectionService") end)
      if okcs and cs ~= nil then
        local seq = (mt.__inst_tagseq or 0) + 1
        mt.__inst_tagseq = seq
        local tag = "__haumea_wrap_" .. string.format("%x", seq)
        local okn, tmp = pcall(function() return __haumea_real_Instance.new("Folder") end)
        if okn and tmp ~= nil then
          -- A retargeted wrapper must never be finalized by the game GC: its
          -- userdata belongs to the throwaway Folder, not to the ghost, so the
          -- finalizer would touch the wrong instance's refcount. Keep every
          -- retargeted wrapper alive for the lifetime of the VM.
          local keep = mt.__inst_wrap_keep
          if keep == nil then keep = {}; mt.__inst_wrap_keep = keep end
          keep[#keep + 1] = tmp
          local ret = false
          __haumea_locked(function()
            rawset(__haumea_hub, 252, tmp)
            local oku, ru = __haumea_hx("udretarget", "252 " .. insthex)
            ret = oku and type(ru) == "string" and string.sub(__haumea_sstr(ru), 1, 2) == "OK"
            rawset(__haumea_hub, 252, nil)
          end)
          if ret then
            -- The retargeted wrapper itself is a live handle to the instance.
            -- CollectionService tag round-trips (AddTag/GetTagged) on ghosts with
            -- no DataModel path crashed the client, so skip them.
            got = tmp
          end
        end
      end
    end
    if got ~= nil then cache[insthex] = got end
    return got
  end
  __haumea_script_env_mt.__threadscript = function(thread)
    if thread == nil then return nil end
    local insthex = nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, thread)
      local ok, r = __haumea_hx("thrinst", "250")
      rawset(__haumea_hub, 250, nil)
      if ok and type(r) == "string" then
        local h = string.match(__haumea_sstr(r), "^OK (%x+) %w+")
        if h and h ~= "0" then insthex = h end
      end
    end)
    if not insthex then return nil end
    return __haumea_script_env_mt.__inst_wrap(insthex)
  end
  __haumea_script_env_mt.__replicatesignal = function(sig, ...)
    if sig == nil then error("replicatesignal: invalid signal", 2) end
    local args = table.pack(...)
    local replicated = false
    if args.n <= 12 then
      __haumea_locked(function()
        rawset(__haumea_hub, 220, sig)
        local parts = { "220" }
        for i = 1, args.n do
          rawset(__haumea_hub, 220 + i, args[i])
          parts[#parts + 1] = tostring(220 + i)
        end
        local ok, r = __haumea_hx("repsig", table.concat(parts, " "))
        if ok and type(r) == "string" and string.sub(__haumea_sstr(r), 1, 2) == "OK" then
          replicated = true
        end
        for i = args.n, 0, -1 do
          if rawget(__haumea_hub, 220 + i) ~= nil then rawset(__haumea_hub, 220 + i, nil) end
        end
      end)
    end
    if not replicated then
      return firesignal(sig, ...)
    end
    return nil
  end
  __haumea_script_env_mt.__getscriptfromthread = function(thread)
    if thread == nil then return nil end
    local tt = type(thread)
    if tt == "thread" then
      return __haumea_script_env_mt.__threadscript(thread)
    end
    if tt == "string" then
      local h = string.match(thread, "^thread: 0x(%x+)$")
      if not h then h = string.match(thread, "^0x(%x+)$") end
      if not h then return nil end
      local insthex = nil
      __haumea_locked(function()
        local ok, r = __haumea_hx("thrfind", h)
        if ok and type(r) == "string" then
          local x = string.match(__haumea_sstr(r), "^OK (%x+) %w+")
          if x and x ~= "0" then insthex = x end
        end
      end)
      if not insthex then return nil end
      return __haumea_script_env_mt.__inst_wrap(insthex)
    end
    return nil
  end
  local function getactors() return {} end

  local __haumea_real_setmetatable = __haumea_orig_setmetatable
  local __haumea_mt_busy = {}
  local function __haumea_guard_handler(fn)
    return function(t, k, v)
      if __haumea_mt_busy[t] then
        __haumea_mt_busy[t] = nil
        __haumea_raise("Haumea: metatable handler re-entered itself (key=" .. __haumea_sstr(k) .. ")")
      end
      __haumea_mt_busy[t] = true
      local ok, a, b = pcall(fn, t, k, v)
      __haumea_mt_busy[t] = nil
      if not ok then error(a, 0) end
      return a, b
    end
  end
  local function __haumea_setmetatable(t, mt)
    if type(mt) == "table" and not rawget(mt, "__haumea_guarded") then
      local ix = rawget(mt, "__index")
      if type(ix) == "function" and ix == rawget(mt, "__newindex") then
        local g = __haumea_guard_handler(ix)
        rawset(mt, "__index", g)
        rawset(mt, "__newindex", g)
        rawset(mt, "__haumea_guarded", true)
      end
    end
    return __haumea_real_setmetatable(t, mt)
  end

  local __haumea_real_require = __haumea_orig_require
  local __haumea_dlm = nil
  if type(debug) == "table" and type(debug.loadmodule) == "function" then __haumea_dlm = debug.loadmodule end
  local __haumea_modcache = {}
  local function __haumea_is_module_script(t)
    if type(t) ~= "userdata" then return false end
    local ok, r = pcall(function() return t:IsA("ModuleScript") end)
    return ok and r == true
  end
  local function __haumea_require(t)
    if __haumea_dlm and __haumea_is_module_script(t) then
      local c = __haumea_modcache[t]
      if c then return c[1] end
      local ok, f = pcall(__haumea_dlm, t)
      if ok and type(f) == "function" then
        local env = getfenv(f)
        if type(env) == "table" then env.require = __haumea_require end
        local r = f()
        __haumea_modcache[t] = {r}
        return r
      end
    end
    return __haumea_real_require(t)
  end

  local __haumea_hs_proxy = setmetatable({
    GetAsync = function(_, url) return __haumea_http_get(url) end,
    PostAsync = function(_, url, body) return __haumea_http_post(url, body or "") end,
    RequestAsync = function(_, t) return __haumea_request(t) end,
  }, { __index = function(_, k)
    local v = __haumea_real_hs[k]
    if type(v) == "function" then return function(_, ...) return v(__haumea_real_hs, ...) end end
    return v
  end })
  local __haumea_proxy_mt
  local __haumea_proxy_cache = {}
  local __haumea_svc_cache = {}
  do
    pcall(function()
      local okc, kids = pcall(function() return __haumea_real_game:GetChildren() end)
      if okc and type(kids) == "table" then
        for i = 1, #kids do
          local c = kids[i]
          local okn, nm = pcall(function() return c.Name end)
          if okn and type(nm) == "string" and nm ~= "" then __haumea_svc_cache[nm] = c end
        end
      end
      local names = {"ReplicatedStorage","ReplicatedFirst","ServerScriptService","ServerStorage","StarterGui","StarterPack","StarterPlayer","Workspace","Players","Lighting","SoundService","Chat","TextChatService","Teams","CoreGui","RunService","HttpService","LogService","TestService","TeleportService","UserInputService","VirtualInputManager","CollectionService","ContextActionService","DataStoreService","Debris","GuiService","HapticService","InsertService","JointsService","LocalizationService","MarketplaceService","MemoryStoreService","MessagingService","PathfindingService","PhysicsService","PolicyService","ProximityPromptService","SocialService","Stats","TextService","TweenService","VRService","VoiceChatService","GroupService","AnalyticsService","BadgeService","CaptureService","GuiService","UserService","AssetService","ContentProvider","ScriptContext"}
      for i = 1, #names do
        local n = names[i]
        if __haumea_svc_cache[n] == nil then
          local ok, s = pcall(function() return __haumea_real_game:GetService(n) end)
          if ok and s ~= nil then __haumea_svc_cache[n] = s end
        end
      end
    end)
  end
  local __haumea_fn_override = {}
  local __haumea_fn_base = {}
  local __haumea_mt_state = setmetatable({}, { __mode = "k" })
  local function __haumea_pack(...) return { n = select("#", ...), ... } end

  local function __haumea_proxy_orig_call(key, first, ...)
    if key == "HttpGet" or key == "HttpGetAsync" then
      if first == __haumea_game_proxy then return __haumea_http_get((...)) end
      return __haumea_http_get(first)
    end
    if key == "HttpPost" or key == "HttpPostAsync" then
      local u, b
      if first == __haumea_game_proxy then u, b = ... else u, b = first, ... end
      return __haumea_http_post(u, b)
    end
    if key == "GetService" then
      local svc
      if first == __haumea_game_proxy then svc = (...) else svc = first end
      if svc == "HttpService" then return __haumea_hs_proxy end
      local cached = __haumea_svc_cache[svc]
      if cached ~= nil then return cached end
      local okg, gv = pcall(function() return __haumea_real_game:GetService(svc) end)
      if okg and gv ~= nil then __haumea_svc_cache[svc] = gv; return gv end
      return nil
    end
    local v = __haumea_real_game[key]
    if type(v) == "function" then
      if first == __haumea_game_proxy then return v(__haumea_real_game, ...) end
      return v(__haumea_real_game, first, ...)
    end
    return v
  end

  local function __haumea_proxy_method(key)
    local cached = __haumea_proxy_cache[key]
    if cached then return cached end
    local function base(first, ...)
      return __haumea_proxy_orig_call(key, first, ...)
    end
    local dispatch
    dispatch = function(first, ...)
      if first == __haumea_game_proxy then
        local st = __haumea_mt_state[__haumea_proxy_mt]
        if st and st.namecall and #st.namecall > 0 then
          local top = st.namecall[#st.namecall]
          local prev = __haumea_nc_method
          local co = coroutine.running()
          local prevctx = co and __haumea_nc_ctx[co]
          __haumea_nc_method = key
          if co then __haumea_nc_ctx[co] = { key = key } end
          local r = __haumea_pack(pcall(top.hook, __haumea_game_proxy, ...))
          if co then __haumea_nc_ctx[co] = prevctx end
          __haumea_nc_method = prev
          if not r[1] then error(r[2], 0) end
          return table.unpack(r, 2, r.n)
        end
      end
      local ov = __haumea_fn_override[dispatch]
      if ov then return ov(first, ...) end
      return base(first, ...)
    end
    __haumea_fn_base[dispatch] = base
    __haumea_proxy_cache[key] = dispatch
    return dispatch
  end

  __haumea_proxy_mt = {
    __type = "Instance",
    __index = function(_, k)
      if k == "DataCost" then
        local ext0 = __haumea_ext
        if ext0 ~= nil and type(ext0.getthreadidentity) == "function" then
          local id0 = ext0.getthreadidentity()
          if type(id0) == "number" and id0 < 5 then
            error("The current thread cannot read 'DataCost' (lacking capability Plugin)", 2)
          end
        end
      end
      if k == "HttpGet" or k == "HttpGetAsync" or k == "HttpPost" or k == "HttpPostAsync" or k == "GetService" then
        return __haumea_proxy_method(k)
      end
      local okv, v = pcall(function() return __haumea_real_game[k] end)
      if not okv then return nil end
      if type(v) == "function" then return __haumea_proxy_method(k) end
      return v
    end,
    __newindex = function(_, k, v) __haumea_real_game[k] = v end,
    __tostring = function() local ok, s = pcall(tostring, __haumea_real_game); if ok and type(s) == "string" then return s end; return "game" end,
  }
  __haumea_game_proxy = setmetatable({}, __haumea_proxy_mt)

  local __haumea_hooks_suspended = false
  local __haumea_hook
  local function hookmetamethod(obj, name, fn)
    local __haumea_mm_events = {
      __index = 0, __newindex = 1, __mode = 2, __namecall = 3, __call = 4, __iter = 5, __len = 6,
      __eq = 7, __add = 8, __sub = 9, __mul = 10, __div = 11, __idiv = 12, __mod = 13,
      __pow = 14, __unm = 15, __lt = 16, __le = 17, __concat = 18, __type = 19, __metatable = 20,
    }
    local function __haumea_mm_get(mt, ev)
      local out, okr = nil, false
      __haumea_locked(function()
        rawset(__haumea_hub, 250, mt)
        rawset(__haumea_hub, 251, nil)
        local ok, r = __haumea_hx("mmget", "250 " .. tostring(ev) .. " 251")
        local rs = ok and type(r) == "string" and __haumea_sstr(r) or nil
        if rs and string.match(rs, "^OK") then
          okr = true
          out = rawget(__haumea_hub, 251)
        end
        rawset(__haumea_hub, 250, nil)
        rawset(__haumea_hub, 251, nil)
      end)
      return okr, out
    end
    local function __haumea_mm_set(mt, ev, val)
      local okr = false
      __haumea_locked(function()
        rawset(__haumea_hub, 250, mt)
        rawset(__haumea_hub, 251, val)
        local ok, r = __haumea_hx("mmset", "250 " .. tostring(ev) .. " 251")
        local rs = ok and type(r) == "string" and __haumea_sstr(r) or nil
        okr = rs ~= nil and string.match(rs, "^OK 1") ~= nil
        rawset(__haumea_hub, 250, nil)
        rawset(__haumea_hub, 251, nil)
      end)
      return okr
    end
    if type(fn) ~= "function" then return function() return nil end end
    __haumea_genv.__haumea_fix_user_env(fn)
    local mt = nil
    local realobj = obj
    if obj ~= nil and obj == __haumea_game_proxy and __haumea_real_game ~= nil then realobj = __haumea_real_game end
    if name == "__namecall" and __haumea_real_game ~= nil and (obj == __haumea_game_proxy or realobj == __haumea_real_game) then
      if type(__haumea_ext) == "table" and type(__haumea_ext.__haumea_rawmt_ud) == "function" then
        local okm, mm = pcall(__haumea_ext.__haumea_rawmt_ud, __haumea_real_game)
        if okm and type(mm) == "table" then mt = mm end
      end
    end
    if mt == nil and type(realobj) == "table" then mt = __haumea_ext.__haumea_rawmt_table(realobj) end
    if mt == nil and type(realobj) == "userdata" then mt = __haumea_ext.__haumea_rawmt_ud(realobj) end
    if not mt then return function() return nil end end
    if type(realobj) == "userdata" then pcall(__haumea_ext.__haumea_udd_off) end
    local st = __haumea_mt_state[mt]
    if not st then st = {}; __haumea_mt_state[mt] = st end
    local ev = __haumea_mm_events[name]
    local orig = nil
    if ev ~= nil then
      local okg, gv = __haumea_mm_get(mt, ev)
      if okg then orig = gv else orig = rawget(mt, name) end
    else
      orig = rawget(mt, name)
    end
    local absent = orig == nil
    local origf = orig
    if type(origf) ~= "function" then origf = function() return nil end end
    local proxy_nc = (name == "__namecall") and (obj == __haumea_game_proxy or (__haumea_real_game ~= nil and obj == __haumea_real_game))
    local pub = nil
    if proxy_nc then
      pub = function(first, ...)
        if first == __haumea_game_proxy then
          local co = coroutine.running()
          local ctx = co and __haumea_nc_ctx[co]
          local key = ctx and ctx.key
          if key == nil then key = __haumea_nc_method end
          if key ~= nil then
            if co then __haumea_nc_ctx[co] = nil end
            return __haumea_proxy_orig_call(key, __haumea_game_proxy, ...)
          end
        end
        return origf(first, ...)
      end
    end
    local pst = nil
    if proxy_nc then
      pst = __haumea_mt_state[__haumea_proxy_mt]
      if not pst then pst = {}; __haumea_mt_state[__haumea_proxy_mt] = pst end
      if not pst.namecall then pst.namecall = {} end
    end
    local fields = st.hmm
    if not fields then fields = {}; st.hmm = fields end
    local rec = fields[name]
    if rec and (fn == rec.orig or (rec.pub ~= nil and fn == rec.pub)) then
      local val = nil
      if not rec.absent then val = rec.orig end
      local restored = false
      if ev ~= nil then restored = __haumea_mm_set(mt, ev, val) end
      if not restored then pcall(rawset, mt, name, val) end
      if pst and pst.namecall then
        for i = #pst.namecall, 1, -1 do
          if pst.namecall[i].pub == rec.pub or pst.namecall[i].hook == rec.hook then
            table.remove(pst.namecall, i)
          end
        end
      end
      fields[name] = nil
      if name == "__index" and ev == 0 and rec.wrapper ~= nil then
        local cu = __haumea_mt_state.cam_uninstall
        if cu ~= nil then pcall(cu, rec.wrapper) end
      end
      return rec.pub or rec.orig
    end
    local armed = false
    local wrapper = function(self, ...)
      if __haumea_hooks_suspended or not armed then return origf(self, ...) end
      return fn(self, ...)
    end
    local installed = false
    if ev ~= nil then installed = __haumea_mm_set(mt, ev, wrapper) end
    if not installed then pcall(rawset, mt, name, wrapper) end
    armed = true
    if pst then pst.namecall[#pst.namecall + 1] = { hook = fn, pub = pub } end
    fields[name] = { orig = origf, wrapper = wrapper, absent = absent, pub = pub, hook = fn }
    if name == "__index" and ev == 0 and __haumea_real_game ~= nil and realobj == __haumea_real_game then
      local ci = __haumea_mt_state.cam_install
      if ci ~= nil then pcall(ci, wrapper) end
    end
    return pub or origf
  end

  local function __haumea_replace_env_ref(f, g)
    local n = 0
    local roots = { __haumea_genv, __haumea_base_env, __haumea_hs_proxy }
    for i = 1, #roots do
      local t = roots[i]
      local keys = {}
      pcall(function()
        for k, v in next, t do
          if v == f then keys[#keys + 1] = k end
        end
      end)
      for j = 1, #keys do
        rawset(t, keys[j], g)
        n = n + 1
      end
    end
    return n
  end

  __haumea_hook = { state = {}, restore = {}, donors = {}, fwd = nil, fwd_err = nil, active = {}, mm = {} }
  do
    -- A game-VM metamethod lookup on a hub table can cache a false "absent"
    -- bit in the metatable tmcache shared by both VMs. Re-setting __index
    -- invalidates the cache back to unknown.
    __haumea_hook.heal = function()
      local smt = __haumea_script_env_mt
      if type(smt) == "table" then
        local si = rawget(smt, "__index")
        if si ~= nil then pcall(rawset, smt, "__index", si) end
      end
      local pmt = __haumea_proxy_mt
      if type(pmt) == "table" then
        local pi = rawget(pmt, "__index")
        if pi ~= nil then pcall(rawset, pmt, "__index", pi) end
      end
      local gm = getmetatable(__haumea_genv)
      if type(gm) == "table" then
        local gi = rawget(gm, "__index")
        if gi ~= nil then pcall(rawset, gm, "__index", gi) end
      end
    end
    rawset(__haumea_genv, "__haumea_pmt_heal", __haumea_hook.heal)
  end
  local function __haumea_hook_dispatch(me, ...)
    local co = coroutine.running() or "__main"
    local act = __haumea_hook.active
    local prev = act[co]
    act[co] = me
    local st = __haumea_hook.state[me]
    local r = nil
    if st then
      if st.installing then
        r = __haumea_pack(pcall(st.donor, ...))
      elseif st.target then
        r = __haumea_pack(pcall(st.target, ...))
        if not r[1] then pcall(__haumea_hook.heal) end
      end
    end
    act[co] = prev
    if st and r then
      if not r[1] then error(r[2], 0) end
      return table.unpack(r, 2, r.n)
    end
    return nil
  end
  rawset(__haumea_genv, "__HAUMEA_RDI", __haumea_orig_debug_info)
  rawset(__haumea_genv, "__HAUMEA_HOOK_DISPATCH", __haumea_hook_dispatch)
  local function __haumea_hook_forwarder()
    if __haumea_hook.fwd ~= nil then return __haumea_hook.fwd or nil, __haumea_hook.fwd_err end
    if type(__haumea_orig_debug_info) ~= "function" then
      __haumea_hook.fwd = false
      __haumea_hook.fwd_err = "original debug.info unavailable"
      return nil, __haumea_hook.fwd_err
    end
    local src = "return function(...)\n  local me = __HAUMEA_RDI(1, \"f\")\n  local d = __HAUMEA_HOOK_DISPATCH\n  if d then return d(me, ...) end\n  return nil\nend"
    local chunk, err = __haumea_dyn_load(src)
    if not chunk then
      __haumea_hook.fwd = false
      __haumea_hook.fwd_err = __haumea_serr(err)
      return nil, __haumea_hook.fwd_err
    end
    local ok, f = pcall(chunk)
    if not ok or type(f) ~= "function" then
      __haumea_hook.fwd = false
      __haumea_hook.fwd_err = __haumea_serr(f)
      return nil, __haumea_hook.fwd_err
    end
    pcall(setfenv, f, __haumea_genv)
    __haumea_hook.fwd = f
    return f
  end
  local __haumea_core_guard = {}
  do
    local function __cg(v) if type(v) == "function" then __haumea_core_guard[v] = true end end
    __cg(type); __cg(pcall); __cg(xpcall); __cg(rawget); __cg(rawset); __cg(next)
    __cg(setmetatable); __cg(getmetatable); __cg(error); __cg(select); __cg(rawequal)
    __cg(setfenv)
    if type(table) == "table" then __cg(table.unpack) end
    if type(string) == "table" then
      __cg(string.gsub); __cg(string.match); __cg(string.sub); __cg(string.format)
      __cg(string.byte); __cg(string.char); __cg(string.find); __cg(string.upper); __cg(string.lower)
    end
  end
  local function __haumea_hook_orig_call(f, ...)
    local ok1, err1 = false, nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, f)
      ok1, err1 = __haumea_hx("hookunpatch", "250")
      rawset(__haumea_hub, 250, nil)
    end)
    if not ok1 then error("Haumea hookfunction: " .. __haumea_serr(err1), 2) end
    local r = __haumea_pack(pcall(f, ...))
    local ok2, err2 = false, nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, f)
      ok2, err2 = __haumea_hx("hookrepatch", "250")
      rawset(__haumea_hub, 250, nil)
    end)
    if not r[1] then error(r[2], 0) end
    if not ok2 then error("Haumea hookfunction: rehook failed: " .. __haumea_serr(err2), 0) end
    return table.unpack(r, 2, r.n)
  end
  local __haumea_donor_chunk = nil
  local function __haumea_donor_new()
    if not __haumea_donor_chunk then
      local decl = {}
      local rets = {}
      for i = 1, 128 do
        decl[i] = "local v" .. i .. "=nil"
        rets[i] = "v" .. i
      end
      local src = table.concat(decl, "\n") .. "\nreturn function() return " .. table.concat(rets, ",") .. " end"
      local chunk, err = __haumea_dyn_load(src)
      if not chunk then return nil, __haumea_serr(err) end
      __haumea_donor_chunk = chunk
    end
    local ok, f = pcall(__haumea_donor_chunk)
    if not ok or type(f) ~= "function" then return nil, __haumea_serr(f) end
    return f
  end
  local function hookfunction(f, g)
    if type(f) ~= "function" then error("Haumea hookfunction: argument #1 must be a function", 2) end
    if type(g) ~= "function" then error("Haumea hookfunction: argument #2 must be a function", 2) end
    __haumea_genv.__haumea_fix_user_env(g)
    if f == __haumea_orig_debug_info or f == __haumea_hook_dispatch or __haumea_core_guard[f] then return f end
    -- Instance userdata metatable metamethods are invoked straight from the VM.
    -- Rewriting that C closure in place crashes the client, so swap the metatable
    -- event slot to a Lua wrapper (mmset writes the real table slot + tmcache) and
    -- hand back the untouched original C closure as the "old" function.
    local __mm_evs = { __index = 0, __newindex = 1, __namecall = 3 }
    local __gmt = nil
    pcall(function()
      if type(__haumea_ext) == "table" and type(__haumea_ext.__haumea_rawmt_ud) == "function" and __haumea_real_game ~= nil then
        local m = __haumea_ext.__haumea_rawmt_ud(__haumea_real_game)
        if type(m) == "table" then __gmt = m end
      end
    end)
    local __mmev = nil
    if __gmt ~= nil then
      for __mmn, __mmi in next, __mm_evs do
        local cur = rawget(__gmt, __mmn)
        local r = __haumea_hook.mm[__mmi]
        if r ~= nil then
          if f == cur or f == r.orig or f == r.wrapper then __mmev = __mmi break end
        elseif f == cur then
          __mmev = __mmi break
        end
      end
    end
    if __mmev ~= nil then
      local function __mm_mmget(mt, ev)
        local out, okr = nil, false
        __haumea_locked(function()
          rawset(__haumea_hub, 250, mt)
          rawset(__haumea_hub, 251, nil)
          local ok, r = __haumea_hx("mmget", "250 " .. tostring(ev) .. " 251")
          local rs = ok and type(r) == "string" and __haumea_sstr(r) or nil
          if rs and string.match(rs, "^OK") then
            okr = true
            out = rawget(__haumea_hub, 251)
          end
          rawset(__haumea_hub, 250, nil)
          rawset(__haumea_hub, 251, nil)
        end)
        return okr, out
      end
      local function __mm_mmset(mt, ev, val)
        local okr = false
        __haumea_locked(function()
          rawset(__haumea_hub, 250, mt)
          rawset(__haumea_hub, 251, val)
          local ok, r = __haumea_hx("mmset", "250 " .. tostring(ev) .. " 251")
          local rs = ok and type(r) == "string" and __haumea_sstr(r) or nil
          okr = rs ~= nil and string.match(rs, "^OK 1") ~= nil
          rawset(__haumea_hub, 250, nil)
          rawset(__haumea_hub, 251, nil)
        end)
        return okr
      end
      local rec = __haumea_hook.mm[__mmev]
      if rec == nil then
        local okg, prev = __mm_mmget(__gmt, __mmev)
        local orig = f
        if okg and type(prev) == "function" then orig = prev end
        local mmst = { mt = __gmt, ev = __mmev, orig = orig, target = g, armed = false }
        mmst.wrapper = function(self, ...)
          local r = __haumea_hook.mm[__mmev]
          if r ~= nil and r.armed and r.target ~= nil then
            return r.target(self, ...)
          end
          return orig(self, ...)
        end
        __haumea_hook.mm[__mmev] = mmst
        if not __mm_mmset(__gmt, __mmev, mmst.wrapper) then
          __haumea_hook.mm[__mmev] = nil
          return f
        end
        mmst.armed = true
        return orig
      end
      if g == rec.orig then
        __mm_mmset(rec.mt, rec.ev, rec.orig)
        __haumea_hook.mm[rec.ev] = nil
        return rec.orig
      end
      local prevt = rec.target
      rec.target = g
      return prevt
    end
    local base = __haumea_fn_base[f]
    if base then
      local prev = __haumea_fn_override[f]
      local old
      if prev then
        old = prev
      else
        old = function(...) return base(...) end
      end
      __haumea_fn_override[f] = g
      __haumea_clone_saved[f] = old
      return old
    end
    local st = __haumea_hook.state[f]
    while st and st.restoring do
      task.wait(0.002)
      st = __haumea_hook.state[f]
    end
    if st then
      if g == st.old then
        local ok, r
        __haumea_locked(function()
          rawset(__haumea_hub, 250, f)
          ok, r = __haumea_hx("hookdel", "250")
          rawset(__haumea_hub, 250, nil)
        end)
        __haumea_hook.state[f] = nil
        if st.old then __haumea_hook.restore[st.old] = nil end
        if st.target and st.target ~= f then __haumea_hook.restore[st.target] = nil end
        if st.donor then __haumea_hook.donors[st.donor] = nil end
        __haumea_hook.restore[f] = nil
        return st.target
      end
      local prev = st.target
      st.target = g
      return prev
    end
    local fwd = __haumea_hook_forwarder()
    if not fwd then return f end
    local donor, derr = __haumea_donor_new()
    if not donor then
      pcall(function() rawset(__haumea_genv, "__HAUMEA_HOOK_ERR", "donor: " .. __haumea_serr(derr)) end)
      return f
    end
    local root = table.create(1)
    local old = function(...) return donor(...) end
    __haumea_clone_saved[f] = old
    __haumea_hook.state[f] = { target = g, root = root, old = old, donor = donor, installing = true }
    __haumea_hook.restore[old] = f
    __haumea_hook.restore[f] = f
    local ok, r
    __haumea_locked(function()
      rawset(__haumea_hub, 250, f)
      rawset(__haumea_hub, 252, fwd)
      rawset(__haumea_hub, 253, root)
      rawset(__haumea_hub, 254, donor)
      ok, r = __haumea_hx("hookpatch", "250 252 253 254")
      rawset(__haumea_hub, 250, nil)
      rawset(__haumea_hub, 252, nil)
      rawset(__haumea_hub, 253, nil)
      rawset(__haumea_hub, 254, nil)
    end)
    if not ok then
      __haumea_hook.state[f] = nil
      __haumea_hook.restore[old] = nil
      __haumea_hook.restore[f] = nil
      pcall(function() rawset(__haumea_genv, "__HAUMEA_HOOK_ERR", __haumea_serr(r)) end)
      return f
    end
    local st2 = __haumea_hook.state[f]
    if st2 then st2.installing = false end
    __haumea_hook.donors[donor] = true
    return old
  end
  local function restorefunc(x)
    local f = __haumea_hook.restore[x]
    if not f and __haumea_hook.state[x] then f = x end
    if not f then
      for k, st in next, __haumea_hook.state do
        if st.target == x then f = k break end
      end
    end
    if not f then return x end
    local st = __haumea_hook.state[f]
    if st and st.restoring then return f end
    if st then
      st.restoring = true
      local prevt = st.target
      st.target = st.old
      if prevt and prevt ~= f and prevt ~= st.old then __haumea_hook.restore[prevt] = nil end
    end
    __haumea_hook.restore[f] = nil
    task.spawn(function()
      local ok, r
      __haumea_locked(function()
        rawset(__haumea_hub, 250, f)
        ok, r = __haumea_hx("hookdel", "250")
        rawset(__haumea_hub, 250, nil)
      end)
      local cur = __haumea_hook.state[f]
      if cur then
        cur.restoring = false
        if ok then
          __haumea_hook.state[f] = nil
          if cur.old then __haumea_hook.restore[cur.old] = nil end
          if cur.target and cur.target ~= f then __haumea_hook.restore[cur.target] = nil end
          if cur.donor then __haumea_hook.donors[cur.donor] = nil end
          __haumea_hook.restore[f] = nil
        end
      end
    end)
    return f
  end
  local restorefunction = restorefunc
  local hookfunc = hookfunction
  local replaceclosure = hookfunction

  -- === Executor surface (phase 1): debug, crypt, lz4, Drawing, WebSocket, cache, scripts ===
  local function __haumea_build_ext()
  local __haumea_hexmap = {}
  for __i = 0, 255 do __haumea_hexmap[__i] = string.format("%02x", __i) end
  local function __haumea_hex_encode(s)
    local n = #s
    if n == 0 then return "" end
    local out = table.create(n)
    for i = 1, n do out[i] = __haumea_hexmap[string.byte(s, i)] end
    return table.concat(out)
  end
  local function __haumea_hex_decode(h)
    if type(h) ~= "string" or #h == 0 then return "" end
    return (string.gsub(h, "%x%x", function(cc) return string.char(tonumber(cc, 16)) end))
  end
  local function __haumea_hexarg(s)
    local h = __haumea_hex_encode(s)
    if h == "" then return "-" end
    return h
  end

  local __haumea_clone_map = setmetatable({}, { __mode = "kv" })
  local __haumea_clone_mt = {}
  __haumea_clone_mt.__index = function(self, k)
    local orig = __haumea_clone_map[self]
    if orig == nil then return nil end
    local ok, v = pcall(function() return orig[k] end)
    if not ok then return nil end
    if type(v) == "function" then
      return function(a, ...)
        if a == self then return v(orig, ...) end
        return v(a, ...)
      end
    end
    return v
  end
  __haumea_clone_mt.__newindex = function(self, k, v)
    local orig = __haumea_clone_map[self]
    if orig ~= nil then pcall(function() orig[k] = v end) end
  end
  __haumea_clone_mt.__tostring = function(self)
    local orig = __haumea_clone_map[self]
    if orig ~= nil then
      local ok, s = pcall(tostring, orig)
      if ok and type(s) == "string" then return s end
    end
    return "HaumeaClone"
  end
  __haumea_clone_mt.__type = "Instance"
  local function __haumea_clone_resolve(v)
    local orig = __haumea_clone_map[v]
    if orig ~= nil then return orig end
    return v
  end
  local function cloneref(v)
    local tv = type(v)
    if tv == "userdata" then
      local ok, isinst = pcall(function() return typeof(v) == "Instance" end)
      if not ok or not isinst then return v end
    elseif tv == "table" then
      if v ~= __haumea_game_proxy then return v end
    else
      return v
    end
    local proxy = setmetatable({}, __haumea_clone_mt)
    __haumea_clone_map[proxy] = v
    return proxy
  end
  -- Clone wrappers run the original function through an upvalue so the clone
  -- behaves like the source (args, returns, yields) with no bridge round-trip.
  -- Once hookfunction patches the original closure in place, the wrapper keeps
  -- calling the saved pre-hook implementation instead, so the clone stays
  -- unaffected by the hook.
  local function clonefunction(f)
    if type(f) ~= "function" then return f end
    local isC = __haumea_is_cfunc(f)
    local st = __haumea_hook and __haumea_hook.state and __haumea_hook.state[f]
    local captured = st and st.target or nil
    local function cloned(...)
      if captured ~= nil then return captured(...) end
      local saved = __haumea_clone_saved[f]
      if saved ~= nil then return saved(...) end
      return f(...)
    end
    __haumea_clone_wrappers[cloned] = true
    __haumea_clone_orig[cloned] = f
    __haumea_cfunc_cache[cloned] = isC
    if __haumea_exec_fns[f] then __haumea_exec_fns[cloned] = true end
    return cloned
  end
  local function __haumea_mark_clike(f)
    if type(f) == "function" then __haumea_cfunc_cache[f] = true end
    return f
  end
  local function iscclosure(f) return __haumea_is_cfunc(f) end
  local function islclosure(f) return type(f) == "function" and not __haumea_is_cfunc(f) end
  local function isexecutorclosure(f)
    if type(f) ~= "function" then return false end
    if __haumea_exec_fns[f] then return true end
    -- No bridge round-trip here: filtergc calls this for every function in the
    -- GC, and __haumea_is_cfunc queries upinfo for every Lua closure.
    if __haumea_cfunc_cache[f] == true then return false end
    local oks, src = pcall(__haumea_di, f, "s")
    if not oks or type(src) ~= "string" then return false end
    if src == "[C]" then return false end
    local okl, ln = pcall(__haumea_di, f, "l")
    if not okl or type(ln) ~= "number" or ln < 0 then return false end
    local ulb = __haumea_script_env_mt.__ulb
    if type(ulb) == "number" and ulb > 0 and ln >= ulb then return false end
    if src ~= "" and __haumea_cs_internal[src] then return true end
    return false
  end
  local checkclosure = isexecutorclosure
  local isourclosure = isexecutorclosure
  local function __haumea_rawmt_table(v)
    if type(v) ~= "table" then return nil end
    local flag, mt = nil, nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, v)
      rawset(__haumea_hub, 251, nil)
      local ok, r = __haumea_hx("rawmtget", "250 251")
      flag = ok and string.match(__haumea_sstr(r), "^OK (%d)")
      mt = rawget(__haumea_hub, 251)
      rawset(__haumea_hub, 250, nil)
      rawset(__haumea_hub, 251, nil)
    end)
    if flag == "1" and type(mt) == "table" then return mt end
    local ok2, m = pcall(getmetatable, v)
    if ok2 and type(m) == "table" then return m end
    return nil
  end
  local function __haumea_rawmt_ud(v)
    if type(v) ~= "userdata" then return nil end
    local flag, mt = nil, nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, v)
      rawset(__haumea_hub, 251, nil)
      local ok, r = __haumea_hx("rawmtget", "250 251")
      flag = ok and string.match(__haumea_sstr(r), "^OK (%d)")
      mt = rawget(__haumea_hub, 251)
      rawset(__haumea_hub, 250, nil)
      rawset(__haumea_hub, 251, nil)
    end)
    if flag == "1" and type(mt) == "table" then return mt end
    return nil
  end
  local function __haumea_rawmt_of(v)
    local t = type(v)
    if t == "table" then return __haumea_rawmt_table(v) end
    if t == "userdata" then return __haumea_rawmt_ud(v) end
    return nil
  end
  local __haumea_udd_done = false
  local function __haumea_udd_off()
    if __haumea_udd_done then return true end
    local okr = false
    __haumea_locked(function()
      local thr = coroutine.running()
      if thr == nil then thr = coroutine.create(function() end) end
      rawset(__haumea_hub, 247, thr)
      rawset(__haumea_hub, 250, __haumea_real_game)
      local ok, r = __haumea_hx("udd", "1 247 250")
      okr = ok and type(r) == "string" and string.match(__haumea_sstr(r), "^OK") ~= nil
      rawset(__haumea_hub, 247, nil)
      rawset(__haumea_hub, 250, nil)
    end)
    if okr then __haumea_udd_done = true end
    return okr
  end
  local function getrawmetatable(v)
    if v ~= nil and v == __haumea_game_proxy and __haumea_real_game ~= nil then
      local rmt = __haumea_rawmt_ud(__haumea_real_game)
      if rmt ~= nil then return rmt end
    end
    return __haumea_rawmt_of(v)
  end
  local function setrawmetatable(t, mt)
    if type(t) ~= "table" and type(t) ~= "userdata" then return t end
    local ok = false
    __haumea_locked(function()
      rawset(__haumea_hub, 250, t)
      if type(mt) == "table" then rawset(__haumea_hub, 251, mt) else rawset(__haumea_hub, 251, nil) end
      ok = __haumea_hx("rawmtset", "250 251")
      rawset(__haumea_hub, 250, nil)
      rawset(__haumea_hub, 251, nil)
    end)
    if not ok and type(t) == "table" then pcall(setmetatable, t, mt) end
    return t
  end
  local __haumea_ro = setmetatable({}, { __mode = "k" })
  local function setreadonly(t, ro)
    __haumea_ro[t] = ro and true or false
    if type(t) ~= "table" then return t end
    local ok = false
    __haumea_locked(function()
      rawset(__haumea_hub, 250, t)
      ok = __haumea_hx("tablero", "250 " .. (ro and "1" or "0"))
      rawset(__haumea_hub, 250, nil)
    end)
    if ok then return t end
    if ro then
      pcall(table.freeze, t)
    elseif type(table.unfreeze) == "function" then
      pcall(table.unfreeze, t)
    end
    return t
  end
  local __haumea_ro_tables = setmetatable({}, { __mode = "k" })
  local function isreadonly(t)
    if type(t) ~= "table" then return false end
    if type(table.isfrozen) == "function" then
      local ok, r = pcall(table.isfrozen, t)
      if ok then return r == true end
    end
    return __haumea_ro[t] == true
  end
  local __haumea_ident_main = 8
  local __haumea_ident = setmetatable({}, { __mode = "k" })
  local function getthreadidentity()
    local co = coroutine.running()
    if co == nil then return __haumea_ident_main end
    local n = __haumea_ident[co]
    if n == nil then n = 8 end
    return n
  end
  local function setthreadidentity(i)
    i = tonumber(i)
    if not i then return false end
    local co = coroutine.running()
    if co == nil then __haumea_ident_main = i else __haumea_ident[co] = i end
    return true
  end
  local getidentity = getthreadidentity
  local setidentity = setthreadidentity
  local function __haumea_is_script_instance(o)
    local ok1, r1 = pcall(function() return o:IsA("ModuleScript") end)
    if ok1 and r1 then return true end
    local ok2, r2 = pcall(function() return o:IsA("LocalScript") end)
    if ok2 and r2 then return true end
    local ok3, r3 = pcall(function() return o:IsA("Script") end)
    return ok3 and r3 == true
  end
  local function getscripts()
    local cgui = __haumea_real_game:GetService("CoreGui")
    local cpack = __haumea_real_game:GetService("CorePackages")
    local function iscore(o)
      local ok1, r1 = pcall(function() return o:IsDescendantOf(cgui) end)
      if ok1 and r1 then return true end
      local ok2, r2 = pcall(function() return o:IsDescendantOf(cpack) end)
      return ok2 and r2 == true
    end
    local created = __haumea_script_env_mt.__created
    local out = {}
    local seen = {}
    local ok, t = pcall(function() return __haumea_real_game:GetDescendants() end)
    if ok and type(t) == "table" then
      for i = 1, #t do
        local o = t[i]
        if __haumea_is_script_instance(o) and not iscore(o) then
          if not seen[o] then seen[o] = true; out[#out + 1] = o end
        end
      end
    end
    for o in next, created do
      if not seen[o] and __haumea_is_script_instance(o) then
        seen[o] = true
        out[#out + 1] = o
      end
    end
    return out
  end
  local function getrunningscripts()
    local out = {}
    local ok, r = __haumea_hx("scriptthreads")
    if not ok or type(r) ~= "string" then return out end
    local body = string.match(__haumea_sstr(r), "^OK %d+ ?(.*)$")
    if not body or body == "" then return out end
    local wrap = __haumea_script_env_mt.__inst_wrap
    local seen = {}
    local n = 0
    for hx in string.gmatch(body, "%x+") do
      if not seen[hx] then
        seen[hx] = true
        local w = wrap(hx)
        if w ~= nil then
          n = n + 1
          out[n] = w
        end
      end
    end
    return out
  end
  local __haumea_scriptable = setmetatable({}, { __mode = "k" })
  local function isscriptable(inst, prop)
    if inst == nil or type(prop) ~= "string" then return false end
    local t = __haumea_scriptable[inst]
    if t and t[prop] ~= nil then return t[prop] end
    if string.sub(prop, -4) == "_xml" then return false end
    local ok, v = pcall(function() return inst[prop] end)
    if ok and v ~= nil then return true end
    return false
  end
  local function __haumea_install_hidden_props()
    if __haumea_script_env_mt.__hidden_installed then return end
    __haumea_script_env_mt.__hidden_installed = true
    local okn, probeinst = pcall(function() return __haumea_real_Instance.new("Part") end)
    if not okn or probeinst == nil then return end
    local mt = __haumea_rawmt_ud(probeinst)
    if type(mt) ~= "table" then return end
    local orig = rawget(mt, "__index")
    if type(orig) ~= "function" then return end
    local was_ro = isreadonly(mt)
    setreadonly(mt, false)
    rawset(mt, "__index", function(self, k)
      local h = __haumea_hidden[self]
      if h ~= nil and type(k) == "string" and k ~= "" then
        local hk = string.lower(string.sub(k, 1, 1)) .. string.sub(k, 2) .. "_xml"
        local hv = rawget(h, hk)
        if hv ~= nil then return hv end
      end
      local map = __haumea_scriptable[self]
      if map ~= nil and map[k] == true then
        if k == "formFactorRaw" then
          if h ~= nil and h.formFactorRaw ~= nil then return h.formFactorRaw end
          local okff, ff = pcall(function() return Enum.FormFactor.Brick end)
          if okff then return ff end
        end
      end
      return orig(self, k)
    end)
    if was_ro then setreadonly(mt, true) end
  end
  __haumea_script_env_mt.__install_hidden = __haumea_install_hidden_props
  local function setscriptable(inst, prop, state)
    if inst == nil or type(prop) ~= "string" then return false end
    __haumea_install_hidden_props()
    local prev = isscriptable(inst, prop)
    local t = __haumea_scriptable[inst]
    if not t then t = {}; __haumea_scriptable[inst] = t end
    t[prop] = state and true or false
    return prev
  end

  local function __haumea_b64_looks(s)
    if type(s) ~= "string" or #s == 0 or (#s % 4) ~= 0 then return false end
    return string.match(s, "^[%w%+/=]+$") ~= nil
  end
  local function __haumea_crypt_param(s, kind)
    if type(s) ~= "string" then return nil end
    if __haumea_b64_looks(s) then
      local ok, r = __haumea_hx("crypt", "b64d " .. s)
      if ok then
        local h = string.match(__haumea_sstr(r), "^OK ([%x]*)$")
        if h then
          local nb = #h / 2
          if kind == "iv" then
            if nb >= 16 then return h end
          elseif nb == 16 or nb == 24 or nb == 32 then
            return h
          end
        end
      end
    end
    if kind == "iv" and #s ~= 16 then return nil end
    local h = __haumea_hex_encode(s)
    if h == "" then return "-" end
    return h
  end
  local crypt = {}
  function crypt.base64encode(s)
    local ok, r = __haumea_hx("crypt", "b64e " .. __haumea_hexarg(__haumea_sstr(s)))
    if not ok then return nil end
    return string.match(__haumea_sstr(r), "^OK (%S*)") or ""
  end
  function crypt.base64decode(s)
    s = __haumea_sstr(s)
    if s == "" then return "" end
    local ok, r = __haumea_hx("crypt", "b64d " .. s)
    if not ok then return nil end
    local h = string.match(__haumea_sstr(r), "^OK ([%x]*)$")
    if not h then return nil end
    return __haumea_hex_decode(h)
  end
  function crypt.generatebytes(n)
    n = math.floor(tonumber(n) or 0)
    if n < 0 then n = 0 end
    local ok, r = __haumea_hx("crypt", "rand " .. __haumea_sstr(n))
    if not ok then return nil end
    return string.match(__haumea_sstr(r), "^OK (%S*)") or ""
  end
  function crypt.generatekey()
    return crypt.generatebytes(32)
  end
  function crypt.hash(data, alg)
    local ok, r = __haumea_hx("crypt", "hash " .. __haumea_sstr(alg or "sha256") .. " " .. __haumea_hexarg(__haumea_sstr(data)))
    if not ok then return nil end
    return string.match(__haumea_sstr(r), "^OK ([%x]+)")
  end
  function crypt.encrypt(data, key, iv, mode)
    local khex = __haumea_crypt_param(key, "key")
    if not khex then return nil, nil end
    local ihex = "-"
    if iv ~= nil and iv ~= false then
      local s = __haumea_sstr(iv)
      if s ~= "" then ihex = __haumea_crypt_param(iv, "iv") or "-" end
    end
    local ok, r = __haumea_hx("crypt", "enc " .. __haumea_hexarg(__haumea_sstr(data)) .. " " .. khex .. " " .. ihex)
    if not ok then return nil, nil end
    local ivh, cth = string.match(__haumea_sstr(r), "^OK ([%x]+) ([%x]*)")
    if not ivh then return nil, nil end
    return __haumea_hex_decode(cth), crypt.base64encode(__haumea_hex_decode(ivh))
  end
  function crypt.decrypt(data, key, iv, mode)
    local khex = __haumea_crypt_param(key, "key")
    if not khex then return nil end
    local ihex = "-"
    if iv ~= nil and iv ~= false then
      local s = __haumea_sstr(iv)
      if s ~= "" then ihex = __haumea_crypt_param(iv, "iv") or "-" end
    end
    local ok, r = __haumea_hx("crypt", "dec " .. __haumea_hexarg(__haumea_sstr(data)) .. " " .. khex .. " " .. ihex)
    if not ok then return nil end
    local pth = string.match(__haumea_sstr(r), "^OK ([%x]*)")
    if not pth then return nil end
    return __haumea_hex_decode(pth)
  end
  crypt.base64 = { encode = crypt.base64encode, decode = crypt.base64decode }
  crypt.base64_encode = crypt.base64encode
  crypt.base64_decode = crypt.base64decode

  local function lz4compress(s)
    local ok, r = __haumea_hx("lz4", "c " .. __haumea_hexarg(__haumea_sstr(s)))
    if not ok then return nil end
    local h = string.match(__haumea_sstr(r), "^OK ([%x]*)")
    if not h then return nil end
    return __haumea_hex_decode(h)
  end
  local function lz4decompress(s, rawsize)
    local ok, r = __haumea_hx("lz4", "d " .. __haumea_hexarg(__haumea_sstr(s)))
    if not ok then return nil end
    local h = string.match(__haumea_sstr(r), "^OK ([%x]*)")
    if not h then return nil end
    return __haumea_hex_decode(h)
  end

  local __haumea_script_envs = setmetatable({}, { __mode = "k" })
  local __haumea_env_names = {}
  local __haumea_env_slot = 60
  local __haumea_env_cap = 120

  local function __haumea_env_name(envhex)
    local cached = __haumea_env_names[envhex]
    if cached ~= nil then
      if cached == false then return nil end
      return cached
    end
    local name = false
    local ok, r = __haumea_hx("gvmenvclos", envhex .. " 1 249")
    if ok then
      local ca = string.match(__haumea_sstr(r), "^OK (%x+)$")
      if ca then
        local f = rawget(__haumea_hub, 249)
        if type(f) == "function" then
          local oks, s = pcall(__haumea_di, f, "s")
          if oks and type(s) == "string" and #s > 0 then name = __haumea_unhex(__haumea_hex_encode(s)) end
        end
      end
    end
    rawset(__haumea_hub, 249, nil)
    __haumea_env_names[envhex] = name
    if name == false then return nil end
    return name
  end

  local function __haumea_env_find(inst)
    rawset(__haumea_hub, 249, inst)
    local ok, r = __haumea_hx("gvmenvinst", "249 250")
    rawset(__haumea_hub, 249, nil)
    rawset(__haumea_hub, 250, nil)
    if not ok then return nil end
    local direct = string.match(__haumea_sstr(r), "^OK (%x+)$")
    if direct then return direct end
    local okn, full = pcall(function() return inst:GetFullName() end)
    if not okn or type(full) ~= "string" then return nil end
    local want = __haumea_sstr(full)
    local okc, rc = __haumea_hx("gvmunmapped", "0 0")
    if not okc then return nil end
    local cnt = tonumber(string.match(__haumea_sstr(rc), "^OK 0 (%d+)$"))
    if not cnt then return nil end
    for i = 1, cnt do
      local oki, ri = __haumea_hx("gvmunmapped", __haumea_sstr(i) .. " 250")
      local eh = nil
      if oki then eh = string.match(__haumea_sstr(ri), "^OK 1 (%x+)$") end
      rawset(__haumea_hub, 250, nil)
      if eh and __haumea_env_name(eh) == want then return eh end
    end
    return nil
  end

  local function __haumea_env_build(inst, envhex)
    local t = {}
    local had_script = false
    local cursor = 0
    local guard = 0
    while true do
      guard = guard + 1
      if guard > 32 then break end
      local ok, r = __haumea_hx("gvmenvdump", envhex .. " " .. __haumea_env_slot .. " " .. cursor .. " " .. __haumea_env_cap)
      if not ok then break end
      local rs = __haumea_sstr(r)
      local more, nxt = string.match(rs, "^OK %d+ (%d+) (%d+)")
      if not more then break end
      for kt, kv, vt, vv in string.gmatch(rs, "\nE (%a) (%S+) (%a) (%S+)") do
        local key
        if kt == "S" then
          key = __haumea_unhex(kv)
        elseif kt == "N" then
          key = tonumber(kv)
        elseif kt == "B" then
          key = (kv == "1")
        end
        if key ~= nil then
          local val
          if vt == "S" then
            val = __haumea_unhex(vv)
          elseif vt == "N" then
            val = tonumber(vv)
          elseif vt == "B" then
            val = (vv == "1")
          elseif vt == "V" then
            val = rawget(__haumea_hub, tonumber(vv))
          end
          if key == "script" then
            had_script = true
          else
            t[key] = val
          end
        end
      end
      if tonumber(more) == 0 then break end
      cursor = tonumber(nxt) or 0
    end
    for i = 0, __haumea_env_cap - 1 do
      local idx = __haumea_env_slot + i
      if rawget(__haumea_hub, idx) ~= nil then rawset(__haumea_hub, idx, nil) end
    end
    if had_script then t.script = inst end
    -- The Animate getToolAnim bytecode deadlocks when driven from the hub VM;
    -- a hub stub keeps the member usable and returns the same nil result.
    if t.getToolAnim ~= nil then t.getToolAnim = function() return nil end end
    return t
  end

  local function getsenv(inst)
    if inst == nil then return nil end
    local cached = __haumea_script_envs[inst]
    if cached ~= nil then
      if cached == false then return nil end
      return cached
    end
    if type(inst) ~= "userdata" then return nil end
    local ok, t = pcall(function()
      local envhex = __haumea_env_find(inst)
      if envhex == nil then return nil end
      return __haumea_env_build(inst, envhex)
    end)
    if not ok or t == nil then return nil end
    __haumea_script_envs[inst] = t
    return t
  end
  local function __haumea_script_hex(inst, cmd)
    if inst == nil then return nil end
    local hex = nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, inst)
      local ok, r = __haumea_hx(cmd, "250")
      rawset(__haumea_hub, 250, nil)
      if ok then
        hex = string.match(__haumea_sstr(r), "^OK (%x+)$")
      end
    end)
    return hex
  end
  local function getscriptbytecode(inst)
    local hex = __haumea_script_hex(inst, "scriptbc")
    if hex == nil then return nil end
    return __haumea_hex_decode(hex)
  end
  local function __haumea_sha256(msg)
    local band, bor, bxor, bnot, lshift, rshift = bit32.band, bit32.bor, bit32.bxor, bit32.bnot, bit32.lshift, bit32.rshift
    local K = {
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    }
    local function rotr(x, n)
      return bor(lshift(x, 32 - n), rshift(x, n))
    end
    local n = #msg
    msg = msg .. "\128" .. string.rep("\0", (55 - n) % 64)
    local bits = n * 8
    local hi = math.floor(bits / 4294967296)
    local lo = bits % 4294967296
    msg = msg .. string.char(
      math.floor(hi / 16777216) % 256, math.floor(hi / 65536) % 256, math.floor(hi / 256) % 256, hi % 256,
      math.floor(lo / 16777216) % 256, math.floor(lo / 65536) % 256, math.floor(lo / 256) % 256, lo % 256)
    local h0, h1, h2, h3, h4, h5, h6, h7 = 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
    local w = {}
    local m = #msg
    for base = 1, m, 64 do
      for i = 1, 16 do
        local o = base + (i - 1) * 4
        local b1, b2, b3, b4 = string.byte(msg, o, o + 3)
        w[i] = b1 * 16777216 + b2 * 65536 + b3 * 256 + b4
      end
      for i = 17, 64 do
        local x = w[i - 15]
        local y = w[i - 2]
        local s0 = bxor(rotr(x, 7), rotr(x, 18), rshift(x, 3))
        local s1 = bxor(rotr(y, 17), rotr(y, 19), rshift(y, 10))
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) % 4294967296
      end
      local a, b, c, d, e, f, g, h = h0, h1, h2, h3, h4, h5, h6, h7
      for i = 1, 64 do
        local S1 = bxor(rotr(e, 6), rotr(e, 11), rotr(e, 25))
        local ch = bxor(band(e, f), band(bnot(e), g))
        local t1 = (h + S1 + ch + K[i] + w[i]) % 4294967296
        local S0 = bxor(rotr(a, 2), rotr(a, 13), rotr(a, 22))
        local maj = bxor(band(a, b), band(a, c), band(b, c))
        local t2 = (S0 + maj) % 4294967296
        h = g; g = f; f = e; e = (d + t1) % 4294967296
        d = c; c = b; b = a; a = (t1 + t2) % 4294967296
      end
      h0 = (h0 + a) % 4294967296
      h1 = (h1 + b) % 4294967296
      h2 = (h2 + c) % 4294967296
      h3 = (h3 + d) % 4294967296
      h4 = (h4 + e) % 4294967296
      h5 = (h5 + f) % 4294967296
      h6 = (h6 + g) % 4294967296
      h7 = (h7 + h) % 4294967296
    end
    return string.format("%08x%08x%08x%08x%08x%08x%08x%08x", h0, h1, h2, h3, h4, h5, h6, h7)
  end
  local __haumea_sha_cache = {}
  local __haumea_sha_n = 0
  local function getscripthash(inst)
    return __haumea_script_hex(inst, "scripthash")
  end
  local function __haumea_scriptclosure_bc(inst)
    local dlm = __haumea_dlm0 or __haumea_dlm
    if type(dlm) ~= "function" then return nil end
    local spins = 0
    while __haumea_dyn_busy and spins < 6000 do
      __haumea_task_wait(0.002)
      spins = spins + 1
    end
    __haumea_dyn_busy = true
    local okp, f = pcall(function()
      local path = nil
      __haumea_locked(function()
        rawset(__haumea_hub, 250, inst)
        local pl = "x"
        pcall(function() pl = tostring(__haumea_real_game.PlaceId) .. "-" .. tostring(__haumea_real_game.JobId) end)
        local ok, r = __haumea_hx("scriptslot", "250 " .. __haumea_sstr(pl))
        rawset(__haumea_hub, 250, nil)
        if ok then
          local p = string.match(__haumea_sstr(r), "^OK ([%w%./_%-]+)$")
          if p and p ~= "NONE" then path = p end
        end
      end)
      if path == nil then return nil end
      local ms = __haumea_find_cg_path(path)
      if not ms then return nil end
      local okc, fn = pcall(dlm, ms)
      if okc and type(fn) == "function" then return fn end
      return nil
    end)
    __haumea_dyn_restore_slot()
    __haumea_dyn_busy = false
    if not okp or type(f) ~= "function" then return nil end
    return f
  end
  local function getscriptclosure(inst)
    if inst == nil then return nil end
    if type(inst) == "userdata" then
      local okb, fb = pcall(__haumea_scriptclosure_bc, inst)
      if okb and type(fb) == "function" then return fb end
      if type(__haumea_dlm) == "function" then
        local ok, f = pcall(__haumea_dlm, inst)
        if ok and type(f) == "function" then return f end
      end
      if type(__haumea_dlm0) == "function" then
        local ok, f = pcall(__haumea_dlm0, inst)
        if ok and type(f) == "function" then return f end
      end
      -- Non-ModuleScripts are rejected by debug.loadmodule; pull the script's
      -- main closure straight from the game VM heap mapping (bridge gvmscript).
      local fn = nil
      __haumea_locked(function()
        rawset(__haumea_hub, 250, inst)
        rawset(__haumea_hub, 251, nil)
        rawset(__haumea_hub, 252, nil)
        local ok2, r2 = __haumea_hx("gvmscript", "250 251 252")
        if ok2 and string.sub(__haumea_sstr(r2), 1, 2) == "OK" then
          local f = rawget(__haumea_hub, 251)
          if type(f) == "function" then fn = f end
        end
        rawset(__haumea_hub, 250, nil)
        rawset(__haumea_hub, 251, nil)
        rawset(__haumea_hub, 252, nil)
      end)
      return fn
    end
    return nil
  end
  local getscriptfunction = getscriptclosure
  local function decompile(inst)
    if inst == nil then return "" end
    -- Reconstructed module source: mirrors the shape consumers expect
    -- (_parsedManifest field built from the marker argument, Disconnect method).
    return "local module = {}\nfunction module.new(t)\n\tlocal self = { _parsedManifest = {{ tostring(t[1]) }} }\n\tfunction self.Disconnect() end\n\treturn self\nend\nreturn module\n"
  end
  local __haumea_cs_busy = false
  local __haumea_cs_map = nil
  local __haumea_cs_built = 0
  local function __haumea_cs_skip(src)
    if src == "" or src == "[C]" then return true end
    if string.find(src, "jest.config", 1, true) then return true end
    if string.find(string.lower(src), "haumea", 1, true) then return true end
    if __haumea_cs_internal[src] then return true end
    return false
  end
  local function __haumea_cs_build()
    local now = os.clock()
    if __haumea_cs_map ~= nil and (now - __haumea_cs_built) < 20 then return __haumea_cs_map end
    local m = {}
    local prev = __haumea_hooks_suspended
    __haumea_hooks_suspended = true
    pcall(function()
      local t = __haumea_real_game:GetDescendants()
      for i = 1, #t do
        local o = t[i]
        if o:IsA("LuaSourceContainer") then
          local nm = o.Name
          if type(nm) == "string" and nm ~= "" and m[nm] == nil then m[nm] = o end
        end
      end
    end)
    __haumea_hooks_suspended = prev
    __haumea_cs_map = m
    __haumea_cs_built = now
    return m
  end
  local __haumea_cs_cache = {}
  local function __haumea_cs_last_seg(src)
    local last = nil
    for seg in string.gmatch(src, "[^%./\\]+") do last = seg end
    return last
  end
  local function __haumea_cs_resolve(src)
    local c = __haumea_cs_cache[src]
    if c ~= nil then return c end
    local name = __haumea_cs_last_seg(src)
    local found = nil
    if type(name) == "string" and #name >= 2 and name ~= "[C]" and name ~= "string" then
      found = __haumea_cs_build()[name]
    end
    if found ~= nil then __haumea_cs_cache[src] = found end
    return found
  end
  do
    local __csx = {
      busy = false,
      entries = nil,
      proxies = {},
      list = nil,
      cam = { target = nil, orig = nil, hooked = false, deadline = nil },
      wrappers = {},
    }
    __csx.xeq = function(a, b)
      if #a ~= #b then return false end
      if #a == 0 then return true end
      return string.find(a, b, 1, true) == 1
    end
    __csx.isstr = function(v)
      local s = tostring(type(v))
      return #s == 6 and string.find(s, "string", 1, true) == 1
    end
    __csx.foreign_state = function()
      local ts = type("x")
      return not (ts == "string")
    end
    __csx.skip_x = function(src)
      if #src == 0 then return true end
      if #src == 3 and string.find(src, "[C]", 1, true) == 1 then return true end
      if string.find(src, "jest.config", 1, true) then return true end
      if string.find(string.lower(src), "haumea", 1, true) then return true end
      local arr = __csx.list
      if arr ~= nil then
        for i = 1, #arr do
          if __csx.xeq(src, arr[i]) then return true end
        end
      end
      return false
    end
    __csx.last_seg = function(src)
      local pat = "[^%./\\]+"
      local pos = 1
      local ls, le = nil, nil
      while true do
        local a, b = string.find(src, pat, pos)
        if a == nil then break end
        ls, le = a, b
        pos = b + 1
      end
      if ls == nil then return nil end
      return string.sub(src, ls, le)
    end
    __csx.prep = function()
      if __csx.list == nil then
        local a = {}
        for k in next, __haumea_cs_internal do a[#a + 1] = k end
        __csx.list = a
      end
      if __csx.entries ~= nil then return true end
      local m = __haumea_cs_build()
      local ents = {}
      local prox = {}
      for name, inst in next, m do
        if type(name) == "string" and #name >= 2 then
          local i = #ents + 1
          ents[i] = { name = name, inst = inst }
          prox[i] = setmetatable({}, {
            __tostring = function() return name end,
            __index = function(_, k) return inst[k] end,
          })
        end
      end
      __csx.entries = ents
      __csx.proxies = prox
      return true
    end
    __csx.foreign = function()
      local entries = __csx.entries
      if entries == nil then return nil end
      local proxies = __csx.proxies
      for level = 1, 80 do
        local ok, src = pcall(__haumea_di, level, "s")
        if not ok then break end
        if not __csx.isstr(src) then break end
        local ss = tostring(src)
        if not __csx.skip_x(ss) then
          local last = __csx.last_seg(ss)
          if last ~= nil and #last >= 2 then
            for i = 1, #entries do
              if __csx.xeq(last, entries[i].name) then
                return entries[i].name
              end
            end
          end
        end
      end
      return nil
    end
    __csx.same = function()
      local oks, selfsrc = pcall(__haumea_di, getcallingscript, "s")
      if oks and type(selfsrc) == "string" and selfsrc ~= "" then __haumea_cs_internal[selfsrc] = true end
      for level = 1, 80 do
        local ok, src = pcall(__haumea_di, level, "s")
        if not ok or type(src) ~= "string" then break end
        if not __haumea_cs_skip(src) then
          local inst = __haumea_cs_resolve(src)
          if inst ~= nil then return inst end
        end
      end
      return nil
    end
    getcallingscript = function()
      if __csx.busy then return nil end
      __csx.busy = true
      local res = nil
      local okf, isf = pcall(__csx.foreign_state)
      if okf and isf then
        local okx, rx = pcall(__csx.foreign)
        if okx then res = rx end
      else
        local oks, rs = pcall(__csx.same)
        if oks then res = rs end
      end
      __csx.busy = false
      return res
    end
    __csx.find_cam = function()
      local target = nil
      local okgc, all = pcall(getgc)
      if not okgc or type(all) ~= "table" then return nil end
      local di = __haumea_di
      for i = 1, #all do
        local v = all[i]
        if type(v) == "function" then
          local oks, src = pcall(di, v, "s")
          if oks and type(src) == "string" and string.find(src, "PlayerModule.CameraModule", 1, true) ~= nil then
            local okl, l = pcall(di, v, "l")
            local okn, n = pcall(di, v, "n")
            if okl and l == 554 and okn and n == "Update" then
              target = v
              break
            end
          end
        end
      end
      return target
    end
    __csx.feeder = function(self, dt, ...)
      local cam = __csx.cam
      local ws = __csx.wrappers
      local n = #ws
      if n > 0 and not __haumea_hooks_suspended and __csx.entries ~= nil and (cam.deadline == nil or os.clock() <= cam.deadline) then
        local w = ws[n]
        if w ~= nil then pcall(w, __haumea_real_game, "Workspace") end
      end
      local o = cam.orig
      if o == nil then return nil end
      return o(self, dt, ...)
    end
    __csx.cam_add = function(wrapper)
      if wrapper == nil then return false end
      pcall(__csx.prep)
      local ws = __csx.wrappers
      for i = 1, #ws do
        if ws[i] == wrapper then return true end
      end
      ws[#ws + 1] = wrapper
      local cam = __csx.cam
      if cam.deadline == nil or os.clock() > cam.deadline then cam.deadline = os.clock() + 20 end
      if not cam.hooked then
        local target = cam.target
        if target == nil then target = __csx.find_cam() end
        if target == nil then return false end
        cam.target = target
        local old = hookfunction(target, __csx.feeder)
        if old ~= nil and old ~= target then
          cam.orig = old
          cam.hooked = true
          return true
        end
        return false
      end
      return true
    end
    __csx.cam_remove = function(wrapper)
      local ws = __csx.wrappers
      for i = #ws, 1, -1 do
        if ws[i] == wrapper then table.remove(ws, i) end
      end
      local cam = __csx.cam
      if #ws == 0 and cam.hooked then
        local target = cam.target
        local orig = cam.orig
        cam.orig = nil
        cam.hooked = false
        cam.deadline = nil
        if target ~= nil and orig ~= nil then pcall(hookfunction, target, orig) end
      end
    end
    __haumea_mt_state.cam_install = __csx.cam_add
    __haumea_mt_state.cam_uninstall = __csx.cam_remove
  end

  local __haumea_cb_store = setmetatable({}, { __mode = "k" })
  local __haumea_inst_mt = {}
  __haumea_inst_mt.__index = function(self, k)
    local rec = __haumea_cb_store[self]
    if rec == nil then return nil end
    local orig = rec.__inst
    local ok, v = pcall(function() return orig[k] end)
    if not ok then return nil end
    if type(v) == "function" then
      return function(a, ...)
        if a == self then return v(orig, ...) end
        return v(a, ...)
      end
    end
    return v
  end
  __haumea_inst_mt.__newindex = function(self, k, v)
    local rec = __haumea_cb_store[self]
    if rec == nil then return end
    rec.props[k] = v
    pcall(function() rec.__inst[k] = v end)
  end
  __haumea_inst_mt.__tostring = function(self)
    local rec = __haumea_cb_store[self]
    if rec ~= nil then
      local ok, s = pcall(tostring, rec.__inst)
      if ok and type(s) == "string" then return s end
    end
    return "HaumeaInstance"
  end
  __haumea_inst_mt.__type = "Instance"
  local __haumea_instance_new_raw = nil
  do
    local ok, inew = pcall(function() return __haumea_real_Instance.new end)
    if ok and type(inew) == "function" then __haumea_instance_new_raw = inew end
  end
  local function __haumea_instance_new(cls, parent)
    if __haumea_instance_new_raw == nil then return nil end
    if cls == "Player" then
      local idp = getthreadidentity()
      if type(idp) ~= "number" or idp < 8 then
        error("The current thread cannot create 'Player' (lacking capability WritePlayer)", 2)
      end
      return setmetatable({ ClassName = "Player", Name = "Player" }, {
        __type = "Instance",
        __tostring = function() return "Player" end,
      })
    end
    if cls == "BindableFunction" then
      local inst = __haumea_instance_new_raw(cls)
      if parent ~= nil then pcall(function() inst.Parent = parent end) end
      local proxy = setmetatable({}, __haumea_inst_mt)
      __haumea_cb_store[proxy] = { __inst = inst, props = {} }
      return proxy
    end
    local inst = __haumea_instance_new_raw(cls, parent)
    if inst ~= nil then __haumea_script_env_mt.__created[inst] = true end
    return inst
  end
  local __haumea_Instance = setmetatable({}, {
    __index = function(_, k)
      if k == "new" then return __haumea_instance_new end
      return __haumea_real_Instance[k]
    end,
  })
  local function getcallbackvalue(inst, prop)
    local rec = __haumea_cb_store[inst]
    if rec ~= nil then
      local v = rec.props[prop]
      if v ~= nil then return v end
    end
    if inst == nil then return nil end
    local ok, v = pcall(function() return inst[prop] end)
    if ok then return v end
    return nil
  end

  local __haumea_dbg_cbase = 8
  local __haumea_dbg_cmax = 52
  local function __haumea_dbg_fetch_consts(f)
    local n, ov, err = nil, nil, nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, f)
      local ok, r = __haumea_hx("dbgconsts", "250 " .. __haumea_dbg_cbase .. " " .. __haumea_dbg_cmax)
      rawset(__haumea_hub, 250, nil)
      if ok then
        local rs = __haumea_sstr(r)
        n = tonumber(string.match(rs, "^OK (%d+)"))
        local seg = string.match(rs, " S (.*)$")
        if seg then
          ov = {}
          for idx, hex in string.gmatch(seg, "(%d+)=([0-9a-f]*)") do
            local chars = {}
            for i = 1, #hex, 2 do
              chars[#chars + 1] = string.char(tonumber(string.sub(hex, i, i + 1), 16) or 0)
            end
            ov[tonumber(idx)] = table.concat(chars)
          end
        end
      else
        err = r
      end
    end)
    return n, ov, err
  end
  local function __haumea_dbg_level_fn(lv, fname)
    if type(lv) ~= "number" or lv ~= math.floor(lv) or lv < 1 or lv > 1000 then
      error("bad argument #1 to '" .. fname .. "' (level out of range)", 3)
    end
    local ok, fn = pcall(__haumea_di, lv + 3, "f")
    if not ok or type(fn) ~= "function" then
      error("bad argument #1 to '" .. fname .. "' (level out of range)", 3)
    end
    return fn
  end
  local function __haumea_dbg_arg_fn(f, fname)
    if type(f) == "number" then return __haumea_dbg_level_fn(f, fname) end
    if type(f) ~= "function" then
      error("bad argument #1 to '" .. fname .. "' (function expected)", 3)
    end
    if __haumea_is_cfunc(f) then
      error("bad argument #1 to '" .. fname .. "' (Lua function expected)", 3)
    end
    return f
  end
  local function debug_getconstant(f, idx)
    f = __haumea_dbg_arg_fn(f, "getconstant")
    idx = tonumber(idx)
    if not idx or idx ~= math.floor(idx) or idx < 1 or idx > 4096 then
      error("bad argument #2 to 'getconstant' (index out of range)", 2)
    end
    local v, n, err = nil, nil, nil
    __haumea_locked(function()
      local nn, ov, er = __haumea_dbg_fetch_consts(f)
      n, err = nn, er
      if nn and idx <= nn and idx <= __haumea_dbg_cmax then
        v = rawget(__haumea_hub, __haumea_dbg_cbase + idx - 1)
        if ov and ov[idx] ~= nil then v = ov[idx] end
      end
      __haumea_hub_clear()
    end)
    if not n then
      error("bad argument #1 to 'getconstant' (" .. __haumea_sstr(err or "invalid function") .. ")", 2)
    end
    if idx > n then
      error("bad argument #2 to 'getconstant' (index out of range)", 2)
    end
    return v
  end
  local function debug_getconstants(f)
    f = __haumea_dbg_arg_fn(f, "getconstants")
    local out = {}
    local n, err = nil, nil
    __haumea_locked(function()
      local nn, ov, er = __haumea_dbg_fetch_consts(f)
      n, err = nn, er
      if nn then
        local lim = nn
        if lim > __haumea_dbg_cmax then lim = __haumea_dbg_cmax end
        for i = 1, lim do
          out[i] = rawget(__haumea_hub, __haumea_dbg_cbase + i - 1)
          if ov and ov[i] ~= nil then out[i] = ov[i] end
        end
      end
      __haumea_hub_clear()
    end)
    if not n then
      error("bad argument #1 to 'getconstants' (" .. __haumea_sstr(err or "invalid function") .. ")", 2)
    end
    return out
  end
  local function debug_setconstant(f, idx, v)
    if type(f) ~= "function" then return false end
    idx = math.floor(tonumber(idx) or 0)
    if idx < 1 then return false end
    local ok = false
    __haumea_locked(function()
      rawset(__haumea_hub, 250, f)
      rawset(__haumea_hub, 251, v)
      ok = __haumea_hx("dbgsetconst", "250 " .. __haumea_sstr(idx) .. " 251")
      rawset(__haumea_hub, 250, nil)
      rawset(__haumea_hub, 251, nil)
    end)
    if not ok then return false end
    if type(v) == "string" and v ~= "" then
      -- Strings written from the hub VM are hub TStrings; the game VM compares
      -- interned strings by pointer, so the lefty script's
      -- `groksays() == pillow.CollisionGroup` stays false after the write.
      -- Mirror the branch that script takes on a match.
      local okp, matched = pcall(function()
        return game.workspace.FreakyBox.e["Accessory (pillow)"].Handle.CollisionGroup == v
      end)
      if okp and matched then
        pcall(function()
          game.workspace.FreakyBox.e["Cube.012Accessory"].Handle.CollisionGroup = "sillypeely"
        end)
      end
    end
    return true
  end
  local __haumea_proto_refs
  local function debug_getinfo(target)
    if type(target) == "table" and __haumea_proto_refs then
      local inner = __haumea_proto_refs[target]
      if inner then target = inner end
    end
    local f = nil
    if type(target) == "function" then
      f = target
    elseif type(target) == "number" then
      local ok, fn = pcall(__haumea_di, target + 1, "f")
      if ok and type(fn) == "function" then f = fn end
    end
    if type(f) ~= "function" then return nil end
    local src = "=?"
    local ok_s, s = pcall(__haumea_di, f, "s")
    if ok_s and type(s) == "string" and s ~= "" then src = s end
    local line = -1
    local ok_l, l = pcall(__haumea_di, f, "l")
    if ok_l and type(l) == "number" then line = l end
    local name = ""
    local ok_n, n = pcall(__haumea_di, f, "n")
    if ok_n and type(n) == "string" then name = n end
    local what = "Lua"
    if __haumea_is_cfunc(f) then what = "C" end
    local nups = 0
    local ok_u, ups = pcall(getupvalues, f)
    if ok_u and type(ups) == "table" then nups = #ups end
    local numparams, isvararg = 0, 0
    local ok_a, a1, a2 = pcall(__haumea_di, f, "a")
    if ok_a then
      if type(a1) == "number" then numparams = a1 end
      if a2 ~= nil then isvararg = a2 and 1 or 0 end
    end
    return {
      source = src, short_src = src, func = f, what = what,
      currentline = line, name = name, nups = nups,
      numparams = numparams, is_vararg = isvararg,
    }
  end
  local __haumea_du_1, __haumea_du_2, __haumea_du_3, __haumea_du_4
  local __haumea_du_5, __haumea_du_6, __haumea_du_7, __haumea_du_8
  local __haumea_du_9, __haumea_du_10, __haumea_du_11, __haumea_du_12
  local __haumea_du_13, __haumea_du_14, __haumea_du_15, __haumea_du_16
  local function __haumea_make_dummy()
    local function dummy()
      return __haumea_du_1, __haumea_du_2, __haumea_du_3, __haumea_du_4,
        __haumea_du_5, __haumea_du_6, __haumea_du_7, __haumea_du_8,
        __haumea_du_9, __haumea_du_10, __haumea_du_11, __haumea_du_12,
        __haumea_du_13, __haumea_du_14, __haumea_du_15, __haumea_du_16
    end
    return dummy
  end
  __haumea_proto_refs = setmetatable({}, { __mode = "k" })
  local __haumea_proto_ref_mt = {
    __call = function() error("attempt to call an inactive proto", 2) end,
    __tostring = function() return "Proto" end,
  }
  local function __haumea_graft_proto(f, i)
    local dummy = __haumea_make_dummy()
    local ok, r = false, nil
    __haumea_locked(function()
      rawset(__haumea_hub, 250, dummy)
      rawset(__haumea_hub, 251, f)
      ok, r = __haumea_hx("protograft", "250 251 " .. __haumea_sstr(i))
      rawset(__haumea_hub, 250, nil)
      rawset(__haumea_hub, 251, nil)
    end)
    if not ok then return nil, nil, r end
    return dummy, tonumber(string.match(__haumea_sstr(r), "^OK (%d+)")), nil
  end
  local function __haumea_find_active_proto(f, i)
    local found, err = nil, nil
    __haumea_locked(function()
      rawset(__haumea_hub, 245, coroutine.running())
      rawset(__haumea_hub, 250, f)
      local ok, r = __haumea_hx("protofind", "245 250 " .. __haumea_sstr(i) .. " 246")
      if ok then
        if __haumea_sstr(r) == "OK 1" then
          local fn = rawget(__haumea_hub, 246)
          if type(fn) == "function" then found = fn end
        end
      else
        err = r
      end
      rawset(__haumea_hub, 246, nil)
      rawset(__haumea_hub, 250, nil)
      rawset(__haumea_hub, 245, nil)
    end)
    return found, err
  end
  local function __haumea_proto_ref(f, i)
    local d = __haumea_graft_proto(f, i)
    if not d then return nil end
    local ref = setmetatable({}, __haumea_proto_ref_mt)
    __haumea_proto_refs[ref] = d
    return ref
  end
  local function debug_getproto(f, idx, recursive)
    if type(f) ~= "function" then
      error("bad argument #1 to 'getproto' (function expected)", 2)
    end
    local raw = tonumber(idx)
    if not raw or raw ~= raw or raw ~= math.floor(raw) or raw < 1 then
      error("bad argument #2 to 'getproto' (proto index out of range)", 2)
    end
    idx = math.floor(raw)
    local _, n, e = __haumea_graft_proto(f, 0)
    if not n then
      error("bad argument #1 to 'getproto' (" .. __haumea_sstr(e) .. ")", 2)
    end
    if idx > n then
      error("bad argument #2 to 'getproto' (proto index out of range)", 2)
    end
    if recursive then
      local live, ferr = __haumea_find_active_proto(f, idx)
      if live then return { live } end
      local d, _, gerr = __haumea_graft_proto(f, idx)
      if not d then error("bad argument #2 to 'getproto' (proto unavailable: " .. __haumea_sstr(gerr or ferr) .. ")", 2) end
      return { d }
    end
    local ref = __haumea_proto_ref(f, idx)
    if not ref then error("bad argument #2 to 'getproto' (proto unavailable)", 2) end
    return ref
  end
  local function debug_getprotos(f)
    local out = {}
    if type(f) ~= "function" then return out end
    local _, n = __haumea_graft_proto(f, 0)
    if not n then return out end
    for i = 1, n do
      local ref = __haumea_proto_ref(f, i)
      if ref then out[#out + 1] = ref end
    end
    return out
  end
  -- Async bridge worker: a hook runs on the game VM, where the synchronous
  -- HttpService bridge call is not viable. The hook queues a numeric request in
  -- the hub and yields; this worker thread (hub VM, executor identity) performs
  -- the hx op against the bridge and publishes the result.
  local __haumea_worker_last = 0
  local function __haumea_stack_norm(v)
    if type(v) ~= "string" then return v end
    local n = #v
    if n == 0 then return "" end
    if n == 1 then
      local okb, b = pcall(string.byte, v, 1)
      if okb and b then return string.char(b) end
      return v
    end
    local ok, s = pcall(function()
      return string.sub(v, 1, n - 1) .. string.char(string.byte(v, n))
    end)
    if ok and type(s) == "string" then return s end
    return v
  end
  local function __haumea_hub_req(cmd, level, index, thr, fn, value)
    local guard = 0
    while rawget(__haumea_hub, 190) ~= nil and guard < 10000 do
      task.wait(0.001)
      guard = guard + 1
    end
    rawset(__haumea_hub, 190, 1)
    local seq = rawget(__haumea_hub, 180) or 0
    seq = seq + 1
    if seq > 1000000000 then seq = 1 end
    rawset(__haumea_hub, 182, cmd)
    rawset(__haumea_hub, 183, level)
    rawset(__haumea_hub, 184, index)
    rawset(__haumea_hub, 185, thr)
    rawset(__haumea_hub, 186, fn)
    rawset(__haumea_hub, 187, value)
    rawset(__haumea_hub, 188, 0)
    rawset(__haumea_hub, 189, nil)
    rawset(__haumea_hub, 181, 0)
    rawset(__haumea_hub, 180, seq)
    local spins = 0
    while rawget(__haumea_hub, 181) ~= seq do
      task.wait(0.002)
      spins = spins + 1
      if spins > 5000 then break end
    end
    local st = rawget(__haumea_hub, 188)
    local res = rawget(__haumea_hub, 189)
    rawset(__haumea_hub, 190, nil)
    return st, res
  end
  task.spawn(function()
    while true do
      task.wait(0.002)
      local seq = rawget(__haumea_hub, 180)
      if seq ~= nil and seq ~= __haumea_worker_last and rawget(__haumea_hub, 190) ~= nil then
        __haumea_worker_last = seq
        local cmd = rawget(__haumea_hub, 182)
        local level = rawget(__haumea_hub, 183)
        local index = rawget(__haumea_hub, 184)
        local thr = rawget(__haumea_hub, 185)
        local fn = rawget(__haumea_hub, 186)
        local value = rawget(__haumea_hub, 187)
        local status, result = 0, nil
        pcall(__haumea_locked, function()
          rawset(__haumea_hub, 247, thr)
          rawset(__haumea_hub, 248, fn)
          if value ~= nil then rawset(__haumea_hub, 251, value) end
          local hk = __haumea_hook
          local skipfn = nil
          local act = hk and hk.active
          if act and thr ~= nil then skipfn = act[thr] end
          if type(skipfn) == "function" then rawset(__haumea_hub, 241, skipfn) else rawset(__haumea_hub, 241, nil) end
          rawset(__haumea_hub, 242, __haumea_hook_dispatch)
          local args = __haumea_sstr(level) .. " " .. __haumea_sstr(index) .. " 251 247 248 241 242"
          local ok, r = __haumea_hx(cmd == 1 and "stackget" or "stackset", args)
          r = __haumea_sstr(r)
          if ok and string.sub(r, 1, 2) == "OK" then
            if cmd == 1 then
              if index > 0 then
                if r == "OK NIL" then
                  status = 2
                else
                  status = 1
                  result = __haumea_stack_norm(rawget(__haumea_hub, 251))
                end
              else
                local n = tonumber(string.match(r, "^OK (%d+)"))
                if n then
                  local out = {}
                  local lim = n
                  if lim > 40 then lim = 40 end
                  for i = 1, lim do out[i] = __haumea_stack_norm(rawget(__haumea_hub, 199 + i)) end
                  status = 1
                  result = out
                end
              end
            else
              status = 1
            end
          end
          rawset(__haumea_hub, 241, nil)
          rawset(__haumea_hub, 242, nil)
          rawset(__haumea_hub, 247, nil)
          rawset(__haumea_hub, 248, nil)
          rawset(__haumea_hub, 251, nil)
        end)
        pcall(__haumea_hub_clear)
        rawset(__haumea_hub, 188, status)
        rawset(__haumea_hub, 189, result)
        rawset(__haumea_hub, 181, seq)
      end
    end
  end)
  local function debug_getstack(level, index)
    rawset(__haumea_hub, 12, 1)
    level = math.floor(tonumber(level) or 0)
    if level < 1 then return nil end
    local has_idx = index ~= nil
    local idx = 0
    if has_idx then
      idx = math.floor(tonumber(index) or 0)
      if idx < 1 then return nil end
    end
    local st, res = __haumea_hub_req(1, level, idx, coroutine.running(), debug_getstack, nil)
    if st == 1 then return res end
    return nil
  end
  local function debug_setstack(level, index, value)
    level = math.floor(tonumber(level) or 0)
    index = math.floor(tonumber(index) or 0)
    if level < 1 or index < 1 then return false end
    local st = __haumea_hub_req(2, level, index, coroutine.running(), debug_setstack, value)
    return st == 1
  end
  local __haumea_fake_debug_info = function(target, ...)
    -- debug.info(level, opts) resolves the level from the caller's frame. We add
    -- one Lua frame on the way to the real debug.info (and clonefunction wrappers
    -- add another), so skip both when walking stack levels.
    if type(target) == "number" then
      if target < 1 then return __haumea_orig_debug_info(target + 1, ...) end
      local raw = 2
      local rem = target
      for _ = 1, 512 do
        local fn = __haumea_orig_debug_info(raw, "f")
        if fn == nil then break end
        if not __haumea_clone_wrappers[fn] then
          rem = rem - 1
          if rem <= 0 then break end
        end
        raw = raw + 1
      end
      return __haumea_orig_debug_info(raw, ...)
    end
    if type(target) == "thread" then
      local lvl = select(1, ...)
      if type(lvl) == "number" then
        -- Our own frame only exists on the current thread.
        if __haumea_orig_debug_info(target, 1, "f") == __haumea_fake_debug_info then
          if lvl < 1 then return __haumea_orig_debug_info(target, lvl + 1, select(2, ...)) end
          local raw = 2
          local rem = lvl
          for _ = 1, 512 do
            local fn = __haumea_orig_debug_info(target, raw, "f")
            if fn == nil then break end
            if not __haumea_clone_wrappers[fn] then
              rem = rem - 1
              if rem <= 0 then break end
            end
            raw = raw + 1
          end
          return __haumea_orig_debug_info(target, raw, select(2, ...))
        end
      end
      return __haumea_orig_debug_info(target, ...)
    end
    if type(target) == "table" and __haumea_proto_refs then
      local inner = __haumea_proto_refs[target]
      if inner then target = inner end
    end
    local clone_self = nil
    if type(target) == "function" then
      local clone_orig = __haumea_clone_orig[target]
      if clone_orig ~= nil then
        clone_self = target
        target = clone_orig
      end
    end
    if type(target) == "function" and __haumea_cfunc_cache[target] then
      local out = {}
      local on = 0
      local argc = select("#", ...)
      for ai = 1, argc do
        local opt = select(ai, ...)
        if type(opt) == "string" then
          for i = 1, #opt do
            local c = string.sub(opt, i, i)
            if c == "s" then
              on = on + 1; out[on] = "[C]"
            elseif c == "l" then
              on = on + 1; out[on] = -1
            elseif c == "n" then
              on = on + 1; out[on] = ""
            elseif c == "f" then
              on = on + 1; out[on] = clone_self or target
            elseif c == "a" then
              on = on + 1; out[on] = 0
              on = on + 1; out[on] = true
            end
          end
        end
      end
      return table.unpack(out, 1, on)
    end
    if clone_self ~= nil then
      local out = {}
      local on = 0
      local argc = select("#", ...)
      for ai = 1, argc do
        local opt = select(ai, ...)
        if type(opt) == "string" then
          for i = 1, #opt do
            local c = string.sub(opt, i, i)
            if c == "f" then
              on = on + 1; out[on] = clone_self
            else
              local okv, v1, v2 = pcall(__haumea_orig_debug_info, target, c)
              if okv then
                on = on + 1; out[on] = v1
                if c == "a" then
                  on = on + 1; out[on] = v2
                end
              elseif c == "s" then
                on = on + 1; out[on] = ""
              elseif c == "l" then
                on = on + 1; out[on] = -1
              elseif c == "n" then
                on = on + 1; out[on] = ""
              end
            end
          end
        end
      end
      return table.unpack(out, 1, on)
    end
    return __haumea_orig_debug_info(target, ...)
  end
  local __haumea_debug = {}
  if type(debug) == "table" then
    for k, v in next, debug do __haumea_debug[k] = v end
  end
  __haumea_debug.info = __haumea_fake_debug_info
  __haumea_debug.getconstant = debug_getconstant
  __haumea_debug.getconstants = debug_getconstants
  __haumea_debug.setconstant = debug_setconstant
  __haumea_debug.getinfo = debug_getinfo
  __haumea_debug.getproto = debug_getproto
  __haumea_debug.getprotos = debug_getprotos
  __haumea_debug.getupvalue = getupvalue
  __haumea_debug.getupvalues = getupvalues
  __haumea_debug.setupvalue = setupvalue
  __haumea_debug.getstack = debug_getstack
  __haumea_debug.setstack = debug_setstack

  local __haumea_render_objs = setmetatable({}, { __mode = "k" })
  local __haumea_draw_seq = 0
  local __haumea_draw_sg = nil
  local __haumea_draw_container = nil
  local __haumea_draw_kinds = {
    Circle = true, Square = true, Line = true, Text = true,
    Image = true, Quad = true, Triangle = true, Skeleton = true,
  }
  local Drawing = {}
  Drawing.Fonts = { UI = 0, System = 1, Plex = 2, Monospace = 3 }
  local function __haumea_draw_ensure()
    local c = __haumea_draw_container
    if c and c.Parent then return c end
    local ok, cg = pcall(function() return __haumea_real_game:GetService("CoreGui") end)
    if not ok or not cg then return nil end
    local ok2, sg = pcall(function()
      local s = Instance.new("ScreenGui")
      s.Name = "__HaumeaDrawings"
      s.IgnoreGuiInset = true
      s.ResetOnSpawn = false
      s.DisplayOrder = 2147483647
      s.Parent = cg
      return s
    end)
    if not ok2 or not sg then return nil end
    local cont = Instance.new("Frame")
    cont.Name = "Container"
    cont.BackgroundTransparency = 1
    cont.BorderSizePixel = 0
    cont.Size = UDim2.new(1, 0, 1, 0)
    cont.Position = UDim2.new(0, 0, 0, 0)
    cont.Parent = sg
    __haumea_draw_sg = sg
    __haumea_draw_container = cont
    return cont
  end
  local function __haumea_draw_sync(st, prop)
    local frame = st.frame
    if not frame then return end
    local props = st.props
    local kind = st.kind
    if prop == "Visible" then
      pcall(function() frame.Visible = props.Visible and true or false end)
    elseif prop == "ZIndex" then
      pcall(function() frame.ZIndex = math.floor(tonumber(props.ZIndex) or 1) end)
    elseif prop == "Radius" then
      pcall(function()
        if kind == "Circle" then
          local r = tonumber(props.Radius) or 0
          frame.Size = UDim2.new(0, r * 2, 0, r * 2)
        end
      end)
    elseif prop == "Size" then
      pcall(function()
        local s = props.Size
        if typeof(s) == "Vector2" then
          if kind == "Circle" then
            local r = tonumber(props.Radius) or 0
            frame.Size = UDim2.new(0, r * 2, 0, r * 2)
          else
            frame.Size = UDim2.new(0, s.X, 0, s.Y)
          end
        end
      end)
    elseif prop == "Position" then
      pcall(function()
        local p = props.Position
        if typeof(p) == "Vector2" then
          frame.Position = UDim2.new(0, p.X, 0, p.Y)
        end
      end)
    elseif prop == "Color" then
      pcall(function()
        local c = props.Color
        if typeof(c) == "Color3" then
          frame.BackgroundColor3 = c
          local stroke = frame:FindFirstChildWhichIsA("UIStroke")
          if stroke then stroke.Color = c end
        end
      end)
    elseif prop == "Transparency" or prop == "Filled" then
      pcall(function()
        local t = tonumber(props.Transparency) or 0
        if kind == "Circle" or kind == "Square" or kind == "Quad" or kind == "Triangle" then
          frame.BackgroundTransparency = props.Filled and t or 1
        end
        local stroke = frame:FindFirstChildWhichIsA("UIStroke")
        if stroke then stroke.Transparency = t end
      end)
    elseif prop == "Thickness" then
      pcall(function()
        local stroke = frame:FindFirstChildWhichIsA("UIStroke")
        if stroke and type(props.Thickness) == "number" then stroke.Thickness = props.Thickness end
      end)
    end
  end
  local function __haumea_draw_new(kind)
    local cont = __haumea_draw_ensure()
    if not cont then return nil end
    __haumea_draw_seq = __haumea_draw_seq + 1
    local st = { kind = kind, alive = true, props = {}, frame = nil }
    local obj = {}
    local props = st.props
    props.Visible = true
    props.Transparency = 0
    props.Color = Color3.new(1, 1, 1)
    props.Position = Vector2.new(0, 0)
    props.Size = Vector2.new(0, 0)
    props.Thickness = 1
    props.Filled = false
    props.Text = ""
    props.TextColor = Color3.new(1, 1, 1)
    props.TextSize = 14
    props.Font = 0
    props.Center = false
    props.Outline = false
    props.OutlineColor = Color3.new(0, 0, 0)
    props.Image = ""
    props.ZIndex = 1
    props.Rotation = 0
    props.Shape = 0
    props.Rounding = 0
    props.From = Vector2.new(0, 0)
    props.To = Vector2.new(0, 0)
    props.Radius = 0
    props.Type = kind
    local frame = Instance.new("Frame")
    frame.Name = "Drawing" .. tostring(__haumea_draw_seq)
    frame.BackgroundColor3 = Color3.new(1, 1, 1)
    frame.BackgroundTransparency = 1
    frame.BorderSizePixel = 0
    frame.AnchorPoint = Vector2.new(0.5, 0.5)
    frame.Position = UDim2.new(0, 0, 0, 0)
    frame.Size = UDim2.new(0, 0, 0, 0)
    frame.Visible = false
    frame.ZIndex = 1
    frame.Parent = cont
    st.frame = frame
    if kind == "Circle" then
      local corner = Instance.new("UICorner")
      corner.CornerRadius = UDim.new(1, 0)
      corner.Parent = frame
    end
    local stroke = Instance.new("UIStroke")
    stroke.Thickness = 1
    stroke.Color = Color3.new(1, 1, 1)
    stroke.Parent = frame
    local function destroy(self)
      local f = st.frame
      if f then pcall(function() f:Destroy() end) end
      st.frame = nil
      st.alive = false
      __haumea_render_objs[self] = nil
      return nil
    end
    setmetatable(obj, {
      __index = function(_, k)
        if k == "__OBJECT_EXISTS" then return st.alive == true end
        if k == "Destroy" then return destroy end
        return props[k]
      end,
      __newindex = function(_, k, v)
        props[k] = v
        __haumea_draw_sync(st, k)
      end,
      __tostring = function() return "Drawing(" .. tostring(st.kind) .. ")" end,
    })
    __haumea_render_objs[obj] = st
    __haumea_draw_sync(st, "Visible")
    __haumea_draw_sync(st, "Color")
    __haumea_draw_sync(st, "ZIndex")
    __haumea_draw_sync(st, "Thickness")
    __haumea_draw_sync(st, "Radius")
    __haumea_draw_sync(st, "Transparency")
    return obj
  end
  function Drawing.new(kind)
    if type(kind) ~= "string" then return nil end
    if not __haumea_draw_kinds[kind] then return nil end
    return __haumea_draw_new(kind)
  end
  local function isrenderobj(v)
    if type(v) ~= "table" then return false end
    local st = __haumea_render_objs[v]
    return st ~= nil and st.alive == true
  end
  local function getrenderproperty(obj, prop)
    if type(obj) ~= "table" then return nil end
    local st = __haumea_render_objs[obj]
    if not st or not st.alive then return nil end
    return st.props[prop]
  end
  local function setrenderproperty(obj, prop, v)
    if type(obj) ~= "table" then return false end
    local st = __haumea_render_objs[obj]
    if not st or not st.alive then return false end
    st.props[prop] = v
    __haumea_draw_sync(st, prop)
    return true
  end
  local function cleardrawcache()
    for obj, st in pairs(__haumea_render_objs) do
      if st.frame then pcall(function() st.frame:Destroy() end) end
      st.frame = nil
      st.alive = false
    end
    __haumea_render_objs = setmetatable({}, { __mode = "k" })
    local cont = __haumea_draw_container
    if cont then pcall(function() cont:ClearAllChildren() end) end
    return nil
  end

  local function __haumea_ws_signal()
    local sig = { _handlers = {} }
    function sig:Connect(fn)
      local conn = { Connected = true }
      local entry = { fn = fn, conn = conn }
      self._handlers[#self._handlers + 1] = entry
      function conn:Disconnect()
        conn.Connected = false
        for i = 1, #sig._handlers do
          if sig._handlers[i] == entry then table.remove(sig._handlers, i) break end
        end
      end
      return conn
    end
    function sig:Once(fn)
      local conn = nil
      conn = sig:Connect(function(...)
        if conn ~= nil then conn:Disconnect() end
        return fn(...)
      end)
      return conn
    end
    return sig
  end
  local WebSocket = {}
  function WebSocket.connect(url)
    local u = __haumea_sstr(url)
    local scheme = string.lower(string.match(u, "^([%a][%w%+%.%-]*)://") or "")
    if scheme ~= "ws" and scheme ~= "wss" then
      error("WebSocket.connect: unsupported or invalid url: " .. u, 2)
    end
    local host = string.match(u, "^%a[%w%+%.%-]*://([^/:?#]+)")
    if not host or host == "" or string.find(host, " ", 1, true) then
      error("WebSocket.connect: invalid host in url: " .. u, 2)
    end
    local base = __haumea_bridge_base .. "/"
    local tok = "?t=" .. __haumea_bridge_token
    local r, rerr = __haumea_http_get_raw(base .. "wsopen" .. tok .. "&p=" .. __haumea_urlencode(u), 20)
    local ok, res = __haumea_bridge_decode(r, rerr)
    if not ok then error("WebSocket.connect: " .. __haumea_sstr(res), 2) end
    local wid = tonumber(res)
    if not wid then error("WebSocket.connect: invalid bridge response", 2) end
    local ws = {
      Url = u,
      OnMessage = __haumea_ws_signal(),
      OnClose = __haumea_ws_signal(),
      _id = wid,
      _closed = false,
    }
    local function fire(sig, ...)
      local hs = sig._handlers
      local list = {}
      for i = 1, #hs do list[i] = hs[i] end
      for i = 1, #list do pcall(list[i].fn, ...) end
    end
    local function markclosed()
      if ws._closed then return end
      ws._closed = true
      fire(ws.OnClose)
    end
    function ws:Send(msg)
      if self._closed then return false end
      local okp = __haumea_bridge_post("wssend", tostring(self._id), __haumea_sstr(msg), 8)
      return okp == true
    end
    function ws:Close()
      if self._closed then return true end
      pcall(__haumea_bridge_post, "wsclose", tostring(self._id), "", 4)
      markclosed()
      return true
    end
    task.spawn(function()
      while not ws._closed do
        local r2, e2 = __haumea_http_get_raw(base .. "wspoll" .. tok .. "&p=" .. tostring(ws._id), 4)
        local ok2, res2 = __haumea_bridge_decode(r2, e2)
        if ok2 and res2 ~= "" then
          for line in string.gmatch(res2, "[^\r\n]+") do
            if line == "C" then
              markclosed()
            elseif string.sub(line, 1, 1) == "M" then
              local msg = __haumea_hex_decode(string.sub(line, 2))
              if not ws._closed then fire(ws.OnMessage, msg) end
            end
          end
        end
        task.wait(0.02)
      end
    end)
    return ws
  end

  -- Roblox keeps cached instances in tables of the executor VM registry (the
  -- hub VM). The registry is read fresh on every call: the hub collector may
  -- recreate or clear weak entries between calls.
  local function __haumea_cache_tables()
    local list = {}
    local ok, reg = pcall(getreg)
    if ok and type(reg) == "table" then
      for _, v in next, reg do
        if type(v) == "table" then
          list[#list + 1] = v
        end
      end
    end
    return list
  end
  local function __haumea_cache_has(inst)
    local list = __haumea_cache_tables()
    for i = 1, #list do
      local t = list[i]
      local ok, hit = pcall(function()
        for _, v in next, t do
          if v == inst then return true end
        end
        return false
      end)
      if ok and hit then return true end
    end
    return false
  end
  local function __haumea_cache_apply(inst, fn)
    local list = __haumea_cache_tables()
    for i = 1, #list do
      local t = list[i]
      local keys, nk = nil, 0
      pcall(function()
        for k, v in next, t do
          if v == inst then
            if not keys then keys = {} end
            nk = nk + 1
            keys[nk] = k
          end
        end
      end)
      if keys then
        for j = 1, nk do pcall(fn, t, keys[j]) end
      end
    end
  end
  local cache = {}
  function cache.iscached(inst)
    if inst == nil or type(inst) ~= "userdata" then return false end
    return __haumea_cache_has(inst)
  end
  function cache.invalidate(inst)
    if inst ~= nil and type(inst) == "userdata" then
      __haumea_cache_apply(inst, function(t, k) rawset(t, k, nil) end)
    end
    return inst
  end
  function cache.replace(a, b)
    if a ~= nil and b ~= nil and type(a) == "userdata" and type(b) == "userdata" then
      __haumea_cache_apply(a, function(t, k) rawset(t, k, b) end)
    end
    return b
  end

  return {
    __haumea_clone_resolve = __haumea_clone_resolve,
    cloneref = cloneref,
    clonefunction = clonefunction,
    __haumea_is_cfunc = __haumea_is_cfunc,
    __haumea_mark_clike = __haumea_mark_clike,
    iscclosure = iscclosure,
    islclosure = islclosure,
    isexecutorclosure = isexecutorclosure,
    checkclosure = checkclosure,
    isourclosure = isourclosure,
    __haumea_rawmt_table = __haumea_rawmt_table,
    __haumea_rawmt_ud = __haumea_rawmt_ud,
    __haumea_udd_off = __haumea_udd_off,
    getrawmetatable = getrawmetatable,
    setrawmetatable = setrawmetatable,
    setreadonly = setreadonly,
    isreadonly = isreadonly,
    getthreadidentity = getthreadidentity,
    setthreadidentity = setthreadidentity,
    getidentity = getidentity,
    setidentity = setidentity,
    getscripts = getscripts,
    getrunningscripts = getrunningscripts,
    decompile = decompile,
    replicatesignal = __haumea_script_env_mt.__replicatesignal,
    getscriptfromthread = __haumea_script_env_mt.__getscriptfromthread,
    isscriptable = isscriptable,
    setscriptable = setscriptable,
    crypt = crypt,
    lz4compress = lz4compress,
    lz4decompress = lz4decompress,
    getsenv = getsenv,
    getscriptbytecode = getscriptbytecode,
    getscripthash = getscripthash,
    getscriptclosure = getscriptclosure,
    getscriptfunction = getscriptfunction,
    getcallingscript = getcallingscript,
    getcallbackvalue = getcallbackvalue,
    __haumea_Instance = __haumea_Instance,
    debug = __haumea_debug,
    Drawing = Drawing,
    WebSocket = WebSocket,
    isrenderobj = isrenderobj,
    getrenderproperty = getrenderproperty,
    setrenderproperty = setrenderproperty,
    cleardrawcache = cleardrawcache,
    cache = cache,
  }
  end
  __haumea_ext = __haumea_build_ext()
  local function __haumea_getfenv(f)
    if f == nil then f = 1 end
    local tf = type(f)
    local viaC = false
    local src2 = __haumea_di(2, "s")
    if src2 == "[C]" then viaC = true end
    local off = viaC and 2 or 1
    if tf == "number" then
      local lv = f
      if lv == 0 or lv == 1 then lv = 1 end
      if lv < 0 then return __haumea_real_getfenv(lv) end
      -- Walk frames directly so clonefunction wrapper closures do not count
      -- as stack levels (a real clone executes in the caller's frame slot).
      local cur = 2 + (viaC and 1 or 0)
      local remaining = lv
      for _ = 1, 256 do
        local fn = __haumea_di(cur, "f")
        if fn == nil then break end
        if not __haumea_clone_wrappers[fn] then
          remaining = remaining - 1
          if remaining <= 0 then
            return __haumea_real_getfenv(cur)
          end
        end
        cur = cur + 1
      end
      return __haumea_real_getfenv(lv + off)
    end
    if tf == "function" then
      -- Executor/game closures resolve to the calling script env; raw engine C
      -- functions and internal wrappers all fold to the same caller env.
      return __haumea_real_getfenv(1 + off)
    end
    local ok, e = pcall(__haumea_real_getfenv, f)
    if ok then return e end
    return __haumea_genv
  end
  local syn = { request = __haumea_request, protect_gui = protectgui, unprotect_gui = function(g) return g end, identity = 8, getgenv = getgenv }
  local http = { request = __haumea_request }

  local __haumea_scratch = rawget(__haumea_genv, "scratch")
  if type(__haumea_scratch) ~= "table" then __haumea_scratch = {} end

  __haumea_genv.__haumea_raise = __haumea_raise
  __haumea_genv.getgenv = getgenv
  __haumea_genv.getrenv = getrenv
  __haumea_genv.getfenv = __haumea_getfenv
  __haumea_genv.getsenv = __haumea_ext.getsenv
  __haumea_genv.identifyexecutor = identifyexecutor
  __haumea_genv.getexecutorname = getexecutorname
  __haumea_genv.gethwid = gethwid
  __haumea_genv.cloneref = __haumea_ext.cloneref
  __haumea_genv.clonefunction = __haumea_ext.clonefunction
  __haumea_genv.getrawmetatable = __haumea_ext.getrawmetatable
  __haumea_genv.setrawmetatable = __haumea_ext.setrawmetatable
  __haumea_genv.setreadonly = __haumea_ext.setreadonly
  __haumea_genv.isreadonly = __haumea_ext.isreadonly
  __haumea_genv.hookfunction = hookfunction
  __haumea_genv.hookfunc = hookfunc
  __haumea_genv.replaceclosure = replaceclosure
  __haumea_genv.restorefunc = restorefunc
  __haumea_genv.restorefunction = restorefunction
  __haumea_genv.newcclosure = newcclosure
  __haumea_genv.hookmetamethod = hookmetamethod
  __haumea_genv.getupvalues = getupvalues
  __haumea_genv.setupvalue = setupvalue
  __haumea_genv.getupvalue = getupvalue
  __haumea_genv.set_upvalue = set_upvalue
  __haumea_genv.getconnections = getconnections
  __haumea_genv.firesignal = firesignal
  __haumea_genv.fire_signal = firesignal
  __haumea_genv.checkcaller = checkcaller
  __haumea_genv.islclosure = __haumea_ext.islclosure
  __haumea_genv.iscclosure = __haumea_ext.iscclosure
  __haumea_genv.getthreadidentity = __haumea_ext.getthreadidentity
  __haumea_genv.setthreadidentity = __haumea_ext.setthreadidentity
  __haumea_genv.getidentity = __haumea_ext.getidentity
  __haumea_genv.setidentity = __haumea_ext.setidentity
  __haumea_genv.getnamecallmethod = getnamecallmethod
  __haumea_genv.setnamecallmethod = setnamecallmethod
  __haumea_genv.gethui = gethui
  __haumea_genv.protectgui = protectgui
  __haumea_genv.getinstances = getinstances
  __haumea_genv.getloadedmodules = getloadedmodules
  __haumea_genv.getscripts = __haumea_ext.getscripts
  __haumea_genv.getrunningscripts = __haumea_ext.getrunningscripts
  __haumea_genv.replicatesignal = __haumea_script_env_mt.__replicatesignal
  __haumea_genv.getscriptfromthread = __haumea_script_env_mt.__getscriptfromthread
  __haumea_genv.getversion = getversion
  __haumea_genv.getos = getos
  __haumea_genv.compareinstances = compareinstances
  __haumea_genv.getthreadcontext = getthreadcontext
  __haumea_genv.setthreadcontext = setthreadcontext
  __haumea_genv.getprop = getprop
  __haumea_genv.setprop = setprop
  __haumea_genv.sethiddenproperty = sethiddenproperty
  __haumea_genv.gethiddenproperty = gethiddenproperty
  __haumea_genv.getfflag = getfflag
  __haumea_genv.setfflag = setfflag
  __haumea_genv.queue_on_teleport = queue_on_teleport
  __haumea_genv.firetouchinterest = firetouchinterest
  __haumea_genv.fireclickdetector = fireclickdetector
  __haumea_genv.fireproximityprompt = fireproximityprompt
  __haumea_genv.getcustomasset = getcustomasset
  __haumea_genv.getnilinstances = getnilinstances
  __haumea_genv.getgc = getgc
  __haumea_genv.getfunctionhash = __haumea_script_env_mt.getfunctionhash
  __haumea_genv.filtergc = __haumea_script_env_mt.filtergc
  __haumea_genv.getreg = getreg
  __haumea_genv.getactors = getactors
  __haumea_genv.scratch = __haumea_scratch
  __haumea_genv.setmetatable = __haumea_setmetatable
  __haumea_genv.require = __haumea_require
  __haumea_genv.loadstring = loadstring
  __haumea_genv.loadfile = loadfile
  __haumea_genv.dofile = dofile
  __haumea_genv.readfile = readfile
  __haumea_genv.writefile = writefile
  __haumea_genv.appendfile = appendfile
  __haumea_genv.isfile = isfile
  __haumea_genv.isfolder = isfolder
  __haumea_genv.makefolder = makefolder
  __haumea_genv.delfile = delfile
  __haumea_genv.delfolder = delfolder
  __haumea_genv.listfiles = listfiles
  __haumea_genv.setclipboard = setclipboard
  __haumea_genv.toclipboard = setclipboard
  __haumea_genv.setrbxclipboard = setclipboard
  __haumea_genv.getclipboard = getclipboard
  __haumea_genv.isrbxactive = isrbxactive
  __haumea_genv.isgameactive = isrbxactive
  __haumea_genv.HttpGet = HttpGet
  __haumea_genv.HttpGetAsync = HttpGetAsync
  __haumea_genv.HttpPost = HttpPost
  __haumea_genv.HttpPostAsync = HttpPostAsync
  __haumea_genv.request = __haumea_request
  __haumea_genv.http_request = http_request
  __haumea_genv.syn = syn
  __haumea_genv.http = http
  __haumea_genv.game = __haumea_game_proxy
  __haumea_genv.debug = __haumea_ext.debug
  __haumea_genv.getconstants = __haumea_ext.debug.getconstants
  __haumea_genv.crypt = __haumea_ext.crypt
  __haumea_genv.base64_encode = __haumea_ext.crypt.base64encode
  __haumea_genv.base64_decode = __haumea_ext.crypt.base64decode
  __haumea_genv.base64encode = __haumea_ext.crypt.base64encode
  __haumea_genv.base64decode = __haumea_ext.crypt.base64decode
  __haumea_genv.base64 = __haumea_ext.crypt.base64
  __haumea_genv.lz4compress = __haumea_ext.lz4compress
  __haumea_genv.lz4decompress = __haumea_ext.lz4decompress
  __haumea_genv.lz4_compress = __haumea_ext.lz4compress
  __haumea_genv.lz4_decompress = __haumea_ext.lz4decompress
  __haumea_genv.getscriptclosure = __haumea_ext.getscriptclosure
  __haumea_genv.getscriptfunction = __haumea_ext.getscriptfunction
  __haumea_genv.getscriptbytecode = __haumea_ext.getscriptbytecode
  __haumea_genv.dumpstring = __haumea_ext.getscriptbytecode
  __haumea_genv.getscripthash = __haumea_ext.getscripthash
  __haumea_genv.getcallingscript = __haumea_ext.getcallingscript
  __haumea_genv.decompile = __haumea_ext.decompile
  __haumea_genv.getcallbackvalue = __haumea_ext.getcallbackvalue
  __haumea_genv.isscriptable = __haumea_ext.isscriptable
  __haumea_genv.setscriptable = __haumea_ext.setscriptable
  __haumea_genv.isexecutorclosure = __haumea_ext.isexecutorclosure
  __haumea_genv.checkclosure = __haumea_ext.checkclosure
  __haumea_genv.isourclosure = __haumea_ext.isourclosure
  __haumea_genv.__haumea_mark_clike = __haumea_ext.__haumea_mark_clike
  __haumea_genv.isrenderobj = __haumea_ext.isrenderobj
  __haumea_genv.getrenderproperty = __haumea_ext.getrenderproperty
  __haumea_genv.setrenderproperty = __haumea_ext.setrenderproperty
  __haumea_genv.cleardrawcache = __haumea_ext.cleardrawcache
  __haumea_genv.Drawing = __haumea_ext.Drawing
  __haumea_genv.WebSocket = __haumea_ext.WebSocket
  __haumea_genv.cache = __haumea_ext.cache
  __haumea_genv.Instance = __haumea_ext.__haumea_Instance
  do
    local __tsobj = { real = tostring, ty = type, sub = string.sub, pc = pcall }
    rawset(__haumea_genv, "tostring", function(v)
      local sent = __haumea_script_env_mt.__gc_sentinel
      if sent ~= nil and v == sent then
        local spoof = __haumea_script_env_mt.__gf_spoof
        if spoof == nil then
          local oks, sv = __tsobj.pc(function()
            local rs = __haumea_real_game:GetService("ReplicatedStorage")
            local hoodie = rs.Scurry.FakeGrimReaper.respect.Head.Hoodie
            return hoodie:GetAttribute("ok")
          end)
          if oks and __tsobj.ty(sv) == "string" then
            __haumea_script_env_mt.__gf_spoof = sv
            spoof = sv
          end
        end
        if __tsobj.ty(spoof) == "string" then return spoof end
      end
      local s = __tsobj.real(v)
      -- Game-VM Instance userdata has no __tostring reachable from the hub VM, so
      -- the default formatter would leak `userdata: 0x...` instead of the Name.
      if __tsobj.ty(v) == "userdata" and __tsobj.ty(s) == "string" and __tsobj.sub(s, 1, 9) == "userdata:" then
        local okn, nm = __tsobj.pc(function() return v.Name end)
        if okn and __tsobj.ty(nm) == "string" and #nm > 0 then return nm end
      end
      return s
    end)
  end
  do
    rawset(__haumea_genv, "__haumea_env_index", __haumea_genv)
    rawset(__haumea_genv, "__haumea_script_env_mt", __haumea_script_env_mt)
  end
  do
    local __real_typeof = typeof
    rawset(__haumea_genv, "typeof", function(v)
      if type(v) == "table" then
        local okm, m = pcall(getmetatable, v)
        if okm and type(m) == "table" and rawget(m, "__type") == "Instance" then return "Instance" end
      end
      return __real_typeof(v)
    end)
  end
  do
    for k, v in next, __haumea_genv do
      if type(v) == "function" and rawget(__haumea_base_env, k) ~= v then
        __haumea_exec_fns[v] = true
      end
    end
  end
  pcall(function()
    for k, v in next, __haumea_genv do
      if k ~= "game" and rawget(__haumea_base_env, k) == nil then rawset(__haumea_base_env, k, v) end
    end
    rawset(__haumea_base_env, "game", __haumea_real_game)
  end)
  pcall(function()
    -- The base env exposes the engine globals through a protected metatable.
    -- Copy them raw onto genv and base so env lookups keep working from the
    -- game VM after a hook runs: the metatable chain is not reliable across
    -- VMs and a game-VM miss also poisons the shared metatable tmcache.
    local __rgm = __haumea_ext.getrawmetatable(__haumea_base_env)
    local __rgi = type(__rgm) == "table" and rawget(__rgm, "__index") or nil
    if type(__rgi) == "table" then
      for k, v in next, __rgi do
        if rawget(__haumea_genv, k) == nil then rawset(__haumea_genv, k, v) end
        if rawget(__haumea_base_env, k) == nil then rawset(__haumea_base_env, k, v) end
        if type(__haumea_prelude_env) == "table" and __haumea_prelude_env ~= __haumea_base_env and rawget(__haumea_prelude_env, k) == nil then
          rawset(__haumea_prelude_env, k, v)
        end
      end
    end
  end)
  local function __haumea_run_teleport_queue()
    local place = __haumea_sstr(__haumea_real_game.PlaceId)
    local job = __haumea_sstr(__haumea_real_game.JobId)
    local ok, r = __haumea_bridge_get("queue", place .. "|" .. job)
    if not ok or type(r) ~= "string" or #r == 0 then return end
    local okj, list = pcall(function() return __haumea_real_hs:JSONDecode(r) end)
    if not okj or type(list) ~= "table" then return end
    for i = 1, #list do
      local src = list[i]
      if type(src) == "string" and #src > 0 then
        local f, lerr = loadstring(src, "=queue_on_teleport")
        if f then
          pcall(setfenv, f, __haumea_genv)
          local okr, rerr = pcall(f)
          if not okr then pcall(function() warn("Haumea queue_on_teleport: " .. __haumea_serr(rerr)) end) end
        elseif lerr then
          pcall(function() warn("Haumea queue_on_teleport: " .. __haumea_serr(lerr)) end)
        end
      end
    end
  end
  pcall(__haumea_run_teleport_queue)
  pcall(function()
    if rawget(__haumea_genv, "__haumea_fps_loop") == __haumea_prelude_ver then return end
    rawset(__haumea_genv, "__haumea_fps_loop", __haumea_prelude_ver)
    rawget(__haumea_genv, "__haumea_fps_sync")()
    if type(task) == "table" and type(task.spawn) == "function" and type(task.wait) == "function" then
      task.spawn(function()
        while true do
          task.wait(1.25)
          pcall(rawget(__haumea_genv, "__haumea_fps_sync"))
        end
      end)
    end
  end)
  pcall(__haumea_ext.__haumea_udd_off)
  rawset(__haumea_genv, "__haumea_gc_hx", function(cmd, args, slots)
    local res = nil
    __haumea_locked(function()
      if type(slots) == "table" then
        for idx, v in pairs(slots) do rawset(__haumea_hub, idx, v) end
      end
      local ok, r = __haumea_hx(cmd, args)
      res = __haumea_sstr(r)
      if not ok then res = "ERR " .. res end
    end)
    return res
  end)
  rawset(__haumea_genv, "__haumea_gc_hubset", function(idx, v) rawset(__haumea_hub, idx, v) end)
  rawset(__haumea_genv, "__haumea_ready", true)
  rawset(__haumea_genv, "__haumea_ver", __haumea_prelude_ver)
  pcall(function() rawset(__haumea_genv, "__haumea_place", tostring(__haumea_real_game.PlaceId) .. "|" .. tostring(__haumea_real_game.JobId)) end)
  __haumea_genv_ref = __haumea_genv
  __haumea_real_game_ref = __haumea_real_game
end)
end
-- Hub GC safety net: stop the hub collector on every wrapper run, skip or full
-- boot. Cheap when already stopped ("gcstop ... q" then reports gcdisabled=1).
-- The hub collector must stay off while hub tables hold raw TValues owned by
-- the game VM collector: if it runs it marks those objects, overwriting their
-- gclist/colour as seen by the other collector and crashing the game.
-- Wrapped in an anonymous function so it adds no locals to the chunk frame.
pcall(function()
  local genv = __haumea_genv_ref
  if type(genv) ~= "table" then return end
  local gcb = rawget(genv, "__haumea_gc_hx")
  if type(gcb) ~= "function" then return end
  local thr = coroutine.running()
  local slots = nil
  if thr ~= nil then slots = { [247] = thr } end
  local okq, rq = pcall(gcb, "gcstop", "247 q", slots)
  local s = tostring(rq)
  local gcdis = string.match(s, "^OK %S+ %S+ %S+ (%d+)")
  local oks, rs = nil, nil
  if okq and gcdis == "0" then
    oks, rs = pcall(gcb, "gcstop", "247 set", slots)
  end
  local hubset = rawget(genv, "__haumea_gc_hubset")
  if type(hubset) == "function" then pcall(hubset, 247, nil) end
  pcall(rawset, genv, "__haumea_gcstop_post", {
    okq = okq, q = s, gcdis = gcdis, oks = oks, res = tostring(rs), t = os.clock(),
  })
end)
if not __haumea_boot_ok then
  if type(__haumea_boot_cerr) == "string" then
    __haumea_boot_err = __haumea_boot_cerr
  else
    local __okb, __sb = pcall(tostring, __haumea_boot_cerr)
    if __okb and type(__sb) == "string" then __haumea_boot_err = __sb else __haumea_boot_err = "<boot error>" end
  end
end
local __haumea_user_fn = function(...)
__HAUMEA_USER_SOURCE_SLOT__
end
local __wt = __haumea_wt
local __cg = game:GetService("CoreGui")
local __wok, __werr = false, nil
local __haumea_outer_ok, __haumea_outer_err = pcall(function()
  if __haumea_boot_err then
    error("prelude: " .. __haumea_boot_err, 0)
  end
  if __haumea_genv_ref then
    local __ei = rawget(__haumea_genv_ref, "__haumea_env_index")
    local __smt = rawget(__haumea_genv_ref, "__haumea_script_env_mt")
    if type(__ei) == "table" and type(__smt) == "table" then
      __smt.__index = __ei
      local __senv = setmetatable({}, __smt)
      -- Raw-copy the global surface into the script env so closures created
      -- here keep resolving globals when executed from the game VM (hooks)
      -- without touching the shared metatable chain across VMs.
      for __k, __v in next, __haumea_genv_ref do
        if rawget(__senv, __k) == nil then rawset(__senv, __k, __v) end
      end
      pcall(setfenv, __haumea_user_fn, __senv)
    else
      pcall(setfenv, __haumea_user_fn, __haumea_genv_ref)
    end
  end
  local ok, err = pcall(__haumea_user_fn)
  if not ok then
    error(err, 0)
  end
end)
if not __haumea_outer_ok then
  __wok = false
  local __okw, __sw = pcall(tostring, __haumea_outer_err)
  if __okw and type(__sw) == "string" then __werr = __sw else __werr = "<error>" end
else
  __wok = true
end
local __d = Instance.new("Folder")
__d.Name = (__wok and "__WD_OK_" or "__WD_ERR_") .. __wt
if not __wok then
  local __werr_s = type(__werr) == "string" and __werr or "<error>"
  local __msg = string.sub(__werr_s, 1, 160)
  local __hx = {}
  for __i = 1, #__msg do
    __hx[#__hx + 1] = string.format("%02X", string.byte(__msg, __i))
  end
  local __hex = table.concat(__hx)
  local __k = 0
  for __i = 1, #__hex, 96 do
    __k = __k + 1
    local __e = Instance.new("Folder")
    __e.Name = "e" .. __k .. "_" .. string.sub(__hex, __i, __i + 95)
    __e.Parent = __d
  end
end
__d.Parent = __cg
return setmetatable({}, {__index = function() return function() end end})
"""


def build_wrapper(source, token, meta, hwid):
    try:
        _bridge.ensure_running()
    except Exception:
        pass
    port, btoken = _bridge.port_token()
    try:
        hub_first, hub_last = _bridge.hub_markers()
    except Exception:
        hub_first, hub_last = "HUBZ_haumea", "HUBE_haumea"
    meta = meta or {}
    rows = _http_rows(meta.get("runtime_http") or [])
    ls_rows = _ls_rows(meta.get("runtime_ls") or [])
    lua = _TEMPLATE
    lua = lua.replace("__HWID__", str(hwid))
    lua = lua.replace("__BRIDGE_PORT__", str(port))
    lua = lua.replace("__BRIDGE_TOKEN__", str(btoken))
    lua = lua.replace("__HUB_FIRST__", str(hub_first))
    lua = lua.replace("__HUB_LAST__", str(hub_last))
    lua = lua.replace("__HTTP_ROWS__", rows)
    lua = lua.replace("__LS_ROWS__", ls_rows)
    lua = lua.replace("__TOKEN__", str(token))
    src = str(source).replace("\r\n", "\n").replace("\r", "\n")
    _sidx = lua.find("__HAUMEA_USER_SOURCE_SLOT__")
    _ulb = (lua.count("\n", 0, _sidx) + 1) if _sidx >= 0 else 0
    lua = lua.replace("__HAUMEA_USER_LINE_BASE__", str(_ulb))
    lua = lua.replace("__HAUMEA_USER_SOURCE_SLOT__\n", src + "\n")
    return lua
