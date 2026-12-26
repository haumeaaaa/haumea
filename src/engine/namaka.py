import ctypes, ctypes.wintypes as wt, json, os, random, struct, subprocess, sys, tempfile, time, uuid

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


def compile_luau(source, opt="-O0"):
    # -O0 avoids FASTCALL/GETIMPORT opcodes whose builtin/environment ids are
    # compiler-version specific and can crash a mismatched Roblox Luau build.
    fd, path = tempfile.mkstemp(prefix="wave_exec_", suffix=".luau")
    os.close(fd)
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(source)
        r = subprocess.run([LUAU_COMPILE, "--binary", "-g1", opt, path], capture_output=True, timeout=30)
        if r.returncode != 0 or not r.stdout:
            msg = r.stderr.decode("utf-8", "replace").strip().replace(path, "script")
            raise RuntimeError("luau compile failed: " + (msg or "unknown error")[:400])
        return r.stdout
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


# -O1 constant views for debug.getconstant(s): O0 signature -> constant descriptors.
# The executed chunk stays -O0; dbgconsts serves this table when the runtime proto
# signature matches, reproducing the optimized constant layout Roblox would use.
O1_CONSTS = {}
O1_LAST_ERR = [None]


def o1_consts_for(sig):
    return O1_CONSTS.get(sig)


def register_o1_constants(plain0, plain1):
    try:
        i0 = B.parse_module(plain0, 0)
        i1 = B.parse_module(plain1, 0)
        if i0["nfun"] != i1["nfun"]:
            O1_LAST_ERR[0] = "nfun mismatch %d vs %d" % (i0["nfun"], i1["nfun"])
            return
        if len(O1_CONSTS) > 50000:
            O1_CONSTS.clear()
        for f0, f1 in zip(i0["funcs"], i1["funcs"]):
            O1_CONSTS[B.proto_signature(f0)] = B.o1_constants(f1)
    except Exception as e:
        O1_LAST_ERR[0] = repr(e)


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
    try:
        register_o1_constants(plain, compile_luau(source, "-O1"))
    except Exception as e:
        O1_LAST_ERR[0] = repr(e)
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


def wrap_source(user_source, token, compat_meta=None):
    """Natively-runnable wrapper: native loadstring + persistent getgenv + bridge I/O."""
    import prelude as P
    if compat_meta is None:
        user_source, compat_meta = C.preprocess(user_source)
    return P.build_wrapper(user_source, token, compat_meta or {}, machine_hwid())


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


def _reserved_addrs():
    """Module addresses held by the bridge's dynamic-loadstring slot."""
    try:
        p = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Haumea", "dyn_slot.json")
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if int(d.get("pid") or 0) != R.PID:
            return set()
        return {int(d.get("addr") or 0)}
    except Exception:
        return set()


def collect_candidates(modules):
    """Fresh (never required) CoreGui ModuleScripts with clear bytecode (mode 1).

    Each successful execution caches the module in Roblox, so it drops out of the
    pool. Priority: jest.config files, then test/storybook helpers, then the rest.
    """
    out = []
    seen = set()
    reserved = _reserved_addrs()

    def consider(mod, path):
        if mod.addr in seen or mod.addr in reserved or mod.cls != "ModuleScript":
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
        for x in cg.children:
            if x.name == "SystemScrim":
                try:
                    return len(x.children) > 0
                except Exception:
                    return False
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
            time.sleep(0.02)
            if u32.GetForegroundWindow() == hwnd:
                focused = True
                break
        if not focused:
            raise RuntimeError("could not focus Roblox window for ESC")
        scan = u32.MapVirtualKeyW(0x1B, 0)
        u32.keybd_event(0x1B, scan, 0, 0)
        time.sleep(0.025)
        u32.keybd_event(0x1B, scan, 2, 0)
        time.sleep(0.04)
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


def toggle_menu(pid, hwnd, want_open, tries=2, settle=0.9, restore_fg=True):
    """Send one ESC at a time until the observed menu state matches want_open.

    The CoreGui menu scrim updates asynchronously after ESC, so each press is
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
            time.sleep(0.03)
            if menu_state() == want_open:
                return True
    return menu_state() == want_open


def ensure_menu_closed(pid, hwnd, rounds=2, tries=3, settle=0.9):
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


def overlay_count():
    """Number of CoreGui FoundationOverlay screens (changes by +-1 on menu toggle)."""
    try:
        cg = read_coregui()
        if cg is None:
            return None
        return sum(1 for x in cg.children if x.name == "FoundationOverlay")
    except Exception:
        return None


def close_menu_observed(pid, hwnd, tries=3, settle=1.2, trace=None):
    """ESC until the observed Roblox menu state is closed.

    Returns True when the CoreGui menu scrim is observed gone (also when the
    menu was already closed on entry, without sending any ESC).
    """
    for _ in range(max(1, tries)):
        st = menu_state()
        if trace is not None:
            trace.append(1 if st is True else (0 if st is False else -1))
        if st is False:
            return True
        if st is None:
            time.sleep(0.05)
            continue
        try:
            send_esc(pid, hwnd, restore_fg=False)
        except Exception:
            time.sleep(0.1)
            continue
        deadline = time.time() + settle
        while time.time() < deadline:
            time.sleep(0.03)
            if menu_state() is False:
                if trace is not None:
                    trace.append(0)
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


DONE_GRACE = 1.5


def inject(pid, source, target_addr, target_name="", token=None, wait_start=5.0, wait_done=8.0, close_menu=True,
           prepared=False, compat_meta=None, prewrapped=False, container=None, done_grace=None):
    t_all = time.time()
    R.set_pid(pid)
    h = R.h
    if not h:
        raise RuntimeError("cannot open Roblox process %d" % pid)
    try:
        d = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Haumea")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "active_pid.txt"), "w", encoding="utf-8") as f:
            f.write(str(pid))
    except OSError:
        pass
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

    if container is None:
        wrapped = source if prewrapped else wrap_source(source, token, compat_meta=compat_meta if prepared else None)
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
        wmem(h, e + 0x18, struct.pack("<Q", new_buf))
        wmem(h, e + 0x28, struct.pack("<Q", len(container)))
        wmem(h, e + 0x30, struct.pack("<Q", len(container) + (orig_s2 - orig_s1)))
        wmem(h, pm.addr + 0x8, struct.pack("<Q", target_addr))
        t_esc = time.time()
        start_found = False
        done_found = False
        raw = msg = None
        # Trigger: ESC opens the Roblox menu, re-requiring the module chain that
        # runs the overwritten target. Each press flips the overlay count by +-1;
        # the direction tells whether the menu just opened or closed, so we can
        # handle a menu that was already open when inject started.
        for attempt in range(4):
            st0 = menu_state()
            try:
                send_esc(pid, hwnd, restore_fg=False)
            except Exception as ex:
                res["esc_err"] = str(ex)
                time.sleep(0.12)
                continue
            t_esc = time.time()
            opened = None
            attempt_deadline = time.time() + 1.8
            while time.time() < attempt_deadline:
                st1 = menu_state()
                if opened is None and st0 is not None and st1 is not None and st1 != st0:
                    opened = st1
                try:
                    cg2 = read_coregui()
                    s, d, raw, msg = find_markers(cg2, token) if cg2 else (None, None, None, None)
                except Exception:
                    s = d = raw = msg = None
                if s is not None:
                    start_found = True
                    res["start_latency"] = time.time() - t_esc
                    break
                if d is not None:
                    start_found = True
                    done_found = True
                    res["start_latency"] = time.time() - t_esc
                    res["done_latency"] = time.time() - t_esc
                    res["err_raw"] = raw
                    res["err_msg"] = msg
                    break
                if opened is False and (time.time() - t_esc) > 0.45:
                    # That ESC closed a menu that was already open; next press opens it.
                    break
                time.sleep(0.02)
            res["attempts"] = attempt + 1
            if start_found or done_found:
                break
            if opened is True:
                # Menu opened but the module did not run; close it before retrying.
                close_menu_observed(pid, hwnd, tries=2)
        if start_found and not done_found:
            # A script that finishes synchronously sets the done marker right
            # after start. Scripts that keep running in their own thread never
            # set it, so don't burn the full wait_done timeout on them: the
            # bootstrap injector passes a full done_grace because the wrapper
            # always reaches the done marker (even on boot errors).
            grace = DONE_GRACE if done_grace is None else max(0.05, float(done_grace))
            done_deadline = time.time() + max(0.5, wait_done)
            grace_deadline = time.time() + grace
            while time.time() < done_deadline and time.time() < grace_deadline:
                try:
                    cg2 = read_coregui()
                    s2, d2, raw2, msg2 = find_markers(cg2, token) if cg2 else (None, None, None, None)
                except Exception:
                    d2 = None
                if d2 is not None:
                    done_found = True
                    res["done_latency"] = time.time() - t_esc
                    res["err_raw"] = raw2
                    res["err_msg"] = msg2
                    break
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
                # Let the toggle land (the ESC that ran the script also opened
                # the menu; the scrim may appear a beat after the marker), then
                # close it and confirm the observed menu state.
                time.sleep(0.08)
                mtrace = []
                res["menu_closed"] = close_menu_observed(pid, hwnd, trace=mtrace)
                res["menu_trace"] = mtrace[:40]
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
