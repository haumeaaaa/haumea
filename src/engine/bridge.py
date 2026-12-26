# Haumea Bridge - loopback service backing the executor filesystem/clipboard APIs.
# Started detached by the engine; persists for the user session on 127.0.0.1.
import base64
import ctypes
import ctypes.wintypes as wt
import hashlib
import http.server
import json
import os
import secrets
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

DATA_ROOT = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Haumea")
WORKSPACE = os.path.join(DATA_ROOT, "workspace")
TOKEN_FILE = os.path.join(DATA_ROOT, "bridge.token")
ACTIVE_PID_FILE = os.path.join(DATA_ROOT, "active_pid.txt")
SLOT_FILE = os.path.join(DATA_ROOT, "dyn_slot.json")
PORT = int(os.environ.get("HAUMEA_BRIDGE_PORT", "47821"))
HOST = "127.0.0.1"
TOKEN = ""
_DYN_SLOT = {}
_DYN_LOCK = threading.Lock()


def _place_id(place):
    """Compare only the place id: the runtime sends '<placeId>|...' or '<placeId>-<jobId>'."""
    s = str(place or "")
    if not s:
        return ""
    return s.replace("|", "-", 1).split("-", 1)[0]
_HUB_CACHE = {"pid": 0, "first": "", "last": "", "gen": "", "array": 0, "table": 0}
_HUB_WARM = {"pid": 0}
_HUB_LOCATE_LOCK = threading.Lock()
_HUB_LOCATED = {}
_HUB_STATE_FILE = os.path.join(DATA_ROOT, "hub_state.json")
_HUB_MARKER_FILE = os.path.join(WORKSPACE, "hub_marker.txt")
_HOOK_BACKUPS = {}
_HOOK_BACKUPS_PID = 0
_SUSPEND_HOOK_WRITES = os.environ.get("HAUMEA_SUSPEND_HOOK_WRITES", "0") == "1"


_DBG_VERBOSE = os.environ.get("HAUMEA_BRIDGE_VERBOSE", "0") == "1"
_DBG_MAX = 4 * 1024 * 1024
_DBG_LOCK = threading.Lock()


def _dbg(line, verbose=False):
    if verbose and not _DBG_VERBOSE:
        return
    try:
        path = os.path.join(DATA_ROOT, "bridge_dbg.log")
        with _DBG_LOCK:
            try:
                if os.path.getsize(path) > _DBG_MAX:
                    with open(path, "r+b") as fh:
                        fh.truncate(0)
            except OSError:
                pass
            with open(path, "a", encoding="utf-8") as f:
                f.write("%.3f %s\n" % (time.time(), line))
    except Exception:
        pass
_CONN_SUSPENDED = {}
_GC_SCAN = {"id": 0, "pid": 0, "blob": b"", "count": 0}
_GC_SCANS = {}
_OPDECODE_CACHE = {"pid": 0, "tbl": None}
_OPCODE_DECODE_RVA = 0x77EBEC0  # 52ce: 256-byte stored-opcode -> Lua opcode map
_GVM = {"pid": 0, "gp": 0, "thr": 0, "ts": 0.0, "env_clos": {}, "env_inst": {}, "inst_envs": {},
        "primary": {}, "proto_clos": {}, "all_clos": [], "threads": [], "unmapped": []}
_GVM_TTL = 1.5
_UDD = {}
_TABLERO = {}
_STACK_LAYOUT_FILE = os.path.join(DATA_ROOT, "stack_layout.json")
HUB_SIZE = 256
HUB_SLOT_FIRST = 1
HUB_SLOT_GEN = 2
HUB_SLOT_SELF = 7
HUB_SLOT_OUT = 200
HUB_SLOT_OUT_MAX = 40
HUB_SLOT_FN = 250
HUB_SLOT_VAL = 251
HUB_SLOT_HOOK = 252
HUB_SLOT_ROOT = 253


def _dyn_engine():
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (os.path.join(DATA_ROOT, "app", "engine"), here):
        if d not in sys.path:
            sys.path.insert(0, d)
        v = os.path.join(d, "vendor")
        if v not in sys.path:
            sys.path.insert(0, v)


def _dyn_lsc(source, place=""):
    with _DYN_LOCK:
        return _dyn_lsc_locked(source, place)


def _dyn_lsc_locked(source, place=""):
    """Compile Luau source on the host and patch it into a fresh CoreGui module slot."""
    _dyn_engine()
    import namaka as N
    src = source.decode("utf-8", "replace") if isinstance(source, (bytes, bytearray)) else str(source or "")
    if not src.strip():
        raise ValueError("empty source")
    container, _enc = N.build_container(src)
    return _dyn_stage_locked(container, place)


def _dyn_stage_locked(container, place=""):
    """Patch a precompiled bytecode container into the dyn module slot. Lock held by caller."""
    _dyn_engine()
    import namaka as N
    import kuiper as R
    try:
        with open(ACTIVE_PID_FILE, "r", encoding="utf-8") as f:
            pid = int(f.read().strip() or "0")
    except Exception:
        pid = 0
    if not pid:
        raise RuntimeError("no active pid")
    slot = _DYN_SLOT
    place_key = _place_id(place)
    if slot.get("pid") != pid or (place_key and slot.get("place") and _place_id(slot.get("place")) != place_key):
        slot.clear()
    if not slot.get("addr"):
        try:
            with open(SLOT_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if (int(saved.get("pid") or 0) == pid and saved.get("addr") and
                    saved.get("e") and saved.get("s1") is not None and saved.get("s2") is not None and
                    saved.get("buf") is not None and
                    (not place_key or not saved.get("place") or _place_id(saved.get("place")) == place_key)):
                slot.update(pid=pid, addr=int(saved["addr"]), e=int(saved["e"]),
                            buf=int(saved["buf"]), s1=int(saved["s1"]), s2=int(saved["s2"]),
                            path=saved.get("path") or "", name=saved.get("name") or "",
                            place=saved.get("place") or place)
        except Exception:
            pass
    R.set_pid(pid)
    if not R.h:
        raise RuntimeError("cannot open Roblox process %d" % pid)
    if not slot.get("addr"):
        _dm, _cg, modules, _pm = N.resolve_objects()
        cands = N.collect_candidates(modules)
        if not cands:
            raise RuntimeError("no fresh ModuleScript targets left")
        cand = cands[-1]
        e, rec = N.read_e(cand["addr"])
        if len(rec) < 0x48:
            raise RuntimeError("short embedded record")
        orig_buf, _op, orig_s1, orig_s2, _os3 = struct.unpack_from("<QQQQQ", rec, 0x18)
        rel = cand["path"]
        if rel.startswith("Modules/"):
            rel = rel[len("Modules/"):]
        slot.update(pid=pid, addr=cand["addr"], e=e, buf=int(orig_buf),
                    s1=int(orig_s1), s2=int(orig_s2),
                    path="RobloxGui/Modules/" + rel, name=cand["name"], place=place)
        try:
            with open(SLOT_FILE, "w", encoding="utf-8") as f:
                json.dump({"pid": pid, "place": place, "addr": cand["addr"], "path": slot["path"],
                           "name": slot["name"], "e": int(e), "buf": int(orig_buf),
                           "s1": int(orig_s1), "s2": int(orig_s2)}, f)
        except OSError:
            pass
    # Each compile gets its own remote buffer: closures returned by earlier
    # debug.loadmodule calls keep pointing at their own bytecode.
    buf = N.k32.VirtualAllocEx(R.h, None, len(container), 0x3000, 0x04)
    if not buf:
        raise OSError("VirtualAllocEx failed")
    buf = int(buf)
    N.wmem(R.h, buf, container)
    if R.rmem(buf, len(container)) != container:
        raise RuntimeError("remote write verification failed")
    e = slot["e"]
    N.wmem(R.h, e + 0x18, struct.pack("<Q", buf))
    N.wmem(R.h, e + 0x28, struct.pack("<Q", len(container)))
    N.wmem(R.h, e + 0x30, struct.pack("<Q", len(container) + (slot["s2"] - slot["s1"])))
    return slot["path"]


def _dyn_restore():
    """Put the original embedded bytecode record back right after loadmodule, so
    Roblox's own require of the slot module never executes our chunk."""
    with _DYN_LOCK:
        slot = _DYN_SLOT
        try:
            with open(ACTIVE_PID_FILE, "r", encoding="utf-8") as f:
                pid = int(f.read().strip() or "0")
        except Exception:
            pid = 0
        if (not pid or slot.get("pid") != pid or not slot.get("addr")
                or slot.get("buf") is None or slot.get("s1") is None or slot.get("s2") is None):
            return "0"
        import namaka as N
        import kuiper as R
        R.set_pid(pid)
        if not R.h:
            return "0"
        e = int(slot["e"])
        N.wmem(R.h, e + 0x18, struct.pack("<Q", int(slot["buf"])))
        N.wmem(R.h, e + 0x28, struct.pack("<Q", int(slot["s1"])))
        N.wmem(R.h, e + 0x30, struct.pack("<Q", int(slot["s2"])))
        return "1"


def ensure_token():
    os.makedirs(DATA_ROOT, exist_ok=True)
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            t = f.read().strip()
        if len(t) >= 16:
            return t
    except OSError:
        pass
    t = secrets.token_hex(16)
    try:
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(t)
    except OSError:
        pass
    return t


def port_token():
    return PORT, ensure_token()


def hub_markers():
    """Stable marker strings embedded in the Lua hub table. Kept across prelude
    rebuilds so the bridge's cached hub address survives reinjection in the same
    Roblox process."""
    os.makedirs(WORKSPACE, exist_ok=True)
    try:
        with open(_HUB_MARKER_FILE, "r", encoding="utf-8") as f:
            lines = [x.strip() for x in f.read().splitlines() if x.strip()]
        if len(lines) >= 2 and lines[0].startswith("HUBZ_") and lines[1].startswith("HUBE_"):
            return lines[0], lines[1]
    except OSError:
        pass
    first = "HUBZ_" + secrets.token_hex(8)
    last = "HUBE_" + secrets.token_hex(8)
    with open(_HUB_MARKER_FILE, "w", encoding="utf-8") as f:
        f.write(first + "\n" + last + "\n")
    return first, last


def _hx_active_pid():
    try:
        with open(ACTIVE_PID_FILE, "r", encoding="utf-8") as f:
            return int(f.read().strip() or "0")
    except Exception:
        return 0


def _hx_state_load():
    try:
        with open(_HUB_STATE_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {}


def _hx_state_save(d):
    try:
        with open(_HUB_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f)
    except OSError:
        pass


def _warm_hub_async():
    """Locate the Lua hub in the background so the first /hx request does not pay the scan."""
    try:
        pid = _hx_active_pid()
        if not pid or (_HUB_CACHE.get("pid") == pid and _HUB_CACHE.get("array")):
            return
        if _HUB_WARM.get("pid") == pid:
            return
        _HUB_WARM["pid"] = pid

        def work():
            try:
                first, last = hub_markers()
                res = _hub_locate(pid, None, first, last)
                if not res:
                    return
                arr, table, gen = res
                with _DYN_LOCK:
                    if _HUB_CACHE.get("pid") == pid and _HUB_CACHE.get("array"):
                        return
                    _HUB_CACHE.update(pid=pid, first=first, last=last, gen=gen, array=arr, table=table)
                    _hx_state_save({"pid": pid, "first": first, "last": last, "gen": gen,
                                    "array": arr, "table": table})
            except Exception:
                pass
            finally:
                if _HUB_WARM.get("pid") == pid:
                    _HUB_WARM["pid"] = 0

        threading.Thread(target=work, daemon=True).start()
    except Exception:
        pass


def _hub_locate(pid, gen, first, last):
    """Single-flight hub discovery shared by the warm thread and /hx requests.

    Serialized through _HUB_LOCATE_LOCK so the background warm-up and an /hx
    request never scan the process at the same time (the request waits for the
    warm thread's result instead of starting a second scan). Tries the game VM
    GC heap first (~0.3s) and falls back to the private-region marker scan.
    Returns (array, table, gen) or None.
    """
    key = (pid, first, last)
    c = _HUB_LOCATED.get(key)
    if c and c.get("array") and (gen is None or c.get("gen") == gen):
        return int(c["array"]), int(c["table"]), c.get("gen") or ""
    with _HUB_LOCATE_LOCK:
        c = _HUB_LOCATED.get(key)
        if c and c.get("array") and (gen is None or c.get("gen") == gen):
            return int(c["array"]), int(c["table"]), c.get("gen") or ""
        _dyn_engine()
        import kuiper as R
        import luau_heap as H
        if R.PID != pid or not R.h:
            R.set_pid(pid)
        if not R.h:
            return None
        t0 = time.time()
        res = None
        try:
            for gp in _vm_gps(R, H):
                res = H.find_hub_in_gc(gp, first, last, gen=gen, hub_size=HUB_SIZE)
                if res:
                    break
        except Exception as ex:
            _dbg("hub gc locate err " + str(ex).replace("\n", " "))
            res = None
        if res:
            _dbg("hub gc locate array=%#x gen=%s dt=%.3f" % (int(res["array"]), res.get("gen") or "?", time.time() - t0))
        else:
            res = H.discover_hub(first, last, hub_size=HUB_SIZE, gen=gen)
            _dbg("hub pattern locate array=%s dt=%.3f" % (
                ("%#x" % int(res["array"])) if res else "none", time.time() - t0))
        if not res:
            return None
        arr = int(res["array"])
        g = res.get("gen") or ""
        if not g:
            tv = H.read_tvalue(_hx_slot_addr(arr, HUB_SLOT_GEN))
            g = H.read_tstring(tv["value"]) if tv and tv["tt"] == H.TT_STRING else ""
        g = g or ""
        table = _hx_validate(R, H, arr, first, last, g)
        if not table:
            _dbg("hub locate validation failed array=%#x" % arr)
            return None
        _HUB_LOCATED[key] = {"array": arr, "table": table, "gen": g}
        return arr, table, g


def _hx_slot_addr(hub_array, index):
    if index < 1 or index > HUB_SIZE:
        raise ValueError("slot out of range: %d" % index)
    return hub_array + (index - 1) * 16


def _hx_validate(R, H, array, first, last, gen):
    """Return the hub table pointer when the candidate array carries our markers."""
    try:
        tv1 = H.read_tvalue(_hx_slot_addr(array, HUB_SLOT_FIRST))
        if not tv1 or tv1["tt"] != H.TT_STRING or H.read_tstring(tv1["value"]) != first:
            return 0
        tv2 = H.read_tvalue(_hx_slot_addr(array, HUB_SIZE))
        if not tv2 or tv2["tt"] != H.TT_STRING or H.read_tstring(tv2["value"]) != last:
            return 0
        if gen:
            tv3 = H.read_tvalue(_hx_slot_addr(array, HUB_SLOT_GEN))
            if not tv3 or tv3["tt"] != H.TT_STRING or H.read_tstring(tv3["value"]) != gen:
                return 0
        tvs = H.read_tvalue(_hx_slot_addr(array, HUB_SLOT_SELF))
        if not tvs or tvs["tt"] != H.TT_TABLE:
            return 0
        table = H.read_table(tvs["value"])
        if not table or table["array"] != array:
            return 0
        return tvs["value"]
    except Exception:
        return 0


def _hist_groups(groups):
    h = {}
    for grp in groups:
        for _idx, tt in grp["items"]:
            h[tt] = h.get(tt, 0) + 1
    return " ".join("%d:%d" % (k, v) for k, v in sorted(h.items()))


def _hub_auto_gcstop(R, H, array):
    """Safety net: force gcdisabled=1 on the hub VM global state.

    The hub collector must never traverse hub tables that carry game-VM object
    pointers. The prelude tries to stop it at boot; if that failed (or a script
    re-enabled it), re-apply it on every hx call. Set HAUMEA_ALLOW_HUB_GC=1 to
    keep it running for experiments.
    """
    try:
        thr = H.read_tvalue(_hx_slot_addr(array, 16))
        if not thr or thr["tt"] != H.TT_THREAD:
            return 0
        gp = H.read_u64(thr["value"] + 0x20)
        if not gp:
            return 0
        cur = H.read(gp + H.GLOBAL_GCDISABLED_OFFSET, 1)
        if not cur:
            return 0
        if cur[0] == 0:
            if H.write(gp + H.GLOBAL_GCDISABLED_OFFSET, b"\x01"):
                _dbg("hub auto gcstop gp=%#x" % gp)
                return 1
        return 0
    except Exception:
        return 0


def _hx_resolve_locked(R, H, gen, first, last):
    global _HOOK_BACKUPS_PID
    pid = _hx_active_pid()
    if not pid:
        raise RuntimeError("no active pid")
    if _HOOK_BACKUPS_PID != pid:
        _HOOK_BACKUPS.clear()
        _HOOK_BACKUPS_PID = pid
    if R.PID != pid or not R.h:
        R.set_pid(pid)
    if not R.h:
        raise RuntimeError("cannot open process %d" % pid)
    c = _HUB_CACHE
    if c.get("pid") == pid and c.get("first") == first and c.get("last") == last and c.get("gen") == gen:
        table = _hx_validate(R, H, int(c.get("array") or 0), first, last, gen)
        if table:
            c["table"] = table
            return int(c["array"]), table
    st = _hx_state_load()
    if (int(st.get("pid") or 0) == pid and st.get("first") == first and
            st.get("last") == last and st.get("gen") == gen and st.get("array")):
        arr = int(st["array"])
        table = _hx_validate(R, H, arr, first, last, gen)
        if table:
            c.update(pid=pid, first=first, last=last, gen=gen, array=arr, table=table)
            return arr, table
    res = _hub_locate(pid, gen, first, last)
    if not res:
        raise RuntimeError("no hub found for pid %d" % pid)
    arr, table, _g = res
    c.update(pid=pid, first=first, last=last, gen=gen, array=arr, table=table)
    _hx_state_save({"pid": pid, "first": first, "last": last, "gen": gen,
                    "array": arr, "table": table})
    return arr, table


def _stack_layout_load():
    try:
        with open(_STACK_LAYOUT_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and d.get("ci_stride") and d.get("thread_ci_off") is not None:
            return d
    except Exception:
        pass
    return {}


def _stack_find_frame(H, lay, L, W):
    stride = int(lay["ci_stride"])
    ci = H.read_u64(L + int(lay["thread_ci_off"]))
    func_off = int(lay["ci_func_off"])
    steps = 0
    while ci and ci >= 0x10000 and steps < 512:
        fp = H.read_u64(ci + func_off)
        if fp:
            tv = H.read_tvalue(fp)
            if tv and tv["tt"] == H.TT_FUNCTION and tv["value"] == W:
                return ci
        ci -= stride
        steps += 1
    return 0


_TVALUE_GC_TT = frozenset((5, 6, 7, 8, 9, 10, 14, 15))


def _tvalue_sane(H, raw):
    """Return True when a raw 16-byte TValue can be exposed to the hub VM."""
    if not raw or len(raw) != 16:
        return False
    tt = struct.unpack_from("<I", raw, 12)[0]
    if tt in (H.TT_NIL, H.TT_BOOL, H.TT_LIGHTUSERDATA, H.TT_NUMBER, H.TT_VECTOR):
        return True
    if tt not in _TVALUE_GC_TT:
        return False
    v = struct.unpack_from("<Q", raw, 0)[0]
    if v < 0x10000:
        return False
    h = H.read(v, 8)
    if not h or h[0] != tt:
        return False
    if tt == H.TT_STRING:
        hs = H.read(v, 0x18)
        if not hs:
            return False
        ln = struct.unpack_from("<I", hs, 0x14)[0]
        if ln > (1 << 20):
            return False
        if ln and H.read(v + 0x18, ln) is None:
            return False
    return True


def _vm_find_tstring(H, gp, needle):
    """Find a TString with `needle` bytes in the GC heap of the VM `gp`."""
    if not gp or needle is None:
        return 0
    ln = len(needle)
    try:
        for page in H.iter_gco_pages(gp):
            addr = page["addr"]
            ps, bs, busy = page["pageSize"], page["blockSize"], page["busy"]
            if busy <= 0 or ps > 0x200000 or bs > 0x10000 or bs < 0x18 + ln:
                continue
            nblocks = (ps - H.PAGE_HEADER_SIZE) // bs
            if nblocks <= 0 or nblocks > 20000:
                continue
            data = H.read(addr + H.PAGE_HEADER_SIZE, nblocks * bs)
            if data is None or len(data) != nblocks * bs:
                continue
            p2 = H.parse_page_header(addr, H.read(addr, H.PAGE_HEADER_SIZE))
            if not p2 or H._page_sig(p2) != H._page_sig(page):
                continue
            full = busy >= nblocks and not page["freeList"] and page["freeNext"] < 0
            mask = None if full else H._page_free_mask(page, data, nblocks)
            for idx in range(nblocks):
                off = idx * bs
                if data[off] != H.GC_STRING:
                    continue
                if mask is not None and mask[idx]:
                    continue
                if struct.unpack_from("<I", data, off + 0x14)[0] != ln:
                    continue
                if data[off + 0x18:off + 0x18 + ln] != needle:
                    continue
                return addr + H.PAGE_HEADER_SIZE + off
    except Exception:
        return 0
    return 0


def _stack_tv_for_vm(H, L, tv):
    """Translate a hub TValue into the target thread's VM before writing a slot.

    Strings are interned per Luau state: a hub TString pointer written into a
    game-VM stack slot never matches the script's own string constants (pointer
    equality) and is invalid for the game collector. Swap it for the equivalent
    TString from the target VM heap when one exists.
    """
    if not tv or tv["tt"] != H.TT_STRING:
        return None
    sb = H.read_tstring_bytes(tv["value"])
    if sb is None:
        return None
    tgp = H.read_u64(L + 0x20)
    if not tgp or not _gvm_gp_ok(H, tgp, L):
        return None
    gts = _vm_find_tstring(H, tgp, sb)
    if not gts or gts == tv["value"]:
        return None
    return H.encode_tvalue({"tt": H.TT_STRING, "value": gts})


def _conn_unlink(H, graph, nd):
    """Remove a signal Node from its Graph doubly-linked list."""
    node = nd["addr"]
    prev = nd["prev_raw"] & ~7
    nxt = nd["next"]
    ok = True
    if prev:
        ok = H.write(prev + 0x10, struct.pack("<Q", nxt)) and ok
    else:
        ok = H.write(graph + 8, struct.pack("<Q", nxt)) and ok
    if nxt:
        nb = H.read_u64(nxt + 0x18)
        if nb is None:
            return False
        ok = H.write(nxt + 0x18, struct.pack("<Q", (nb & 7) | prev)) and ok
    return ok


def _conn_env_foreign(H, fn_addr, smt_addr=0, genv_addr=0, penv_addr=0):
    """ForeignState: the callback closure lives in a game/Core script env
    (not one of the executor's envs: script envs sharing __haumea_script_env_mt,
    genv, the prelude env, or C globals with no env metatable)."""
    ci = H.read_closure(fn_addr)
    if not ci:
        return True
    env = ci.get("env") or 0
    if not env:
        return False
    if genv_addr and env == genv_addr:
        return False
    if penv_addr and env == penv_addr:
        return False
    t = H.read_table(env)
    if not t:
        return True
    mt = t.get("metatable") or 0
    if not mt:
        return False
    if smt_addr and mt == smt_addr:
        return False
    return True


def _conn_insert_head(H, graph, node, flags):
    """Insert a detached Node at the head of its Graph list."""
    head = H.read_u64(graph + 8)
    if head is None:
        return False
    ok = H.write(node + 0x10, struct.pack("<Q", head))
    ok = H.write(node + 0x18, struct.pack("<Q", flags)) and ok
    ok = H.write(node + 0x20, struct.pack("<Q", graph)) and ok
    if head:
        hb = H.read_u64(head + 0x18)
        if hb is None:
            return False
        ok = H.write(head + 0x18, struct.pack("<Q", (hb & 7) | node)) and ok
    ok = H.write(graph + 8, struct.pack("<Q", node)) and ok
    return ok


def _proto_const_sig(H, ph, kptr, sizek):
    """Signature of a live Proto header + O0 constant table, matching luau_codec.proto_signature.
    Header bytes: [3]=is_vararg [4]=maxstacksize [5]=nups [6]=flags [7]=numparams."""
    if sizek > 4096 or (sizek and not kptr):
        raise RuntimeError("bad constant table")
    toks = []
    for i in range(sizek):
        raw = H.read(kptr + i * 16, 16)
        if not raw or len(raw) != 16:
            raise RuntimeError("cannot read constant %d" % i)
        tt = struct.unpack_from("<i", raw, 12)[0]
        if tt == H.TT_NIL:
            toks.append("n")
        elif tt == H.TT_BOOL:
            toks.append("b1" if struct.unpack_from("<Q", raw, 0)[0] else "b0")
        elif tt == H.TT_NUMBER:
            toks.append("d" + raw[:8].hex())
        elif tt == H.TT_STRING:
            sb = H.read_tstring_bytes(struct.unpack_from("<Q", raw, 0)[0])
            if sb is None:
                raise RuntimeError("unreadable constant string")
            toks.append("s" + sb.hex())
        elif tt == H.TT_TABLE:
            toks.append("t")
        elif tt == H.TT_FUNCTION:
            toks.append("f")
        elif tt == H.TT_VECTOR:
            toks.append("v")
        else:
            toks.append("x%d" % tt)
    head = "%d:%d:%d:%d:%d|%d|" % (ph[5], ph[7], ph[3], ph[4], ph[6], sizek)
    return head + ";".join(toks)


def _gvm_gp_ok(H, gp, thr=0):
    """Validate a candidate global_State: header bytes, main-thread back-pointer
    and the allgc pages list head."""
    if not gp or gp < 0x10000000000:
        return False
    hd = H.read(gp, 0x20)
    if not hd or len(hd) < 0x20:
        return False
    thresh, total = struct.unpack_from("<QQ", hd, 0)
    dis, state, cw = hd[0x10], hd[0x11], hd[0x12]
    if dis > 1 or state > 4 or (cw & 3) not in (1, 2) or cw > 0x1F:
        return False
    if thresh < 0x100 or thresh > (1 << 42) or total > (1 << 42):
        return False
    mt = H.read_u64(gp + H.GLOBAL_MAINTHREAD_OFFSET)
    if not mt:
        return False
    th = H.read(mt, 0x28)
    if not th or len(th) < 0x28 or th[0] != H.TT_THREAD:
        return False
    if struct.unpack_from("<Q", th, 0x20)[0] != gp:
        return False
    if thr and thr != mt:
        tg = H.read_u64(thr + 0x20)
        if tg != gp:
            return False
    pages = H.read_u64(gp + H.GLOBAL_ALLGCOPAGES_OFFSET)
    if pages:
        if pages < 0x10000000000 or H.read(pages, 8) is None:
            return False
    return True


_GVM_GP_CACHE = {"pid": 0, "gp": 0, "thr": 0}


def _gvm_gp(R, H):
    """Resolve the game VM global_State via ScriptContext and its main thread."""
    c = _GVM_GP_CACHE
    if c.get("pid") == R.PID and c.get("gp") and _gvm_gp_ok(H, c["gp"], c.get("thr") or 0):
        return c["gp"], c.get("thr") or 0
    dm = R.get_datamodel()
    sc = None
    for ch in dm.children:
        if ch.cls == "ScriptContext":
            sc = ch
            break
    if sc is None:
        return 0, 0

    def _rq(a):
        if not a:
            return 0
        return H.read_u64(a) or 0

    def _thread_ok(thr):
        if not thr or thr < 0x10000000000:
            return 0
        th = H.read(thr, 1)
        if not th or th[0] != H.TT_THREAD:
            return 0
        gp = H.read_u64(thr + 0x20)
        if not gp:
            return 0
        if not _gvm_gp_ok(H, gp, thr):
            return 0
        return gp

    def _hit(thr):
        gp = _thread_ok(thr)
        if gp:
            c.update(pid=R.PID, gp=gp, thr=thr)
        return gp

    # 52ce (validated in production): ScriptContext+0x1D8/0x1E0 hold a scheduler
    # struct whose +0x00 is the VM main lua_State (tt=9), whose +0x20 is the
    # game global_State. The older +0x278/+0x2C0 holder chain is unstable.
    for off in (0x1D8, 0x1E0):
        x = _rq(sc.addr + off)
        if x:
            gp = _hit(_rq(x))
            if gp:
                return gp, c["thr"]
    for off in (0x278, 0x2C0):
        holder = _rq(sc.addr + off)
        if holder:
            gp = _hit(_rq(holder + 0x70))
            if gp:
                return gp, c["thr"]
    # Bounded fallback: scan ScriptContext fields and one level of targets.
    raw = H.read(sc.addr, 0x900)
    if raw:
        cands = []
        for o in range(0, len(raw) - 7, 8):
            v = struct.unpack_from("<Q", raw, o)[0]
            if 0x10000000000 < v < 0x40000000000:
                cands.append(v)
        for v in cands[:512]:
            gp = _hit(v)
            if gp:
                return gp, c["thr"]
        for v in cands[:256]:
            blk = H.read(v, 0x300)
            if not blk:
                continue
            for o in range(0, len(blk) - 7, 8):
                w = struct.unpack_from("<Q", blk, o)[0]
                if 0x10000000000 < w < 0x40000000000 and w != v:
                    gp = _hit(w)
                    if gp:
                        return gp, c["thr"]
    return 0, 0


_VM_GPS_CACHE = {"pid": 0, "ts": 0.0, "gps": []}


def _vm_gps(R, H):
    """Validate every Luau global_State reachable from ScriptContext.

    Roblox runs CoreGui/CoreScripts in a separate VM from the game script VM
    resolved by _gvm_gp(); the hub table created by the injected CoreGui module
    lives in the CoreScript VM's GC heap, not in the game VM's. Enumerates the
    lua_States reachable from ScriptContext fields (directly, through a
    scheduler struct, or one pointer level down) and keeps the validated
    global_States. Cached briefly per pid.
    """
    c = _VM_GPS_CACHE
    if c.get("pid") == R.PID and c.get("gps") and time.time() - c.get("ts", 0.0) < _GVM_TTL:
        if all(_gvm_gp_ok(H, gp) for gp in c["gps"]):
            return list(c["gps"])
    dm = R.get_datamodel()
    sc = None
    for ch in dm.children:
        if ch.cls == "ScriptContext":
            sc = ch
            break
    if sc is None:
        return []
    gps = []

    def add(gp):
        if gp and gp not in gps:
            gps.append(gp)

    def thread_gp(thr):
        if not thr or thr < 0x10000000000:
            return 0
        b = H.read(thr, 0x28)
        if not b or len(b) < 0x28 or b[0] != H.TT_THREAD:
            return 0
        gp = struct.unpack_from("<Q", b, 0x20)[0]
        if gp and _gvm_gp_ok(H, gp, thr):
            return gp
        return 0

    for off, inner in ((0x1D8, 0x0), (0x1E0, 0x0), (0x278, 0x70), (0x2C0, 0x70)):
        holder = H.read_u64(sc.addr + off)
        if holder:
            add(thread_gp(H.read_u64(holder + inner)))
    raw = H.read(sc.addr, 0x900)
    if raw:
        cands = []
        for o in range(0, len(raw) - 7, 8):
            v = struct.unpack_from("<Q", raw, o)[0]
            if 0x10000000000 < v < 0x40000000000:
                cands.append(v)
        for v in cands[:512]:
            add(thread_gp(v))
        for v in cands[:256]:
            blk = H.read(v, 0x200)
            if not blk:
                continue
            for o in range(0, len(blk) - 7, 8):
                w = struct.unpack_from("<Q", blk, o)[0]
                if 0x10000000000 < w < 0x40000000000 and w != v:
                    add(thread_gp(w))
    c.update(pid=R.PID, ts=time.time(), gps=gps)
    return list(gps)


_GVM_STRT_CACHE = {"pid": 0, "gp": 0, "strt": None}


def _gvm_strt(R, H, gp):
    """Resolve the game VM stringtable {hash_ptr, nuse, size} inside global_State."""
    c = _GVM_STRT_CACHE
    if c.get("pid") == R.PID and c.get("gp") == gp and c.get("strt"):
        return c["strt"]
    if not gp:
        return None
    span = 0x800
    buf = H.read(gp, span)
    if not buf:
        return None
    best = None
    for off in range(0, span - 16, 8):
        hp = struct.unpack_from("<Q", buf, off)[0]
        nuse, size = struct.unpack_from("<ii", buf, off + 8)
        if hp < 0x10000 or size <= 0 or size > (1 << 20) or size < 4:
            continue
        if (size & (size - 1)) != 0:
            continue
        if nuse < 0 or nuse > size:
            continue
        nb = min(size, 256)
        arrp = H.read(hp, nb * 8)
        if not arrp:
            continue
        nz = 0
        okc = 0
        for i in range(nb):
            t = struct.unpack_from("<Q", arrp, i * 8)[0]
            if not t:
                continue
            nz += 1
            hd = H.read(t, 0x18)
            if hd and hd[0] == H.GC_STRING and struct.unpack_from("<I", hd, 0x14)[0] < (1 << 20):
                okc += 1
        if nz >= 1 and okc == nz:
            if best is None or nuse > best["nuse"]:
                best = {"off": off, "hashp": hp, "nuse": nuse, "size": size, "gp": gp}
    if best:
        c.update(pid=R.PID, gp=gp, strt=best)
    return best


def _gvm_scan(R, H, gp, force=False):
    """Scan the game VM heap for Lua closures, map environments to Instances and
    pick a stable primary env per Instance."""
    if (not force and _GVM["pid"] == R.PID and _GVM["gp"] == gp and _GVM["ts"]
            and time.time() - _GVM["ts"] < _GVM_TTL):
        return _GVM
    env_clos = {}
    env_inst = {}
    inst_envs = {}
    proto_clos = {}
    all_clos = []
    threads = []
    groups = []
    for _ in range(8):
        groups, _tot = H.gc_scan_candidates(gp, mode=0)
        if groups:
            break
        time.sleep(0.03)
    for grp in groups:
        addr, ps, bs, nb = grp["addr"], grp["ps"], grp["bs"], grp["nblocks"]
        hd = H.read(addr, H.PAGE_HEADER_SIZE)
        pg = H.parse_page_header(addr, hd) if hd else None
        if not pg or pg["pageSize"] != ps or pg["blockSize"] != bs or pg["busy"] <= 0:
            continue
        data = H.read(addr + H.PAGE_HEADER_SIZE, nb * bs)
        if not data or len(data) != nb * bs:
            continue
        mask = H._page_free_mask(pg, data, nb)
        base = addr + H.PAGE_HEADER_SIZE
        for idx, tt in grp["items"]:
            if idx >= nb or mask[idx]:
                continue
            o = idx * bs
            if data[o] != tt:
                continue
            a = base + o
            if tt == H.TT_FUNCTION and not data[o + 5]:
                env = struct.unpack_from("<Q", data, o + 16)[0]
                proto = struct.unpack_from("<Q", data, o + 24)[0]
                env_clos.setdefault(env, []).append((a, proto))
                proto_clos.setdefault(proto, []).append(a)
                all_clos.append(a)
            elif tt == H.TT_THREAD:
                threads.append(a)
    for env in env_clos:
        rf = H.table_find(env, b"script")
        if rf and rf["val"]["tt"] == H.TT_USERDATA:
            ud = rf["val"]["value"]
            hd = H.read(ud, 0x20)
            if hd and len(hd) >= 0x18 and hd[3] == 0x1A and struct.unpack_from("<I", hd, 4)[0] == 16:
                inst = struct.unpack_from("<Q", hd, 0x10)[0]
                if inst:
                    env_inst[env] = inst
                    inst_envs.setdefault(inst, []).append(env)
    prev = (_GVM.get("primary") or {}) if _GVM.get("pid") == R.PID else {}
    primary = {}
    for inst, envs in inst_envs.items():
        pe = prev.get(inst)
        if pe in envs:
            primary[inst] = pe
            continue
        best = None
        for env in envs:
            score = (len(env_clos.get(env, [])), -env)
            if best is None or score > best[0]:
                best = (score, env)
        primary[inst] = best[1]
    unmapped = [e for e in env_clos if e not in env_inst]
    _GVM.update(pid=R.PID, gp=gp, ts=time.time(), env_clos=env_clos, env_inst=env_inst,
                inst_envs=inst_envs, primary=primary, proto_clos=proto_clos,
                all_clos=all_clos, threads=threads, unmapped=unmapped)
    return _GVM


def _gvm_main_closure(H, cls_list):
    """Pick the script entry closure: the proto that is not a child of any other
    proto in the same environment."""
    if not cls_list:
        return 0, 0
    protos = {}
    for ca, pa in cls_list:
        if pa:
            protos.setdefault(pa, ca)
    if not protos:
        return 0, 0
    if len(protos) == 1:
        pa = next(iter(protos))
        return protos[pa], pa
    children = set()
    for pa in protos:
        ph = H.read(pa, 0xb8)
        if not ph or ph[0] != H.GC_PROTO:
            continue
        pptr = struct.unpack_from("<Q", ph, 0x18)[0]
        sizep = struct.unpack_from("<I", ph, 0xb4)[0]
        if pptr and 0 < sizep <= 4096:
            raw = H.read(pptr, sizep * 8)
            if raw:
                for i in range(sizep):
                    children.add(struct.unpack_from("<Q", raw, i * 8)[0])
    roots = [pa for pa in protos if pa not in children]
    cand = roots if roots else list(protos.keys())
    if len(cand) == 1:
        return protos[cand[0]], cand[0]
    best = None
    for pa in cand:
        ph = H.read(pa, 0xb8)
        if not ph or ph[0] != H.GC_PROTO:
            continue
        score = (struct.unpack_from("<I", ph, 0xb4)[0], struct.unpack_from("<I", ph, 0xa4)[0])
        if best is None or score > best[0]:
            best = (score, pa)
    pa = best[1] if best else cand[0]
    return protos[pa], pa


def _env_key_lines(H, env, with_types=False):
    """Enumerate an environment table by raw address (node keys + array indices)."""
    t = H.read_table(env)
    if not t:
        raise RuntimeError("unreadable env table 0x%x" % env)
    lines = []
    lsz = t["lsizenode"]
    if lsz < 22 and t["node"]:
        n = 1 << lsz
        buf = H.read(t["node"], n * 32)
        if buf:
            for i in range(n):
                o = i * 32
                ktword = struct.unpack_from("<I", buf, o + 28)[0]
                ktt = ktword & 0xF
                vtt = struct.unpack_from("<i", buf, o + 12)[0]
                if ktt == 0 and vtt == 0:
                    continue
                kv = struct.unpack_from("<Q", buf, o + 16)[0]
                suffix = (" %d" % vtt) if with_types else ""
                if ktt == H.TT_STRING:
                    kb = H.read_tstring_bytes(kv)
                    if kb is not None:
                        lines.append("K " + (kb.hex() if kb else "-") + suffix)
                elif ktt == H.TT_NUMBER:
                    lines.append("N %r%s" % (struct.unpack_from("<d", buf, o + 16)[0], suffix))
                elif ktt == H.TT_BOOL:
                    lines.append("B %d%s" % (1 if kv else 0, suffix))
                else:
                    lines.append("X %d %x%s" % (ktt, kv, suffix))
    sa = t["sizearray"]
    if sa and t["array"] and sa <= 100000:
        buf = H.read(t["array"], sa * 16)
        if buf:
            for i in range(sa):
                vtt = struct.unpack_from("<i", buf, i * 16 + 12)[0]
                if vtt != 0:
                    lines.append("A %d%s" % (i + 1, (" %d" % vtt) if with_types else ""))
    return lines


def _env_first_function(H, env):
    t = H.read_table(env)
    if not t:
        raise RuntimeError("unreadable env table 0x%x" % env)
    lsz = t["lsizenode"]
    if lsz < 22 and t["node"]:
        n = 1 << lsz
        buf = H.read(t["node"], n * 32)
        if buf:
            for i in range(n):
                o = i * 32
                vtt = struct.unpack_from("<i", buf, o + 12)[0]
                if vtt == H.TT_FUNCTION:
                    return struct.unpack_from("<Q", buf, o)[0]
    sa = t["sizearray"]
    if sa and t["array"]:
        buf = H.read(t["array"], sa * 16)
        if buf:
            for i in range(sa):
                vtt = struct.unpack_from("<i", buf, i * 16 + 12)[0]
                if vtt == H.TT_FUNCTION:
                    return struct.unpack_from("<Q", buf, i * 16)[0]
    return 0


def _slot_inst_addr(H, slot, idx):
    """Resolve an Instance address from a hub slot holding an Instance userdata."""
    tv = slot(idx)
    if not tv:
        raise RuntimeError("cannot read slot %d" % idx)
    if tv["tt"] == H.TT_USERDATA:
        ud = tv["value"]
        hd = H.read(ud, 0x20)
        if hd and len(hd) >= 0x18 and hd[3] == 0x1A and struct.unpack_from("<I", hd, 4)[0] == 16:
            inst = struct.unpack_from("<Q", hd, 0x10)[0]
            if inst:
                return inst
        raise RuntimeError("slot %d userdata is not an Instance" % idx)
    raise RuntimeError("slot %d is not an Instance (tt=%d)" % (idx, tv["tt"]))


def _proto_shape_hash(H, pr, depth=0):
    """Stable hash of a Proto's executable shape (no debug names/line info/pointers)."""
    h = hashlib.sha256()
    if not pr or depth > 8:
        h.update(b"nil")
        return h.digest()
    ph = H.read(pr, 0xb8)
    if not ph or ph[0] != H.GC_PROTO:
        h.update(b"bad")
        return h.digest()
    h.update(bytes((ph[3], ph[4], ph[5], ph[6], ph[7])))
    code_ptr = struct.unpack_from("<Q", ph, 0x50)[0]
    sizecode = struct.unpack_from("<I", ph, 0xB0)[0]
    h.update(struct.pack("<I", sizecode))
    if code_ptr and 0 < sizecode <= 2000000:
        rawc = H.read(code_ptr, sizecode * 4)
        if rawc and len(rawc) == sizecode * 4:
            h.update(rawc)
    kptr = struct.unpack_from("<Q", ph, 0x48)[0]
    sizek = struct.unpack_from("<I", ph, 0xA4)[0]
    h.update(struct.pack("<I", sizek))
    for i in range(min(sizek, 65536)):
        raw = H.read(kptr + i * 16, 16) if kptr else None
        if not raw or len(raw) != 16:
            h.update(b"U")
            continue
        tt = struct.unpack_from("<i", raw, 12)[0]
        h.update(struct.pack("<i", tt))
        if tt == H.TT_STRING:
            ptr = struct.unpack_from("<Q", raw, 0)[0]
            sb = H.read_tstring_bytes(ptr) if ptr else None
            if sb is None:
                h.update(b"N")
            else:
                h.update(struct.pack("<I", len(sb)))
                h.update(sb)
        elif tt == H.TT_NUMBER:
            h.update(raw[:8])
        else:
            h.update(raw[:12])
    pptr = struct.unpack_from("<Q", ph, 0x18)[0]
    sizep = struct.unpack_from("<I", ph, 0xB4)[0]
    h.update(struct.pack("<I", sizep))
    for i in range(min(sizep, 1024)):
        raw_child = H.read(pptr + i * 8, 8) if pptr else None
        if raw_child:
            child = struct.unpack_from("<Q", raw_child, 0)[0]
            h.update(_proto_shape_hash(H, child, depth + 1))
    return h.digest()


def _funhash_tv(H, tv):
    """Hex shape hash of a TValue function (C closures hashed by target pointer)."""
    if not tv or tv.get("tt") != H.TT_FUNCTION or not tv.get("value"):
        return None
    ci = H.read_closure(tv["value"])
    if not ci:
        return None
    if ci["isC"]:
        return hashlib.sha256(b"C" + struct.pack("<Q", ci.get("f", 0))).hexdigest()
    return _proto_shape_hash(H, ci.get("proto", 0)).hex()


def _tvalue_inst_addr(H, tv):
    """Instance pointer from a decoded TValue dict, or 0."""
    if not tv or tv.get("tt") != H.TT_USERDATA:
        return 0
    ud = tv.get("value") or 0
    if not ud:
        return 0
    hd = H.read(ud, 0x20)
    if hd and len(hd) >= 0x18 and hd[3] == 0x1A and struct.unpack_from("<I", hd, 4)[0] == 16:
        return struct.unpack_from("<Q", hd, 0x10)[0]
    return 0


def _tv_equal_raw(H, att, aval, araw, braw):
    """Compare a live TValue against an expected raw TValue (cross-VM aware)."""
    btt = struct.unpack_from("<i", braw, 12)[0]
    bval = struct.unpack_from("<Q", braw, 0)[0]
    if att == H.TT_NIL:
        return btt == H.TT_NIL
    if att == H.TT_BOOL:
        return btt == H.TT_BOOL and (aval != 0) == (bval != 0)
    if att == H.TT_NUMBER and btt == H.TT_NUMBER:
        return araw[:8] == braw[:8]
    if att == H.TT_STRING and btt == H.TT_STRING:
        sa = H.read_tstring_bytes(aval) if aval else None
        sb = H.read_tstring_bytes(bval) if bval else None
        return sa is not None and sb is not None and sa == sb
    if att in (H.TT_NIL, H.TT_BOOL, H.TT_NUMBER, H.TT_STRING):
        return False
    return att == btt and aval == bval


def _tv_plan(H, raw):
    """Pre-decode an expected TValue once (strings are read a single time)."""
    btt = struct.unpack_from("<i", raw, 12)[0]
    bval = struct.unpack_from("<Q", raw, 0)[0]
    bstr = H.read_tstring_bytes(bval) if btt == H.TT_STRING and bval else None
    return (btt, bval, raw[:8], bstr)


def _tv_equal_plan(H, att, aval, araw, plan, scache):
    btt, bval, b8, bstr = plan
    if att == H.TT_NIL:
        return btt == H.TT_NIL
    if att == H.TT_BOOL:
        return btt == H.TT_BOOL and (aval != 0) == (bval != 0)
    if att == H.TT_NUMBER and btt == H.TT_NUMBER:
        return araw[:8] == b8
    if att == H.TT_STRING and btt == H.TT_STRING:
        if bstr is None or not aval:
            return False
        if aval in scache:
            sa = scache[aval]
        else:
            sa = H.read_tstring_bytes(aval)
            scache[aval] = sa
        return sa is not None and sa == bstr
    if att in (H.TT_NIL, H.TT_BOOL, H.TT_NUMBER, H.TT_STRING):
        return False
    return att == btt and aval == bval


def _array_raw_tvalues(H, tbl_ptr):
    t = H.read_table(tbl_ptr)
    if not t or not t["array"] or t["sizearray"] <= 0:
        return []
    sa = t["sizearray"]
    buf = H.read(t["array"], sa * 16)
    if not buf or len(buf) != sa * 16:
        return []
    return [buf[i * 16:i * 16 + 16] for i in range(sa)]


_RSB_MAGIC = b"RSB1"


def _opdecode_table(R):
    """Return the 256-byte stored-opcode decode table for the target build."""
    pid = int(getattr(R, "PID", 0) or 0)
    tbl = _OPDECODE_CACHE.get("tbl")
    if tbl is not None and _OPDECODE_CACHE.get("pid") == pid:
        return tbl
    base = R.get_base() if pid else 0
    if not base:
        return None
    b = R.rmem(base + _OPCODE_DECODE_RVA, 256)
    if not b or len(b) != 256:
        return None
    _OPDECODE_CACHE.update(pid=pid, tbl=b)
    return b


def _decode_code_words(raw, dec):
    """Decode a code array (stored opcode bytes) into [(pc, op, word)]."""
    import luau_codec as LC
    if not raw or dec is None or len(raw) % 4:
        return None
    n = len(raw) // 4
    out = []
    pc = 0
    while pc < n:
        w = struct.unpack_from("<I", raw, pc * 4)[0]
        op = dec[w & 0xFF]
        if op >= 96:
            break
        out.append((pc, op, w))
        pc += LC.oplen(op)
    return out


def _rsb_bytecode_decode(data):
    """Decode Roblox stored script bytecode: rolling XOR envelope + header + zstd frame."""
    import zstandard as zstd
    if not data or len(data) < 16:
        return None
    b = bytearray(data)
    hb = bytearray(4)
    for i in range(4):
        hb[i] = ((b[i] ^ _RSB_MAGIC[i]) - i * 41) & 0xFF
    for i in range(len(b)):
        b[i] ^= (hb[i & 3] + i * 41) & 0xFF
    if bytes(b[:4]) != _RSB_MAGIC:
        return None
    ds = struct.unpack_from("<I", b, 4)[0]
    if ds < 4 or ds > 0x4000000:
        return None
    try:
        out = zstd.ZstdDecompressor().decompress(bytes(b[8:]), max_output_size=ds)
    except Exception:
        return None
    if len(out) != ds:
        return None
    if out[0] < 3 or out[0] > 31:
        return None
    if out[0] >= 4 and (out[1] < 1 or out[1] > 31):
        return None
    return out


def _rsb_container(bytecode):
    """Rebuild the signed in-memory module container from stored Luau bytecode."""
    _dyn_engine()
    import namaka as N
    import ringer as S
    return N.MAGIC + S.sign_bc(bytecode)


def _script_blob_read(H, inst):
    """Return (stored_blob, decompressed_container) for a script instance, or None."""
    for off in (0x178, 0x120):
        raw = H.read(inst + off, 8)
        if not raw or len(raw) != 8:
            continue
        v = struct.unpack_from("<Q", raw)[0]
        if not v or v < 0x10000000000:
            continue
        bo = H.read(v, 0x38)
        if not bo or len(bo) < 0x30:
            continue
        bptr = struct.unpack_from("<Q", bo, 0x18)[0]
        bsz = struct.unpack_from("<I", bo, 0x28)[0]
        if not bptr or bsz < 16 or bsz > 0x800000:
            continue
        data = H.read(bptr, bsz)
        if not data or len(data) != bsz:
            continue
        dec = _rsb_bytecode_decode(data)
        if dec is None:
            continue
        return data, dec
    return None


_HB_THR = {"pid": 0, "gp": 0, "ts": 0.0, "threads": []}


def _hb_threads(R, H, gp):
    c = _HB_THR
    if c["pid"] == R.PID and c["gp"] == gp and time.time() - c["ts"] < 5.0:
        return c["threads"]
    groups, _cand = H.gc_scan_candidates(gp, mode=0)
    out = []
    for grp in groups:
        addr, ps, bs, nb = grp["addr"], grp["ps"], grp["bs"], grp["nblocks"]
        hd = H.read(addr, H.PAGE_HEADER_SIZE)
        pg = H.parse_page_header(addr, hd) if hd else None
        if not pg or pg["pageSize"] != ps or pg["blockSize"] != bs or pg["busy"] <= 0:
            continue
        data = H.read(addr + H.PAGE_HEADER_SIZE, nb * bs)
        if not data or len(data) != nb * bs:
            continue
        mask = H._page_free_mask(pg, data, nb)
        base = addr + H.PAGE_HEADER_SIZE
        for idx, tt in grp["items"]:
            if idx >= nb or mask[idx]:
                continue
            o = idx * bs
            if data[o] != tt:
                continue
            if tt == H.TT_THREAD:
                out.append(base + o)
    c.update(pid=R.PID, gp=gp, ts=time.time(), threads=out)
    return out


def _ptr_hash_keys(H, gp):
    raw = H.read(gp + 0x5488, 64)
    if not raw or len(raw) != 64:
        return None
    return struct.unpack("<8Q", raw)


def _ptr_hash_with_keys(keys, ptr):
    M = 0xffffffffffffffff
    def rot(x, s):
        return ((x << s) | (x >> (64 - s))) & M
    def sip(k0, k1, x):
        v0 = (k0 ^ 0x736f6d6570736575) & M
        v1 = (k1 ^ 0x646f72616e646f6d) & M
        v2 = (k0 ^ 0x6c7967656e657261) & M
        v3 = (k1 ^ 0x7465646279746573) & M
        m0 = ((4 << 56) | (x & 0xffffffff)) & M
        v3 ^= m0
        for _ in range(2):
            v0 = (v0 + v1) & M; v1 = rot(v1, 13); v1 ^= v0; v0 = rot(v0, 32)
            v2 = (v2 + v3) & M; v3 = rot(v3, 16); v3 ^= v2
            v2 = (v2 + v1) & M; v1 = rot(v1, 17); v1 ^= v2; v2 = rot(v2, 32)
            v0 = (v0 + v3) & M; v3 = rot(v3, 21); v3 ^= v0
        v0 ^= m0
        v2 ^= 0xff
        for _ in range(4):
            v0 = (v0 + v1) & M; v1 = rot(v1, 13); v1 ^= v0; v0 = rot(v0, 32)
            v2 = (v2 + v3) & M; v3 = rot(v3, 16); v3 ^= v2
            v2 = (v2 + v1) & M; v1 = rot(v1, 17); v1 ^= v2; v2 = rot(v2, 32)
            v0 = (v0 + v3) & M; v3 = rot(v3, 21); v3 ^= v0
        return (v0 ^ v1 ^ v2 ^ v3) & 0xffffffff
    l0 = ptr & 0xffffffff
    r0 = (ptr >> 32) & 0xffffffff
    for i in range(4):
        f = sip(keys[2 * i], keys[2 * i + 1], r0)
        l0, r0 = r0, l0 ^ f
    return ((r0 << 32) | l0) & M


def _inst_path_segments(R, H, inst):
    segs = []
    cur = inst
    for _ in range(64):
        try:
            node = R.Inst(cur)
            nm = node.name
            par = node.parent
        except Exception:
            return None
        if not nm or par is None:
            return None
        try:
            if par.cls == "DataModel":
                segs.append(nm)
                segs.reverse()
                return [str(s).encode("utf-8", "replace").hex() for s in segs]
        except Exception:
            return None
        segs.append(nm)
        cur = par.addr
    return None


def _live_script_cls(R, inst):
    """ClassName when inst is a live Script/LocalScript/ModuleScript, else "".

    Dead Lua threads can still carry a context whose script Instance was
    already destroyed: the class descriptor survives but the Name storage is
    freed (huge/garbage length), and reading Name through the engine throws
    bad allocation. Validate the Name object header before trusting it."""
    if not inst or inst < 0x10000:
        return ""
    try:
        cls = str(R.Inst(inst).cls or "")
        if cls not in ("Script", "LocalScript", "ModuleScript"):
            return ""
        np = R.rq(inst + R.OFF_NAME)
        if not np:
            return ""
        hd = R.rmem(np, 0x18)
        if not hd or len(hd) < 0x18:
            return ""
        ln = struct.unpack_from("<Q", hd, 0x10)[0]
        if ln > 1024:
            return ""
        if ln >= 16:
            sp = struct.unpack_from("<Q", hd, 0)[0]
            if not sp or not R.rmem(sp, 1):
                return ""
        return cls
    except Exception:
        return ""


def _thread_inst_ctx(R, H, thr):
    ctx = H.read_u64(thr + 0x10) or 0
    cand = H.read_u64(ctx + 0x90) if ctx else 0
    if not cand or cand < 0x10000:
        return 0, ""
    cls = _live_script_cls(R, cand)
    if not cls:
        return 0, ""
    return cand, cls


def _inst_has_actor_parent(R, inst):
    """True when any ancestor of the instance is an Actor (scripts initialized in an
    actor state must not be listed as running scripts)."""
    try:
        node = R.Inst(inst)
        par = node.parent
        depth = 0
        while par is not None and depth < 48:
            if str(par.cls or "") == "Actor":
                return True
            par = par.parent
            depth += 1
    except Exception:
        return False
    return False


def _hx_locked(body):
    _dyn_engine()
    import kuiper as R
    import luau_heap as H
    text = body.decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body)
    parts = text.strip().split()
    if not parts:
        raise ValueError("empty hx command")
    cmd = parts[0]
    first, last = hub_markers()
    if cmd == "markers":
        return "OK %s %s" % (first, last)
    if len(parts) < 2:
        raise ValueError("missing hub generation token")
    gen = parts[1]
    array, table = _hx_resolve_locked(R, H, gen, first, last)
    if cmd in ("gvmgccount", "gcmcount", "gcapply", "gvgcapply") and os.environ.get("HAUMEA_ALLOW_HUB_GC", "0") != "1":
        _hub_auto_gcstop(R, H, array)

    def slot(index):
        return H.read_tvalue(_hx_slot_addr(array, index))

    def slot_raw(index):
        b = H.read(_hx_slot_addr(array, index), 16)
        if b is None or len(b) != 16:
            raise RuntimeError("cannot read hub slot %d" % index)
        return b

    def put_slot(index, raw16):
        if len(raw16) != 16:
            raise ValueError("TValue must be 16 bytes")
        if not H.write(_hx_slot_addr(array, index), raw16):
            raise RuntimeError("cannot write hub slot %d" % index)

    if cmd == "init":
        return "OK %x %x" % (array, table)
    if cmd == "stateprobe":
        gp = _GC_SCAN.get("globalp") or 0
        if not gp:
            return "ERR no scan state"
        b = H.read(gp, 0x780)
        if not b:
            return "ERR unread"
        outdir = os.path.join(os.environ.get("TEMP", "."), "opencode")
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, "corestate.bin"), "wb") as f:
            f.write(b)
        return "OK 0x%x len=%d" % (gp, len(b))
    if cmd == "peek":
        idx = int(parts[2])
        tv = slot(idx)
        return "OK " + H.fmt_tvalue(tv)
    if cmd == "sethub":
        idx = int(parts[2]); tt = int(parts[3])
        if tt == H.TT_NIL:
            raw = H.encode_tvalue({"tt": H.TT_NIL})
        elif tt == H.TT_BOOL:
            raw = H.encode_tvalue({"tt": H.TT_BOOL, "value": 1 if int(parts[4]) else 0})
        elif tt == H.TT_NUMBER:
            raw = H.encode_tvalue({"tt": H.TT_NUMBER, "num": float(parts[4])})
        else:
            raw = H.encode_tvalue({"tt": tt, "value": int(parts[4], 16)})
        put_slot(idx, raw)
        return "OK " + H.fmt_tvalue(slot(idx))
    if cmd == "upget":
        slot_fn = int(parts[2]); base = int(parts[3]); mx = int(parts[4])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        ups = H.closure_upvalues(tv["value"])
        if ups is None:
            raise RuntimeError("unreadable closure at 0x%x" % tv["value"])
        n = min(len(ups), mx)
        over = []
        nil_tv = H.encode_tvalue({"tt": H.TT_NIL, "value": 0, "extra": 0})
        for i in range(n):
            v = ups[i]["value"]
            if v["tt"] == H.TT_STRING:
                put_slot(base + i, nil_tv)
                sb = H.read_tstring_bytes(v["value"])
                if sb is not None:
                    over.append((i + 1, sb))
            else:
                put_slot(base + i, v["raw"])
        resp = "OK %d" % n
        if over:
            resp += " S " + ",".join("%d=%s" % (ix, b.hex()) for ix, b in over)
        return resp
    if cmd == "upget1":
        slot_fn = int(parts[2]); idx = int(parts[3]); out = int(parts[4])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        rec = H.resolve_upvalue(tv["value"], idx)
        if rec is None:
            raise RuntimeError("upvalue %d not found" % idx)
        v = rec["value"]
        if v["tt"] == H.TT_STRING:
            sb = H.read_tstring_bytes(v["value"])
            if out:
                put_slot(out, H.encode_tvalue({"tt": H.TT_NIL, "value": 0, "extra": 0}))
            return "OK S " + (sb.hex() if sb else "-")
        put_slot(out, v["raw"])
        return "OK V %d" % v["tt"]
    if cmd == "upset":
        slot_fn = int(parts[2]); idx = int(parts[3]); slot_val = int(parts[4])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        rec = H.resolve_upvalue(tv["value"], idx)
        if rec is None:
            raise RuntimeError("upvalue %d not found" % idx)
        raw = slot_raw(slot_val)
        if not H.write(rec["value_addr"], raw):
            raise RuntimeError("cannot write upvalue storage 0x%x" % rec["value_addr"])
        return "OK %x" % rec["value_addr"]
    if cmd == "upinfo":
        slot_fn = int(parts[2])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        info = H.read_closure(tv["value"])
        if not info:
            raise RuntimeError("unreadable closure")
        return "OK isC=%d nup=%d stack=%d flags=%d proto=0x%x env=0x%x" % (
            info["isC"], info["nupvalues"], info["stacksize"], info["flags"],
            info.get("proto", 0), info.get("env", 0))
    if cmd == "envfindfn":
        env = int(parts[2], 16); slot_fn = int(parts[3])
        tvf = slot(slot_fn)
        if not tvf or tvf["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        faddr = tvf["value"]
        t = H.read_table(env)
        if not t:
            raise RuntimeError("unreadable env table 0x%x" % env)
        lines = []
        lsz = t["lsizenode"]
        if lsz < 22 and t["node"]:
            n = 1 << lsz
            buf = H.read(t["node"], n * 32)
            if buf:
                for i in range(n):
                    o = i * 32
                    ktword = struct.unpack_from("<I", buf, o + 28)[0]
                    ktt = ktword & 0xF
                    vtt = struct.unpack_from("<i", buf, o + 12)[0]
                    if vtt == H.TT_FUNCTION and struct.unpack_from("<Q", buf, o)[0] == faddr:
                        kv = struct.unpack_from("<Q", buf, o + 16)[0]
                        if ktt == H.TT_STRING:
                            kb = H.read_tstring_bytes(kv)
                            if kb is not None:
                                lines.append("K S " + (kb.hex() if kb else "-"))
                        elif ktt == H.TT_NUMBER:
                            lines.append("K N %r" % struct.unpack_from("<d", buf, o + 16)[0])
        sa = t["sizearray"]
        if sa and t["array"] and sa <= 100000:
            buf = H.read(t["array"], sa * 16)
            if buf:
                for i in range(sa):
                    if (struct.unpack_from("<i", buf, i * 16 + 12)[0] == H.TT_FUNCTION
                            and struct.unpack_from("<Q", buf, i * 16)[0] == faddr):
                        lines.append("K A %d" % (i + 1))
        return "OK %d\n%s" % (len(lines), "\n".join(lines))
    if cmd == "envset":
        env = int(parts[2], 16); key_hex = parts[3]; slot_val = int(parts[4])
        key = bytes.fromhex(key_hex) if key_hex and key_hex != "-" else b""
        rf = H.table_find(env, key)
        if not rf:
            return "OK 0"
        raw = slot_raw(slot_val)
        handles = R.suspend_threads(R.PID) if _SUSPEND_HOOK_WRITES else []
        try:
            if not H.write(rf["addr"], raw):
                raise RuntimeError("env write failed")
            gp, _thr = _gvm_gp(R, H)
            if gp:
                H.gc_shade_table(gp, env)
        finally:
            if handles:
                R.resume_threads(handles)
        return "OK 1"
    if cmd == "tvptr":
        tv = slot(int(parts[2]))
        if not tv:
            return "OK NIL"
        return "OK %d %x" % (tv["tt"], tv.get("value", 0) or 0)
    if cmd == "regget":
        slot_thr = int(parts[2]); slot_out = int(parts[3])
        tvt = slot(slot_thr)
        if not tvt or tvt["tt"] != H.TT_THREAD:
            raise RuntimeError("slot %d is not a thread" % slot_thr)
        globalp = H.read_u64(tvt["value"] + 0x20)
        if not globalp:
            raise RuntimeError("cannot resolve global state from thread")
        raw = H.read(globalp + 0x620, 16)
        if not raw or len(raw) != 16:
            raise RuntimeError("cannot read registry TValue")
        tt = struct.unpack_from("<i", raw, 12)[0]
        if tt != H.TT_TABLE:
            raise RuntimeError("registry is not a table (tt=%d)" % tt)
        put_slot(slot_out, raw)
        return "OK"
    if cmd == "gvmreg":
        slot_out = int(parts[2]) if len(parts) > 2 else 0
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            return "ERR no game VM global"
        raw = H.read(gp + 0x620, 16)
        if not raw or len(raw) != 16:
            return "ERR unreadable game registry"
        tt = struct.unpack_from("<i", raw, 12)[0]
        if tt != H.TT_TABLE:
            return "ERR game registry not table tt=%d" % tt
        if slot_out:
            put_slot(slot_out, raw)
        return "OK %x" % struct.unpack_from("<Q", raw, 0)[0]
    if cmd == "gccount":
        mode = int(parts[2])
        slot_thr = int(parts[3])
        tvt = slot(slot_thr)
        if not tvt or tvt["tt"] != H.TT_THREAD:
            raise RuntimeError("slot %d is not a thread" % slot_thr)
        globalp = H.read_u64(tvt["value"] + 0x20)
        if not globalp:
            raise RuntimeError("cannot resolve global state from thread")
        groups, _cand = H.gc_scan_candidates(globalp, mode=mode)
        handles = R.suspend_threads(R.PID)
        try:
            cw = H.read(globalp + H.GLOBAL_CURRENTWHITE_OFFSET, 1)
            blob, count, _pinned = H.gc_build_blob(groups, mode, cw[0] if cw else None)
        finally:
            R.resume_threads(handles)
        _GC_SCAN["id"] += 1
        _GC_SCAN["pid"] = R.PID
        _GC_SCAN["globalp"] = globalp
        _GC_SCAN["mode"] = mode
        _GC_SCAN["groups"] = groups
        _GC_SCAN["blob"] = blob
        _GC_SCAN["count"] = count
        _GC_SCANS[_GC_SCAN["id"]] = dict(_GC_SCAN)
        return "OK %d %d" % (count, _GC_SCAN["id"])
    if cmd == "gcclear":
        slot_tbl = int(parts[2])
        tvt = slot(slot_tbl)
        if not tvt or tvt["tt"] != H.TT_TABLE:
            raise RuntimeError("slot %d is not a table" % slot_tbl)
        tbl = H.read_table(tvt["value"])
        if not tbl or not tbl["array"] or not tbl["sizearray"]:
            return "OK 0"
        n = tbl["sizearray"]
        zero = b"\x00" * 65536
        total = n * 16
        off = 0
        while off < total:
            k = min(len(zero), total - off)
            if not H.write(tbl["array"] + off, zero[:k]):
                raise RuntimeError("gcclear write failed at %d" % off)
            off += k
        _dbg("gcclear sizearray=%d" % n)
        return "OK %d" % n
    if cmd == "gpstat":
        srcm = parts[2] if len(parts) > 2 else "game"
        if srcm == "hub":
            tvt = slot(int(parts[3]))
            if not tvt or tvt["tt"] != H.TT_THREAD:
                return "ERR not thread"
            gp = H.read_u64(tvt["value"] + 0x20) or 0
        else:
            gp, _t = _gvm_gp(R, H)
        if not gp:
            return "ERR no gp"
        lines = ["OK gp=%x" % gp]
        head = H.read_u64(gp + 0x1B8) or 0
        lines.append("HEAD %x" % head)
        for chain, off_a, off_b in (("n", 0, 8), ("l", 0x10, 0x18)):
            cur = head
            seen = set()
            hist = {}
            tot_tt = {}
            skipped = []
            npages = 0
            first = None
            last = None
            while cur and cur not in seen and npages < 100000:
                seen.add(cur)
                hd = H.read(cur, 0x40)
                pg = H.parse_page_header(cur, hd) if hd else None
                if not pg:
                    lines.append("BREAK %s %x" % (chain, cur))
                    break
                if first is None:
                    first = cur
                last = cur
                npages += 1
                ps, bs, busy = pg["pageSize"], pg["blockSize"], pg["busy"]
                nb = (ps - 0x40) // bs if bs else 0
                key = (ps, bs)
                h = hist.get(key)
                if not h:
                    h = [0, 0, 0]
                    hist[key] = h
                h[0] += 1
                h[1] += busy
                if 0x40 <= ps <= 0x600000 and 0x10 <= bs <= 0x200000 and nb > 0 and nb <= 100000:
                    data = H.read(cur + 0x40, nb * bs)
                    if data and len(data) == nb * bs:
                        tts = data[0::bs]
                        nthread = 0
                        for i, tt in enumerate(tts):
                            if tt == H.TT_THREAD:
                                nthread += 1
                            tot_tt[tt] = tot_tt.get(tt, 0) + 1
                        h[2] += nthread
                        if nthread:
                            pass
                    else:
                        skipped.append("%x:rd" % cur)
                else:
                    skipped.append("%x:ps%d:bs%d" % (cur, ps, bs))
                cur = H.read_u64(cur + off_b) or 0
            lines.append("CHAIN %s pages=%d first=%x last=%x lastnext=%x seen=%d skipped=%d" % (
                chain, npages, first or 0, last or 0, cur, len(seen), len(skipped)))
            for (ps, bs), h in sorted(hist.items(), key=lambda kv: -kv[1][0])[:24]:
                lines.append("P %s ps=%x bs=%x pages=%d busy=%d thr=%d" % (chain, ps, bs, h[0], h[1], h[2]))
            if skipped:
                lines.append("SKIP " + " ".join(skipped[:16]))
            tops = sorted(tot_tt.items(), key=lambda kv: -kv[1])[:8]
            lines.append("TT %s %s" % (chain, " ".join("%d:%d" % (k, v) for k, v in tops)))
        return "\n".join(lines)
    if cmd == "gvmgccount":
        mode = int(parts[2])
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            raise RuntimeError("cannot resolve game VM global state")
        _t0 = time.time()
        groups, _cand = H.gc_scan_candidates(gp, mode=mode)
        _t1 = time.time()
        handles = R.suspend_threads(R.PID)
        try:
            cw = H.read(gp + H.GLOBAL_CURRENTWHITE_OFFSET, 1)
            blob, count, _pinned = H.gc_build_blob(groups, mode, cw[0] if cw else None)
        finally:
            R.resume_threads(handles)
        _t2 = time.time()
        _dbg("gvmgccount mode=%d gp=%#x cand=%d count=%d pages_mb=%.1f dt_scan=%.2f dt_blob=%.2f hist=%s" % (
            mode, gp, _cand, count, sum(g["ps"] for g in groups) / 1048576.0, _t1 - _t0, _t2 - _t1,
            _hist_groups(groups)))
        _GC_SCAN["id"] += 1
        _GC_SCAN["pid"] = R.PID
        _GC_SCAN["globalp"] = gp
        _GC_SCAN["mode"] = mode
        _GC_SCAN["groups"] = groups
        _GC_SCAN["blob"] = blob
        _GC_SCAN["count"] = count
        _GC_SCANS[_GC_SCAN["id"]] = dict(_GC_SCAN)
        return "OK %d %d" % (count, _GC_SCAN["id"])
    if cmd == "gcmcount":
        mode = int(parts[2])
        slot_thr = int(parts[3])
        tvt = slot(slot_thr)
        if not tvt or tvt["tt"] != H.TT_THREAD:
            raise RuntimeError("slot %d is not a thread" % slot_thr)
        globalp = H.read_u64(tvt["value"] + 0x20)
        if not globalp:
            raise RuntimeError("cannot resolve global state from thread")
        # Only scan the hub VM heap: objects from the separate game VM share raw
        # pointers in the hub table but are owned/swept by the other collector
        # (different currentwhite, running sweep), so they turn stale and crash
        # the script when dereferenced.
        groups, _cand = H.gc_scan_candidates(globalp, mode=mode)
        handles = R.suspend_threads(R.PID)
        try:
            cw = H.read(globalp + H.GLOBAL_CURRENTWHITE_OFFSET, 1)
            blob, count, _pinned = H.gc_build_blob(groups, mode, cw[0] if cw else None)
        finally:
            R.resume_threads(handles)
        _dbg("gcmcount mode=%d gp=%#x cand=%d count=%d pages_mb=%.1f hist=%s" % (
            mode, globalp, _cand, count, sum(g["ps"] for g in groups) / 1048576.0, _hist_groups(groups)))
        _GC_SCAN["id"] += 1
        _GC_SCAN["pid"] = R.PID
        _GC_SCAN["globalp"] = globalp
        _GC_SCAN["mode"] = mode
        _GC_SCAN["groups"] = groups
        _GC_SCAN["blob"] = blob
        _GC_SCAN["count"] = count
        _GC_SCANS[_GC_SCAN["id"]] = dict(_GC_SCAN)
        return "OK %d %d" % (count, _GC_SCAN["id"])
    if cmd == "gcapply":
        scan_id = int(parts[2])
        slot_tbl = int(parts[3])
        slot_shade = int(parts[4]) if len(parts) > 4 else 0
        offset_tv = int(parts[5]) if len(parts) > 5 else 0
        scan = _GC_SCANS.get(scan_id) if scan_id else None
        if not scan or scan["pid"] != R.PID:
            raise RuntimeError("stale gc scan id")
        tvt = slot(slot_tbl)
        if not tvt or tvt["tt"] != H.TT_TABLE:
            raise RuntimeError("slot %d is not a table" % slot_tbl)
        tbl = H.read_table(tvt["value"])
        if not tbl or not tbl["array"]:
            raise RuntimeError("gc buffer table has no array")
        max_count = scan["count"]
        if tbl["sizearray"] < offset_tv + max_count:
            raise RuntimeError("gc buffer too small: %d < %d" % (tbl["sizearray"], offset_tv + max_count))
        groups = scan.get("groups") or []
        mode = int(scan.get("mode") or 0)
        globalp = scan.get("globalp") or 0
        if slot_shade:
            tvs = slot(slot_shade)
            if not tvs or tvs["tt"] != H.TT_THREAD:
                raise RuntimeError("slot %d is not a thread" % slot_shade)
            sgp = H.read_u64(tvs["value"] + 0x20)
            if not sgp:
                raise RuntimeError("cannot resolve shader global state from thread")
            globalp = sgp
        chunk = 1 << 20
        handles = R.suspend_threads(R.PID)
        try:
            # The GC may have swept objects between gccount and gcapply. Re-validate
            # the candidate groups under this freeze and rebuild the blob so no stale
            # pointer is written into the Lua table.
            cw = H.read(globalp + H.GLOBAL_CURRENTWHITE_OFFSET, 1)
            blob, count, _pinned = H.gc_build_blob(groups, mode, cw[0] if cw else None)
            if offset_tv + count > tbl["sizearray"]:
                raise RuntimeError(
                    "gc buffer too small: final count %d > sizearray %d" % (offset_tv + count, tbl["sizearray"])
                )
            for off in range(0, len(blob), chunk):
                if not H.write(tbl["array"] + offset_tv * 16 + off, blob[off:off + chunk]):
                    raise RuntimeError("gc buffer write failed at offset %d" % off)
            H.gc_shade_table(globalp, tvt["value"])
        finally:
            R.resume_threads(handles)
        _dbg("gcapply sid=%d off=%d count=%d sizearray=%d" % (scan_id, offset_tv, count, tbl["sizearray"]))
        _GC_SCANS.pop(scan_id, None)
        _GC_SCAN["blob"] = b""
        _GC_SCAN["groups"] = None
        return "OK %d" % count
    if cmd == "gvgcapply":
        # Apply a scan produced by gvmgccount: validate/sweep-filter against the
        # GAME VM collector, then shade the destination table in the HUB VM
        # collector (its own thread's global state).
        scan_id = int(parts[2])
        slot_tbl = int(parts[3])
        slot_thr = int(parts[4]) if len(parts) > 4 else 0
        offset_tv = int(parts[5]) if len(parts) > 5 else 0
        scan = _GC_SCANS.get(scan_id) if scan_id else None
        if not scan or scan["pid"] != R.PID:
            raise RuntimeError("stale gc scan id")
        tvt = slot(slot_tbl)
        if not tvt or tvt["tt"] != H.TT_TABLE:
            raise RuntimeError("slot %d is not a table" % slot_tbl)
        tbl = H.read_table(tvt["value"])
        if not tbl or not tbl["array"]:
            raise RuntimeError("gc buffer table has no array")
        max_count = scan["count"]
        if tbl["sizearray"] < offset_tv + max_count:
            raise RuntimeError("gc buffer too small: %d < %d" % (tbl["sizearray"], offset_tv + max_count))
        groups = scan.get("groups") or []
        mode = int(scan.get("mode") or 0)
        game_gp = scan.get("globalp") or 0
        if not game_gp:
            raise RuntimeError("no game gc scan state")
        hub_gp = 0
        if slot_thr:
            tvs = slot(slot_thr)
            if not tvs or tvs["tt"] != H.TT_THREAD:
                raise RuntimeError("slot %d is not a hub thread" % slot_thr)
            hub_gp = H.read_u64(tvs["value"] + 0x20) or 0
            if not hub_gp:
                raise RuntimeError("cannot resolve hub global state")
        chunk = 1 << 20
        handles = R.suspend_threads(R.PID)
        try:
            cw = H.read(game_gp + H.GLOBAL_CURRENTWHITE_OFFSET, 1)
            # Pin the exposed objects only when the game collector is running;
            # with gcdisabled=1 nothing is swept and FIXEDBIT is just dead weight.
            gd = H.read(game_gp + H.GLOBAL_GCDISABLED_OFFSET, 1) if hasattr(H, "GLOBAL_GCDISABLED_OFFSET") else None
            do_pin = gd is not None and gd[0] == 0
            blob, count, pinned = H.gc_build_blob(groups, mode, cw[0] if cw else None, pin=do_pin)
            if offset_tv + count > tbl["sizearray"]:
                raise RuntimeError(
                    "gc buffer too small: final count %d > sizearray %d" % (offset_tv + count, tbl["sizearray"])
                )
            for off in range(0, len(blob), chunk):
                if not H.write(tbl["array"] + offset_tv * 16 + off, blob[off:off + chunk]):
                    raise RuntimeError("gc buffer write failed at offset %d" % off)
            if hub_gp:
                H.gc_shade_table(hub_gp, tvt["value"])
        finally:
            R.resume_threads(handles)
        _dbg("gvgcapply sid=%d off=%d count=%d pinned=%d sizearray=%d" % (scan_id, offset_tv, count, pinned, tbl["sizearray"]))
        _GC_SCANS.pop(scan_id, None)
        _GC_SCAN["blob"] = b""
        _GC_SCAN["groups"] = None
        return "OK %d" % count
    if cmd == "hookpatch":
        slot_fn = int(parts[2]); slot_fwd = int(parts[3]); slot_root = int(parts[4])
        slot_donor = int(parts[5]) if len(parts) > 5 else 0
        tvf = slot(slot_fn); tvw = slot(slot_fwd); tvr = slot(slot_root)
        if not tvf or tvf["tt"] != H.TT_FUNCTION:
            raise RuntimeError("target slot is not a function")
        if not tvw or tvw["tt"] != H.TT_FUNCTION:
            raise RuntimeError("forwarder slot is not a function")
        if not tvr or tvr["tt"] != H.TT_TABLE:
            raise RuntimeError("root slot is not a table")
        faddr = tvf["value"]; fwd = tvw["value"]
        if faddr in _HOOK_BACKUPS:
            raise RuntimeError("function already hooked")
        fi = H.read_closure(faddr); wi = H.read_closure(fwd)
        if not fi or not wi:
            raise RuntimeError("unreadable closure")
        if wi["isC"] != 0 or wi["nupvalues"] != 0:
            raise RuntimeError("forwarder must be a 0-upvalue Lua closure")
        donor_addr = 0
        if slot_donor:
            tvd = slot(slot_donor)
            if not tvd or tvd["tt"] != H.TT_FUNCTION:
                raise RuntimeError("donor slot is not a function")
            donor_addr = tvd["value"]
            if donor_addr == faddr:
                raise RuntimeError("donor cannot be the target")
            di = H.read_closure(donor_addr)
            if not di or di["isC"] != 0:
                raise RuntimeError("donor must be a Lua closure")
            if di["size"] < fi["size"]:
                raise RuntimeError("donor too small: %d < %d" % (di["size"], fi["size"]))
            don_raw = H.read(donor_addr, fi["size"])
            orig_raw = H.read(faddr, fi["size"])
            if not don_raw or not orig_raw:
                raise RuntimeError("short read while building donor")
            new = bytearray(don_raw)
            # Keep the donor's own GC header (+0..+2, +8..+15); take the target's
            # closure header and payload so the donor executes the original body.
            new[3:8] = orig_raw[3:8]
            new[16:] = orig_raw[16:]
            if fi["isC"]:
                w32 = struct.unpack_from("<Q", orig_raw, 32)[0]
                if w32 != 0:
                    struct.pack_into("<Q", new, 32, (w32 + (donor_addr - faddr)) & 0xffffffffffffffff)
        root = H.read_table(tvr["value"])
        if not root or not root["array"] or root["sizearray"] < 1:
            raise RuntimeError("root table has no array")
        orig_hdr = H.read(faddr + 3, 5)
        orig_env = H.read(faddr + 16, 8)
        orig24 = H.read(faddr + 24, 8)
        fwd_hdr = H.read(fwd + 3, 5)
        fwd_env = H.read(fwd + 16, 8)
        fwd_proto = H.read(fwd + 24, 8)
        if not all((orig_hdr, orig_env, orig24, fwd_hdr, fwd_env, fwd_proto)):
            raise RuntimeError("short read while backing up closure")
        orig24_ptr = struct.unpack_from("<Q", orig24)[0]
        root_tt = H.TT_NIL
        root_val = 0
        if orig24_ptr:
            oh = H.read(orig24_ptr, 8)
            if fi["isC"]:
                # C closure +24 is the debugname TString (may be NULL); only root
                # it when it is a real TString header, never a NULL/vtable pointer.
                if oh and oh[0] == H.GC_STRING:
                    root_tt = H.TT_STRING
                    root_val = orig24_ptr
            else:
                if oh and oh[0] == H.GC_PROTO:
                    root_tt = H.TT_PROTO
                    root_val = orig24_ptr
        # Lua target keeps its original nupvalues byte so GC keeps traversing the
        # still-present uprefs at +32. C targets must switch to 0 because their
        # +32..+48 holds cont/f pointers, not TValues.
        patch_hdr = bytes([fwd_hdr[0], fwd_hdr[1], fwd_hdr[2],
                           0 if fi["isC"] else orig_hdr[3], fwd_hdr[4]])
        backup = {
            "hdr": orig_hdr, "env": orig_env, "ptr24": orig24,
            "fwd_hdr": patch_hdr, "fwd_env": fwd_env, "fwd_proto": fwd_proto,
            "isC": fi["isC"], "nup": fi["nupvalues"], "donor": donor_addr,
        }
        # Freeze target threads while writing so no Luau thread observes a
        # half-written closure (header/proto from different bodies).
        handles = R.suspend_threads(R.PID) if _SUSPEND_HOOK_WRITES else []
        _dbg("hookpatch writing f=%x donor=%x susp=%d" % (faddr, donor_addr, len(handles)))
        try:
            if donor_addr and not H.write(donor_addr, bytes(new)):
                raise RuntimeError("donor write failed")
            if not H.write(root["array"], struct.pack("<Qii", root_val, 0, root_tt)):
                raise RuntimeError("cannot root original proto")
            _HOOK_BACKUPS[faddr] = backup
            if not (H.write(faddr + 3, patch_hdr) and H.write(faddr + 16, fwd_env) and
                    H.write(faddr + 24, fwd_proto)):
                H.write(faddr + 3, orig_hdr); H.write(faddr + 16, orig_env); H.write(faddr + 24, orig24)
                _HOOK_BACKUPS.pop(faddr, None)
                raise RuntimeError("patch write failed")
        finally:
            if handles:
                R.resume_threads(handles)
        _dbg("hookpatch ok f=%x donor=%x" % (faddr, donor_addr))
        return "OK %x" % faddr
    if cmd in ("hookunpatch", "hookrepatch", "hookdel"):
        slot_fn = int(parts[2])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        faddr = tv["value"]
        b = _HOOK_BACKUPS.get(faddr)
        if not b:
            raise RuntimeError("function is not hooked")
        if cmd == "hookunpatch":
            ok = (H.write(faddr + 3, b["hdr"]) and H.write(faddr + 16, b["env"]) and
                  H.write(faddr + 24, b["ptr24"]))
            if not ok:
                raise RuntimeError("unpatch write failed")
            return "OK"
        if cmd == "hookrepatch":
            ok = (H.write(faddr + 3, b["fwd_hdr"]) and H.write(faddr + 16, b["fwd_env"]) and
                  H.write(faddr + 24, b["fwd_proto"]))
            if not ok:
                raise RuntimeError("repatch write failed")
            return "OK"
        ok = (H.write(faddr + 3, b["hdr"]) and H.write(faddr + 16, b["env"]) and
              H.write(faddr + 24, b["ptr24"]))
        _HOOK_BACKUPS.pop(faddr, None)
        if not ok:
            raise RuntimeError("restore write failed")
        return "OK"
    if cmd == "connlist":
        slot_sig = int(parts[2])
        slot_probe = int(parts[3])
        base = int(parts[4])
        max_slots = int(parts[5])
        slot_smt = int(parts[6]) if len(parts) > 6 else 0
        slot_genv = int(parts[7]) if len(parts) > 7 else 0
        slot_penv = int(parts[8]) if len(parts) > 8 else 0

        def _tbl_addr(si):
            if not si:
                return 0
            tv = slot(si)
            if tv and tv["tt"] == H.TT_TABLE:
                return tv["value"] or 0
            return 0

        smt_addr = _tbl_addr(slot_smt)
        genv_addr = _tbl_addr(slot_genv)
        penv_addr = _tbl_addr(slot_penv)
        tsig = slot(slot_sig)
        if not tsig or tsig["tt"] != H.TT_USERDATA:
            raise RuntimeError("signal slot is not userdata")
        sig = H.read_signal_ud(tsig["value"])
        if not sig or not sig["event"]:
            raise RuntimeError("not an RBXScriptSignal")
        bind = H.read_signal_binding(sig["event"])
        if not bind or not bind["source_ctrl"]:
            raise RuntimeError("signal binding unreadable")
        tpr = slot(slot_probe)
        if not tpr or tpr["tt"] != H.TT_USERDATA:
            raise RuntimeError("probe slot is not userdata")
        conn_ud = H.read_connection_ud(tpr["value"])
        if not conn_ud or not conn_ud["node"]:
            raise RuntimeError("probe is not a Connection")
        probe_node = conn_ud["node"]
        pnode = H.read_signal_node(probe_node)
        if not pnode or not pnode["graph"] or not pnode["lua_flag"] or not pnode["slot"]:
            raise RuntimeError("probe node is not a Lua connection")
        pslot = H.read_signal_slot(pnode["slot"])
        if not pslot or not pslot["slot_fn"] or not pslot["callback_ptr"]:
            raise RuntimeError("probe slot unreadable")
        plr = H.read_live_reference(pslot["callback_ptr"])
        if not plr or not plr["thread"]:
            raise RuntimeError("probe live reference unreadable")
        our_global = H.read_thread_global(plr["thread"])
        if not our_global:
            raise RuntimeError("cannot resolve execution global state")
        graph = pnode["graph"]
        lua_slot_fn = pslot["slot_fn"]
        # :Wait() connections use a dedicated slot class whose fire/cleanup
        # function sits 0x2a0 below the regular Lua slot function in this build.
        wait_slot_fn = (lua_slot_fn - 0x2a0) & 0xffffffffffffffff
        destroy_lua = pnode["destroy"]
        head = H.read_u64(graph + 8)
        cur = head or 0
        visited = set()
        lines = []
        next_out = base
        out_limit = base + max_slots

        def emit_conn(cnode, disabled=False):
            nonlocal next_out
            nd = H.read_signal_node(cnode)
            if not nd:
                return None
            lua_conn = bool(nd["lua_flag"] and nd["destroy"] == destroy_lua and nd["slot"])
            st = None
            wait_slot = False
            if lua_conn:
                st = H.read_signal_slot(nd["slot"])
                if not st:
                    lua_conn = False
                elif st["slot_fn"] == lua_slot_fn:
                    pass
                elif st["slot_fn"] == wait_slot_fn:
                    wait_slot = True
                else:
                    lua_conn = False
                    st = None
            enabled = (not disabled) and (cnode not in _CONN_SUSPENDED) and not (st and st["cancelled"])
            foreign = True
            fslot = 0
            tslot = 0
            if lua_conn and st:
                cb = None
                thref = None
                if wait_slot:
                    lr = H.read_u64(st["addr"] + 0x38) or 0
                    if lr:
                        wr = H.read_live_reference(lr)
                        if wr and wr["thread"]:
                            thref = wr
                else:
                    if st["kind"] <= 1 and st["callback_ptr"]:
                        cb = H.read_live_reference(st["callback_ptr"])
                    thref = cb if (cb and cb["thread"]) else None
                    if not thref and st["cached_ptr"]:
                        clr = H.read_live_reference(st["cached_ptr"])
                        if clr and clr["thread"]:
                            thref = clr
                if thref:
                    tg = H.read_thread_global(thref["thread"])
                    if tg:
                        tvf = None
                        if cb and cb["value_ref"] > 0:
                            vv = H.read_registry_tvalue(tg, cb["value_ref"])
                            if vv and vv["tt"] == H.TT_FUNCTION:
                                tvf = vv
                        if tvf:
                            foreign = _conn_env_foreign(H, tvf["value"], smt_addr, genv_addr, penv_addr)
                        else:
                            foreign = (tg != our_global)
                        if not st["cancelled"] and next_out < out_limit:
                            if tvf:
                                put_slot(next_out, tvf["raw"])
                                fslot = next_out
                                next_out += 1
                            if next_out < out_limit:
                                tref = thref["thread_ref"]
                                if tref > 0:
                                    tvt = H.read_registry_tvalue(tg, tref)
                                    if tvt and tvt["tt"] == H.TT_THREAD:
                                        put_slot(next_out, tvt["raw"])
                                        tslot = next_out
                                        next_out += 1
            once = bool(st and st["once"]) and not wait_slot
            return "%x %x %x %d %d %d %d %d %d" % (
                cnode, nd["slot"], graph, 1 if lua_conn else 0,
                1 if foreign else 0, 1 if enabled else 0, fslot, tslot,
                1 if once else 0)

        while cur and cur not in visited and len(visited) < 4096:
            visited.add(cur)
            nd = H.read_signal_node(cur)
            if not nd:
                break
            nxt = nd["next"]
            if cur != probe_node and nd["graph"] == graph:
                ln = emit_conn(cur)
                if ln:
                    lines.append(ln)
            cur = nxt
        for snode in list(_CONN_SUSPENDED.keys()):
            info = _CONN_SUSPENDED.get(snode) or {}
            if info.get("graph") != graph or snode in visited:
                continue
            ln = emit_conn(snode, disabled=True)
            if ln:
                lines.append(ln)
        out = ["OK %d %d %x" % (len(lines), next_out - base, graph)]
        out.extend(lines)
        return "\n".join(out)
    if cmd == "conndbg":
        slot_sig = int(parts[2])
        slot_probe = int(parts[3])
        tsig = slot(slot_sig)
        sig = H.read_signal_ud(tsig["value"])
        bind = H.read_signal_binding(sig["event"])
        tpr = slot(slot_probe)
        conn_ud = H.read_connection_ud(tpr["value"])
        pnode = H.read_signal_node(conn_ud["node"])
        pslot = H.read_signal_slot(pnode["slot"])
        lines = ["PROBE node=%x prev=%x lua=%d destroy=%x slot=%x graph=%x sfn=%x kind=%d" % (
            conn_ud["node"], pnode["prev_raw"], 1 if pnode["lua_flag"] else 0,
            pnode["destroy"], pnode["slot"], pnode["graph"], pslot["slot_fn"], pslot["kind"])]
        head = H.read_u64(pnode["graph"] + 8) or 0
        cur = head
        seen = set()
        while cur and cur not in seen and len(seen) < 64:
            seen.add(cur)
            nd = H.read_signal_node(cur)
            if not nd:
                break
            st = H.read_signal_slot(nd["slot"]) if nd["slot"] else None
            lines.append("N %x prev=%x lua=%d inv=%x destroy=%x slot=%x graph=%x sfn=%s kind=%s cancel=%s" % (
                cur, nd["prev_raw"], 1 if nd["lua_flag"] else 0, nd["invoke"],
                nd["destroy"], nd["slot"], nd["graph"],
                ("%x" % st["slot_fn"]) if st else "-",
                str(st["kind"]) if st else "-",
                str(st["cancelled"]) if st else "-"))
            cur = nd["next"]
        return "\n".join(lines)
    if cmd == "thrlist":
        srcm = parts[2] if len(parts) > 2 else "gc"
        base = int(parts[3]) if len(parts) > 3 else 8
        off = int(parts[4]) if len(parts) > 4 else 0
        maxn = int(parts[5]) if len(parts) > 5 else 180
        if srcm == "hb":
            tvt = slot(int(parts[6]))
            if not tvt or tvt["tt"] != H.TT_THREAD:
                return "ERR slot not thread"
            gph = H.read_u64(tvt["value"] + 0x20) or 0
            thrs = _hb_threads(R, H, gph)
        else:
            gp, _t = _gvm_gp(R, H)
            st = _gvm_scan(R, H, gp)
            thrs = st.get("threads") or []
        total = len(thrs)
        n = 0
        i = off
        while i < total and n < maxn:
            put_slot(base + n, H.encode_tvalue({"tt": H.TT_THREAD, "value": thrs[i], "extra": 0}))
            n += 1
            i += 1
        return "OK %d %d %d" % (n, i, total)
    if cmd == "thraddr":
        tv = slot(int(parts[2]))
        if not tv or tv["tt"] != H.TT_THREAD:
            return "OK 0"
        return "OK %x" % tv["value"]
    if cmd == "thrscript":
        slot_thr = int(parts[2]); slot_out = int(parts[3])
        tv = slot(slot_thr)
        if not tv or tv["tt"] != H.TT_THREAD:
            return "OK 0"
        thr = tv["value"]
        gp, _t = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        rev = {}
        for inst, envs in st["inst_envs"].items():
            for env in envs:
                rev[env] = inst
        lay = _stack_layout_load()
        ci_off = int(lay.get("thread_ci_off", 120))
        stride = int(lay.get("ci_stride", 48))
        func_off = int(lay.get("ci_func_off", 8))
        ci = H.read_u64(thr + ci_off) or 0
        steps = 0
        while ci and ci >= 0x10000 and steps < 512:
            fp = H.read_u64(ci + func_off)
            if fp:
                ftv = H.read_tvalue(fp)
                if ftv and ftv["tt"] == H.TT_FUNCTION:
                    cl = H.read_closure(ftv["value"])
                    if cl and not cl.get("isC"):
                        env = cl.get("env") or 0
                        inst = rev.get(env)
                        if inst:
                            rf = H.table_find(env, b"script")
                            raw = rf["val"]["raw"] if (rf and rf["val"]["tt"] == H.TT_USERDATA) else None
                            if raw and slot_out:
                                put_slot(slot_out, raw)
                                return "OK 1 %x %x" % (inst, env)
                            return "OK 2 %x %x" % (inst, env)
            ci -= stride
            steps += 1
        return "OK 0"
    if cmd == "thrinst":
        tv = slot(int(parts[2]))
        if not tv or tv["tt"] != H.TT_THREAD:
            return "OK 0"
        thr = tv["value"]
        ctx = H.read_u64(thr + 0x10) or 0
        cand = H.read_u64(ctx + 0x90) if ctx else 0
        inst = 0
        cls = ""
        if cand and cand > 0x10000:
            c = _live_script_cls(R, cand)
            if c:
                inst = cand
                cls = c
        if not inst:
            gp, _t = _gvm_gp(R, H)
            st = _gvm_scan(R, H, gp)
            rev = {}
            for ist, envs in st["inst_envs"].items():
                for env in envs:
                    rev[env] = ist
            lay = _stack_layout_load()
            ci_off = int(lay.get("thread_ci_off", 120))
            stride = int(lay.get("ci_stride", 48))
            func_off = int(lay.get("ci_func_off", 8))
            ci = H.read_u64(thr + ci_off) or 0
            steps = 0
            while ci and ci >= 0x10000 and steps < 512:
                fp = H.read_u64(ci + func_off)
                if fp:
                    ftv = H.read_tvalue(fp)
                    if ftv and ftv["tt"] == H.TT_FUNCTION:
                        cl = H.read_closure(ftv["value"])
                        if cl and not cl.get("isC"):
                            hit = rev.get(cl.get("env") or 0)
                            if hit:
                                inst = hit
                                try:
                                    cls = str(R.Inst(inst).cls or "")
                                except Exception:
                                    cls = ""
                                break
                ci -= stride
                steps += 1
        if not inst:
            return "OK 0"
        return "OK %x %s" % (inst, cls)
    if cmd == "thrfind":
        target = int(parts[2], 16) & 0xffffffffffffffff
        gp, _t = _gvm_gp(R, H)
        keys = _ptr_hash_keys(H, gp)
        if not keys:
            return "OK 0"
        hit = 0
        for thr in _hb_threads(R, H, gp):
            if _ptr_hash_with_keys(keys, thr) == target:
                hit = thr
                break
        if not hit:
            return "OK 0"
        inst, cls = _thread_inst_ctx(R, H, hit)
        if not inst:
            return "OK 0"
        return "OK %x %s" % (inst, cls)
    if cmd == "scriptthreads":
        gp, _t = _gvm_gp(R, H)
        seen = set()
        out = []
        for thr in _hb_threads(R, H, gp):
            inst, cls = _thread_inst_ctx(R, H, thr)
            if not inst or inst in seen or _inst_has_actor_parent(R, inst):
                continue
            seen.add(inst)
            out.append("%x" % inst)
        return "OK %d %s" % (len(out), " ".join(out))
    if cmd == "instpath":
        inst = int(parts[2], 16)
        segs = _inst_path_segments(R, H, inst)
        if not segs:
            return "OK 0"
        return "OK 1 " + " ".join(segs)
    if cmd == "connstate":
        node = int(parts[2], 16)
        slotp = int(parts[3], 16)
        graph = int(parts[4], 16)
        lua = int(parts[5])
        if node in _CONN_SUSPENDED and _CONN_SUSPENDED[node].get("graph") == graph:
            if lua and slotp:
                st = H.read_signal_slot(slotp)
                if st and (st["cancelled"] or st["consumed"]):
                    return "OK 0 1"
            return "OK 0 0"
        nd = H.read_signal_node(node)
        if not nd:
            return "OK 0 1"
        if nd["graph"] != graph or not nd["graph"]:
            return "OK 0 1"
        # A fired :Wait/:Once node is unlinked by Roblox without clearing its
        # graph field, so confirm the node is still reachable from the graph.
        cur = H.read_u64(graph + 8) or 0
        seen = set()
        found = False
        while cur and cur not in seen and len(seen) < 4096:
            if cur == node:
                found = True
                break
            seen.add(cur)
            cnd = H.read_signal_node(cur)
            if not cnd:
                break
            cur = cnd["next"]
        if not found:
            return "OK 0 1"
        if lua and slotp:
            st = H.read_signal_slot(slotp)
            if st and (st["cancelled"] or st["consumed"]):
                return "OK 0 1"
        return "OK 1 0"
    if cmd == "conndisable":
        node = int(parts[2], 16)
        slotp = int(parts[3], 16)
        graph = int(parts[4], 16)
        lua = int(parts[5])
        if node in _CONN_SUSPENDED:
            return "OK 0"
        nd = H.read_signal_node(node)
        if not nd or nd["graph"] != graph or not nd["graph"]:
            return "OK 0"
        if not _conn_unlink(H, graph, nd):
            raise RuntimeError("unlink failed")
        if not H.write(node + 0x20, struct.pack("<Q", 0)):
            raise RuntimeError("cannot clear node graph")
        _CONN_SUSPENDED[node] = {"graph": graph, "slot": slotp, "lua": lua,
                                 "flags": nd["prev_raw"] & 7}
        return "OK 1"
    if cmd == "connenable":
        node = int(parts[2], 16)
        slotp = int(parts[3], 16)
        graph = int(parts[4], 16)
        lua = int(parts[5])
        info = _CONN_SUSPENDED.get(node)
        if not info:
            nd = H.read_signal_node(node)
            if nd and nd["graph"] == graph and nd["graph"]:
                return "OK 1"
            return "OK 0"
        if info.get("graph") != graph:
            return "OK 0"
        nd = H.read_signal_node(node)
        if not nd:
            _CONN_SUSPENDED.pop(node, None)
            return "OK 0"
        if lua and slotp:
            st = H.read_signal_slot(slotp)
            if st and st["cancelled"]:
                _CONN_SUSPENDED.pop(node, None)
                return "OK 0"
        if not _conn_insert_head(H, graph, node, info.get("flags", 0)):
            raise RuntimeError("reinsert failed")
        _CONN_SUSPENDED.pop(node, None)
        return "OK 1"
    if cmd == "conndisconnect":
        node = int(parts[2], 16)
        slotp = int(parts[3], 16)
        graph = int(parts[4], 16)
        lua = int(parts[5])
        info = _CONN_SUSPENDED.pop(node, None)
        nd = H.read_signal_node(node)
        if nd and not info and nd["graph"] == graph and nd["graph"]:
            if not _conn_unlink(H, graph, nd):
                raise RuntimeError("unlink failed")
        if lua and slotp:
            st = H.read_signal_slot(slotp)
            if st and not st["cancelled"]:
                H.write(slotp + 0x20, b"\x01")
        if nd:
            H.write(node + 0x20, struct.pack("<Q", 0))
        return "OK"
    if cmd == "connconsume":
        node = int(parts[2], 16)
        slotp = int(parts[3], 16)
        graph = int(parts[4], 16)
        lua = int(parts[5])
        info = _CONN_SUSPENDED.pop(node, None)
        nd = H.read_signal_node(node)
        if nd and not info and nd["graph"] == graph and nd["graph"]:
            if not _conn_unlink(H, graph, nd):
                raise RuntimeError("unlink failed")
        if lua and slotp:
            st = H.read_signal_slot(slotp)
            if st and not st["consumed"]:
                H.write(slotp + 0xb6, b"\x01")
        if nd:
            H.write(node + 0x20, struct.pack("<Q", 0))
        return "OK"
    if cmd == "rawmtget":
        slot_obj = int(parts[2]); slot_out = int(parts[3])
        tv = slot(slot_obj)
        if not tv or tv["tt"] not in (H.TT_TABLE, H.TT_USERDATA):
            put_slot(slot_out, H.encode_tvalue({"tt": H.TT_NIL, "value": 0, "extra": 0}))
            return "OK 0"
        if tv["tt"] == H.TT_USERDATA:
            obj = tv["value"]
            raw = H.read(obj, 16)
            if not raw or len(raw) != 16:
                raise RuntimeError("unreadable userdata")
            stored = struct.unpack_from("<Q", raw, 8)[0]
            if not stored:
                put_slot(slot_out, H.encode_tvalue({"tt": H.TT_NIL, "value": 0, "extra": 0}))
                return "OK 0"
            mt = (stored - (obj + 8)) & 0xffffffffffffffff
            if not H.read_table(mt):
                raise RuntimeError("userdata metatable decode invalid (stored=0x%x mt=0x%x)" % (stored, mt))
            put_slot(slot_out, H.encode_tvalue({"tt": H.TT_TABLE, "value": mt, "extra": 0}))
            return "OK 1"
        tbl = H.read_table(tv["value"])
        if not tbl:
            raise RuntimeError("unreadable table")
        mt = tbl.get("metatable") or 0
        if not mt:
            put_slot(slot_out, H.encode_tvalue({"tt": H.TT_NIL, "value": 0, "extra": 0}))
            return "OK 0"
        put_slot(slot_out, H.encode_tvalue({"tt": H.TT_TABLE, "value": mt, "extra": 0}))
        return "OK 1"
    if cmd == "rawmtset":
        slot_obj = int(parts[2]); slot_mt = int(parts[3])
        tv = slot(slot_obj)
        if not tv or tv["tt"] not in (H.TT_TABLE, H.TT_USERDATA):
            raise RuntimeError("slot %d is not a table or userdata" % slot_obj)
        tvm = slot(slot_mt)
        mt_ptr = 0
        if tvm and tvm["tt"] == H.TT_TABLE:
            mt_ptr = tvm["value"]
        elif tvm and tvm["tt"] != H.TT_NIL:
            raise RuntimeError("new metatable must be a table or nil")
        if tv["tt"] == H.TT_USERDATA:
            obj = tv["value"]
            stored = (mt_ptr + obj + 8) & 0xffffffffffffffff if mt_ptr else 0
            if not H.write(obj + 8, struct.pack("<Q", stored)):
                raise RuntimeError("cannot write userdata metatable pointer")
            return "OK"
        if not H.write(tv["value"] + 16, struct.pack("<Q", mt_ptr)):
            raise RuntimeError("cannot write metatable pointer")
        return "OK"
    if cmd == "tinfo":
        tv = slot(int(parts[2]))
        if not tv or tv["tt"] != H.TT_TABLE:
            return "OK 0"
        t = H.read_table(tv["value"])
        if not t:
            return "OK 0"
        return "OK 1 ro=%d tmc=%d sa=%d ls=%d node=%x arr=%x mt=%x" % (
            t["readonly"], t["tmcache"], t["sizearray"], t["lsizenode"],
            t["node"], t["array"], t["metatable"] or 0)
    if cmd == "mcinfo":
        tv = slot(int(parts[2]))
        if not tv or tv["tt"] != H.TT_TABLE:
            return "OK 0"
        t = H.read_table(tv["value"])
        if not t:
            return "OK 0"
        arr = t["array"]
        out = []
        for ev in range(8):
            a = arr - (1 + ev) * 16
            b = H.read(a, 16) if a else None
            if not b or len(b) != 16:
                out.append("%d:?" % ev)
                continue
            tt, v, extra, num = H.decode_tvalue(b, 0)
            out.append("%d:%d:%x" % (ev, tt, v))
        return "OK ro=%d tmc=%d %s" % (t["readonly"], t["tmcache"], " ".join(out))
    if cmd == "mcset":
        slot_mt = int(parts[2]); ev = int(parts[3]); slot_val = int(parts[4])
        tv = slot(slot_mt)
        if not tv or tv["tt"] != H.TT_TABLE:
            raise RuntimeError("mcset: slot %d is not a table" % slot_mt)
        t = H.read_table(tv["value"])
        if not t:
            raise RuntimeError("mcset: unreadable table")
        if not (t["readonly"] & 2):
            raise RuntimeError("mcset: table has no metacache (readonly=%d)" % t["readonly"])
        raw = slot_raw(slot_val)
        addr = t["array"] - (1 + ev) * 16
        if not H.write(addr, raw):
            raise RuntimeError("mcset: write failed")
        tb = H.read(t["addr"] + 7, 1)
        if tb and (tb[0] & (1 << ev)):
            H.write(t["addr"] + 7, bytes([tb[0] & ~(1 << ev)]))
        return "OK"
    if cmd == "mcbyte":
        tv = slot(int(parts[2]))
        if not tv or tv["tt"] != H.TT_TABLE:
            raise RuntimeError("mcbyte: not a table")
        if not H.write(tv["value"] + 6, bytes([int(parts[3]) & 0xff])):
            raise RuntimeError("mcbyte: write failed")
        return "OK"
    if cmd in ("mmget", "mmset"):
        mm_names = ("__index", "__newindex", "__mode", "__namecall", "__call", "__iter",
                    "__len", "__eq", "__add", "__sub", "__mul", "__div", "__idiv", "__mod",
                    "__pow", "__unm", "__lt", "__le", "__concat", "__type", "__metatable")
        tv_mt = slot(int(parts[2]))
        ev = int(parts[3])
        if not tv_mt or tv_mt["tt"] != H.TT_TABLE:
            raise RuntimeError("mm: slot is not a table")
        if ev < 0 or ev >= len(mm_names):
            raise ValueError("mm: bad event %d" % ev)
        t = H.read_table(tv_mt["value"])
        if not t:
            raise RuntimeError("mm: unreadable table")
        mt_ptr = tv_mt["value"]
        if cmd == "mmget":
            slot_out = int(parts[4])
            raw = None
            if t["readonly"] & 2 and t["array"]:
                b = H.read(t["array"] - (1 + ev) * 16, 16)
                if b and len(b) == 16:
                    raw = b
            if raw is None:
                nd = H.table_find(mt_ptr, mm_names[ev].encode())
                if nd:
                    raw = nd["val"].get("raw")
            if not raw or len(raw) != 16:
                raw = struct.pack("<Qii", 0, 0, H.TT_NIL)
            put_slot(slot_out, raw)
            tt = struct.unpack_from("<i", raw, 12)[0]
            return "OK %d" % (0 if tt == H.TT_NIL else 1)
        slot_val = int(parts[4])
        raw = slot_raw(slot_val)
        tt = struct.unpack_from("<i", raw, 12)[0]
        applied = False
        if t["readonly"] & 2 and t["array"]:
            if not H.write(t["array"] - (1 + ev) * 16, raw):
                raise RuntimeError("mmset: cache write failed")
            if ev <= 7:
                tb = H.read(t["addr"] + 7, 1)
                if tb:
                    b = tb[0]
                    if tt == H.TT_NIL:
                        b |= (1 << ev)
                    else:
                        b &= ~(1 << ev) & 0xFF
                    H.write(t["addr"] + 7, bytes([b]))
            applied = True
        nd = H.table_find(mt_ptr, mm_names[ev].encode())
        if nd:
            if not H.write(nd["addr"], raw):
                raise RuntimeError("mmset: node write failed")
            applied = True
        return "OK %d" % (1 if applied else 0)
    if cmd == "udd":
        mode = int(parts[2])
        slot_thr = int(parts[3]); slot_obj = int(parts[4])
        tv_thr = slot(slot_thr)
        if not tv_thr or tv_thr["tt"] != H.TT_THREAD:
            raise RuntimeError("slot %d is not a thread" % slot_thr)
        gp = H.read_u64(tv_thr["value"] + 0x20)
        if not gp:
            raise RuntimeError("cannot resolve global state from thread")
        namecall_val = 0
        tv_obj = slot(slot_obj)
        if tv_obj and tv_obj["tt"] == H.TT_USERDATA:
            raw = H.read(tv_obj["value"], 16)
            if raw and len(raw) == 16:
                stored = struct.unpack_from("<Q", raw, 8)[0]
                if stored:
                    mt = (stored - (tv_obj["value"] + 8)) & 0xffffffffffffffff
                    if H.read_table(mt):
                        nd = H.table_find(mt, b"__namecall")
                        if nd and nd["val"]["tt"] == H.TT_FUNCTION:
                            namecall_val = nd["val"]["value"]
        key = (R.PID, gp)
        ent = _UDD.get(key)
        if ent is None:
            buf = H.read(gp, 0x3000)
            if not buf:
                raise RuntimeError("cannot read global state 0x%x" % gp)
            best = None
            for k in range(0, len(buf) - 72 + 1, 8):
                if struct.unpack_from("<i", buf, k + 12)[0] != H.TT_FUNCTION:
                    continue
                if struct.unpack_from("<i", buf, k + 28)[0] != H.TT_FUNCTION:
                    continue
                if struct.unpack_from("<i", buf, k + 44)[0] != H.TT_FUNCTION:
                    continue
                p0, p1, p2 = struct.unpack_from("<QQQ", buf, k + 48)
                # udd mode 1 zeroes these pointers; a previous prelude boot may
                # have already disabled udatadirect in this VM, so accept zeros.
                if any(p and p < 0x700000000000 for p in (p0, p1, p2)):
                    continue
                v0, v1, v2 = struct.unpack_from("<QQQ", buf, k)
                if not (v0 and v1 and v2):
                    continue
                cand = {"off": k, "fns": [p0, p1, p2], "tms": [v0, v1, v2]}
                if best is None:
                    best = cand
                if namecall_val and v2 == namecall_val:
                    best = cand
                    break
            if best is None:
                raise RuntimeError("udatadirect entry not found in global state 0x%x" % gp)
            ent = best
            _UDD[key] = ent
        off = ent["off"]
        if mode == 0:
            cur = struct.unpack("<QQQ", H.read(gp + off + 48, 24))
            return "OK %s" % ("1" if any(cur) else "0")
        if mode == 1:
            if any(ent["fns"]):
                if not H.write(gp + off + 48, b"\x00" * 24):
                    raise RuntimeError("cannot zero udatadirect pointers")
            return "OK 0x%x+0x%x" % (gp, off)
        if mode == 2:
            if any(ent["fns"]):
                if not H.write(gp + off + 48, struct.pack("<QQQ", *ent["fns"])):
                    raise RuntimeError("cannot restore udatadirect pointers")
            return "OK 0x%x+0x%x" % (gp, off)
        raise ValueError("bad udd mode")
    if cmd == "cglist":
        want = parts[2] if len(parts) > 2 else ""
        dm = R.get_datamodel()
        cg = None
        for ch in dm.children:
            if ch.cls == "CoreGui":
                cg = ch
                break
        if not cg:
            raise RuntimeError("CoreGui not found")
        node = cg.find(want) if want else cg
        if not node:
            return "OK NOWS"
        names = [str(x.name) for x in node.children]
        return "OK " + ",".join(names)
    if cmd == "ncstr":
        slot_thr = int(parts[2])
        tv_thr = slot(slot_thr)
        if not tv_thr or tv_thr["tt"] != H.TT_THREAD:
            raise RuntimeError("slot %d is not a thread" % slot_thr)
        ts = H.read_u64(tv_thr["value"] + 0x68) or 0
        if not ts:
            return "OK -"
        hdr = H.read(ts, 0x18)
        if not hdr or len(hdr) < 0x18 or hdr[0] != H.TT_STRING:
            return "OK -"
        ln = struct.unpack_from("<I", hdr, 0x14)[0]
        if ln <= 0 or ln > 256:
            return "OK -"
        data = H.read(ts + 0x18, ln)
        if not data:
            return "OK -"
        return "OK " + data.decode("utf-8", "replace")
    if cmd == "tablero":
        slot_obj = int(parts[2]); ro = int(parts[3])
        tv = slot(slot_obj)
        if not tv or tv["tt"] != H.TT_TABLE:
            raise RuntimeError("slot %d is not a table" % slot_obj)
        t = H.read_table(tv["value"])
        key = (R.PID, tv["value"])
        if not ro:
            if t:
                _TABLERO[key] = {"had_mc": bool(t["readonly"] & 2), "arr": t["array"]}
            if not H.write(tv["value"] + 6, b"\x00"):
                raise RuntimeError("cannot write readonly flag")
            return "OK"
        st = _TABLERO.pop(key, None)
        if t and st and st.get("had_mc") and t["array"] and t["array"] == st.get("arr"):
            # Refreezing a table that had a real metamethod cache: the frozen
            # layout (cache block before array) is still in place, so restore
            # the cache bit and resync slots/tmcache instead of leaving the
            # table "frozen without metacache" (game VM then loses __index for
            # userdata lookups, since it resolves keys by TString identity).
            names = (b"__index", b"__newindex", b"__mode", b"__namecall", b"__call", b"__iter",
                     b"__len", b"__eq", b"__add", b"__sub", b"__mul", b"__div", b"__idiv", b"__mod",
                     b"__pow", b"__unm", b"__lt", b"__le", b"__concat", b"__type", b"__metatable")
            nilraw = struct.pack("<Qii", 0, 0, H.TT_NIL)
            tmc = 0
            for ev, nm in enumerate(names):
                nd = H.table_find(tv["value"], nm)
                raw = nd["val"]["raw"] if nd else nilraw
                if not H.write(t["array"] - (1 + ev) * 16, raw):
                    raise RuntimeError("tablero: metacache write failed")
                if ev <= 7 and (not nd or nd["val"]["tt"] == H.TT_NIL):
                    tmc |= (1 << ev)
            if not H.write(tv["value"] + 7, bytes([tmc])):
                raise RuntimeError("cannot write tmcache")
            if not H.write(tv["value"] + 6, bytes([3])):
                raise RuntimeError("cannot write readonly flag")
            return "OK"
        if not H.write(tv["value"] + 6, bytes([1])):
            raise RuntimeError("cannot write readonly flag")
        return "OK"
    if cmd == "gamerenv":
        dm = R.get_datamodel()
        sc = None
        for ch in dm.children:
            if ch.cls == "ScriptContext":
                sc = ch
                break
        if sc is None:
            raise RuntimeError("ScriptContext not found")

        def _rq(a):
            b = H.read(a, 8)
            if not b or len(b) != 8:
                return 0
            return struct.unpack("<Q", b)[0]

        a1 = _rq(sc.addr + 0x2C0)
        if not a1:
            a1 = _rq(sc.addr + 0x278)
        g, _gthr = _gvm_gp(R, H)
        if not g:
            raise RuntimeError("no active global state")

        def _items(taddr):
            t = H.read_table(taddr)
            if not t:
                return None, []
            out = []
            sa = t["sizearray"]
            if sa and t["array"] and sa <= 100000:
                buf = H.read(t["array"], sa * 16)
                if buf:
                    for i in range(sa):
                        tt = struct.unpack_from("<i", buf, i * 16 + 12)[0]
                        if tt != 0:
                            out.append((("A", i + 1), tt, struct.unpack_from("<Q", buf, i * 16)[0]))
            lsz = t["lsizenode"]
            if lsz < 22 and t["node"]:
                n = 1 << lsz
                buf = H.read(t["node"], n * 32)
                if buf:
                    for i in range(n):
                        tt = struct.unpack_from("<i", buf, i * 32 + 12)[0]
                        ktw = struct.unpack_from("<I", buf, i * 32 + 28)[0]
                        ktt = ktw & 0xF
                        if tt == 0 and ktt == 0:
                            continue
                        kv = struct.unpack_from("<Q", buf, i * 32 + 16)[0]
                        v = struct.unpack_from("<Q", buf, i * 32)[0]
                        if ktt == H.TT_STRING:
                            kb = H.read_tstring_bytes(kv)
                            out.append((("S", kb if kb is not None else b""), tt, v))
                        elif ktt == H.TT_NUMBER:
                            out.append((("N", struct.unpack_from("<d", buf, i * 32 + 16)[0]), tt, v))
                        else:
                            out.append((("X%d" % ktt, kv), tt, v))
            return t, out

        groups, _c = H.gc_scan_candidates(g, mode=0)
        seen = set()
        target = None
        for grp in groups:
            addr, bs, nb = grp["addr"], grp["bs"], grp["nblocks"]
            data = H.read(addr + 0x40, nb * bs)
            if not data or len(data) != nb * bs:
                continue
            for idx, tt in grp["items"]:
                if tt != 7:
                    continue
                off = idx * bs
                if data[off] != 7 or data[off + 5]:
                    continue
                env = struct.unpack_from("<Q", data, off + 16)[0]
                if not env or env in seen:
                    continue
                seen.add(env)
                rf = H.table_find(env, b"_G")
                if not rf or rf["val"]["tt"] != 6:
                    continue
                gt = rf["val"]["value"]
                tg, items = _items(gt)
                if tg and len(items) == 963:
                    target = (env, gt, items)
                    break
            if target:
                break
        if not target:
            raise RuntimeError("game _G not found (%d envs)" % len(seen))
        env, gt, items = target
        lines = ["ROK %d" % len(items)]
        for k, tt, v in items:
            if k[0] == "S":
                lines.append("K" + k[1].hex())
            elif k[0] == "A":
                lines.append("A%d" % k[1])
            else:
                lines.append("X")
        rf = H.table_find(gt, b"g\xd0\xb5m")
        if rf and rf["val"]["tt"] == H.TT_STRING:
            sb = H.read_tstring_bytes(rf["val"]["value"])
            lines.append("G" + (sb or b"").hex())
        rf = H.table_find(env, b"shared")
        if rf and rf["val"]["tt"] == 6:
            _st, sitems = _items(rf["val"]["value"])
            for k, tt, v in sitems:
                if k[0] != "S":
                    continue
                kb = k[1].hex()
                if tt == H.TT_STRING:
                    sb = H.read_tstring_bytes(v)
                    lines.append("S" + kb + " " + (sb or b"").hex())
                elif tt == H.TT_BOOL:
                    lines.append("B" + kb + " " + ("1" if v else "0"))
        lines.append("END")
        return "\n".join(lines)
    if cmd == "dbgconsts":
        slot_fn = int(parts[2]); base = int(parts[3]); mx = int(parts[4])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        ci = H.read_closure(tv["value"])
        if not ci:
            raise RuntimeError("unreadable closure")
        if ci["isC"]:
            raise RuntimeError("C function has no constants")
        pr = ci["proto"]
        ph = H.read(pr, 0xb8) if pr else None
        if not ph or ph[0] != H.GC_PROTO:
            raise RuntimeError("unreadable proto at 0x%x" % pr)
        kptr = struct.unpack_from("<Q", ph, 0x48)[0]
        sizek = struct.unpack_from("<I", ph, 0xa4)[0]
        if sizek > 4096:
            raise RuntimeError("suspicious constant count %d" % sizek)
        nil_tv = H.encode_tvalue({"tt": H.TT_NIL, "value": 0, "extra": 0})
        o1 = None
        try:
            _dyn_engine()
            import namaka as _N
            o1 = _N.o1_consts_for(_proto_const_sig(H, ph, kptr, sizek))
        except Exception:
            o1 = None
        if o1 is not None:
            lim = min(len(o1), mx)
            over = []
            for i in range(lim):
                kind, val = o1[i]
                if kind == "nil":
                    raw = nil_tv
                elif kind == "bool":
                    raw = H.encode_tvalue({"tt": H.TT_BOOL, "value": 1 if val else 0})
                elif kind == "num":
                    raw = (val or b"")[:8].ljust(8, b"\x00") + b"\x00\x00\x00\x00" + struct.pack("<i", H.TT_NUMBER)
                elif kind == "str" and val is not None:
                    raw = nil_tv
                    over.append((i + 1, val))
                else:
                    raw = nil_tv
                put_slot(base + i, raw)
            resp = "OK %d" % len(o1)
            if over:
                resp += " S " + ",".join("%d=%s" % (ix, b.hex()) for ix, b in over)
            return resp
        n = min(sizek, mx)
        over = []
        for i in range(n):
            raw = H.read(kptr + i * 16, 16) if kptr else None
            if not raw:
                raise RuntimeError("cannot read constant %d" % i)
            ctt = struct.unpack_from("<i", raw, 12)[0]
            if ctt == H.TT_STRING:
                put_slot(base + i, nil_tv)
                sb = H.read_tstring_bytes(struct.unpack_from("<Q", raw, 0)[0])
                if sb is not None:
                    over.append((i + 1, sb))
                continue
            if ctt not in (H.TT_NIL, H.TT_BOOL, H.TT_NUMBER):
                raw = nil_tv
            put_slot(base + i, raw)
        resp = "OK %d" % sizek
        if over:
            resp += " S " + ",".join("%d=%s" % (ix, b.hex()) for ix, b in over)
        return resp
    if cmd == "protodump":
        slot_fn = int(parts[2]); maxc = int(parts[3]) if len(parts) > 3 else 40
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        ci = H.read_closure(tv["value"])
        if not ci:
            raise RuntimeError("unreadable closure")
        lines = ["CLOS 0x%x isC=%d proto=0x%x raw=%s" % (
            tv["value"], ci["isC"], ci.get("proto", 0), ci["raw"].hex())]
        if ci["isC"]:
            return "\n".join(lines)
        pr = ci["proto"]
        ph = H.read(pr, 0xb8) if pr else None
        if not ph:
            raise RuntimeError("unreadable proto")
        lines.append("PROTO 0x%x tt=%d" % (pr, ph[0]))
        for off in range(0, 0xb8, 16):
            lines.append("H %03x %s" % (off, ph[off:off+16].hex()))
        kptr = struct.unpack_from("<Q", ph, 0x48)[0]
        sizek = struct.unpack_from("<I", ph, 0xa4)[0]
        pptr = struct.unpack_from("<Q", ph, 0x18)[0]
        sizep = struct.unpack_from("<I", ph, 0xb4)[0]
        lines.append("K ptr=0x%x size=%d pptr=0x%x sizep=%d" % (kptr, sizek, pptr, sizep))
        for i in range(min(sizek, maxc)):
            raw = H.read(kptr + i * 16, 16) if kptr else None
            if not raw:
                lines.append("K%d unreadable" % i)
                continue
            tt = struct.unpack_from("<i", raw, 12)[0]
            val = struct.unpack_from("<Q", raw, 0)[0]
            ex = struct.unpack_from("<i", raw, 8)[0]
            extra = ""
            if tt == H.TT_STRING and val:
                th = H.read(val, 0x28)
                sb = H.read_tstring_bytes(val)
                extra = " shdr=%s sbytes=%s" % (
                    (th or b"").hex(), (sb or b"<nil>").hex())
            elif tt == H.TT_NUMBER:
                extra = " num=%r" % struct.unpack_from("<d", raw, 0)[0]
            lines.append("K%d tt=%d ex=%d val=0x%x raw=%s%s" % (
                i, tt, ex, val, raw.hex(), extra))
        return "\n".join(lines)
    if cmd == "funhash":
        slot_fn = int(parts[2])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            return "ERR not function"
        hh = _funhash_tv(H, tv)
        if not hh:
            return "ERR unreadable closure"
        return "OK " + hh
    if cmd == "fgchash":
        slot_fns = int(parts[2]); want = (parts[3] if len(parts) > 3 else "").strip().lower()
        tvfns = slot(slot_fns)
        if not tvfns or tvfns["tt"] != H.TT_TABLE:
            return "ERR fns not table"
        farr = _array_raw_tvalues(H, tvfns["value"])
        out = []
        if want:
            for idx, raw in enumerate(farr):
                tt, val, _ex, _num = H.decode_tvalue(raw, 0)
                if tt != H.TT_FUNCTION or not val:
                    continue
                if _funhash_tv(H, {"tt": tt, "value": val}) == want:
                    out.append("M %x" % (idx + 1))
        return "OK %d\n%s" % (len(out), "\n".join(out))
    if cmd == "fgcmeta":
        slot_fns = int(parts[2]); slot_filter = int(parts[3])
        tvfns = slot(slot_fns)
        if not tvfns or tvfns["tt"] != H.TT_TABLE:
            return "ERR fns not table"
        tvf = slot(slot_filter)
        if not tvf or tvf["tt"] != H.TT_TABLE:
            return "ERR filter not table"
        farr = _array_raw_tvalues(H, tvfns["value"])
        exp_const = []
        exp_up = []
        for key, dst in ((b"const", exp_const), (b"up", exp_up)):
            nd = H.table_find(tvf["value"], key)
            if nd and nd["val"]["tt"] == H.TT_TABLE:
                dst.extend(_array_raw_tvalues(H, nd["val"]["value"]))
        plan_const = [_tv_plan(H, e) for e in exp_const]
        plan_up = [_tv_plan(H, e) for e in exp_up]
        scache = {}
        out = []
        for idx, raw in enumerate(farr):
            tt, val, _ex, _num = H.decode_tvalue(raw, 0)
            if tt != H.TT_FUNCTION or not val:
                continue
            ci = H.read_closure(val)
            if not ci or ci["isC"]:
                continue
            pr = ci.get("proto", 0)
            ph = H.read(pr, 0xB8) if pr else None
            if not ph or ph[0] != H.GC_PROTO:
                continue
            if plan_const:
                kptr = struct.unpack_from("<Q", ph, 0x48)[0]
                sizek = struct.unpack_from("<I", ph, 0xA4)[0]
                if not kptr or sizek <= 0 or sizek > 65536:
                    continue
                kb = H.read(kptr, sizek * 16)
                if not kb or len(kb) != sizek * 16:
                    continue
                okc = True
                for plan in plan_const:
                    found = False
                    for ki in range(sizek):
                        kraw = kb[ki * 16:ki * 16 + 16]
                        ktt, kval, _ke, _kn = H.decode_tvalue(kraw, 0)
                        if _tv_equal_plan(H, ktt, kval, kraw, plan, scache):
                            found = True
                            break
                    if not found:
                        okc = False
                        break
                if not okc:
                    continue
            if plan_up:
                ups = H.closure_upvalues(val) if ci.get("nupvalues", 0) > 0 else None
                if not ups:
                    continue
                oku = True
                for plan in plan_up:
                    found = False
                    for rec in ups:
                        uv = rec["value"]
                        if _tv_equal_plan(H, uv["tt"], uv["value"], uv["raw"], plan, scache):
                            found = True
                            break
                    if not found:
                        oku = False
                        break
                if not oku:
                    continue
            out.append("M %x" % (idx + 1))
        return "OK %d\n%s" % (len(out), "\n".join(out))
    if cmd == "instaddrs":
        slot_tbl = int(parts[2])
        tv = slot(slot_tbl)
        if not tv or tv["tt"] != H.TT_TABLE:
            return "ERR not table"
        t = H.read_table(tv["value"])
        if not t or not t["array"] or t["sizearray"] <= 0:
            return "OK 0"
        sa = t["sizearray"]
        buf = H.read(t["array"], sa * 16)
        if not buf or len(buf) != sa * 16:
            return "ERR unreadable array"
        lines = []
        for i in range(sa):
            tt, val, extra, num = H.decode_tvalue(buf, i * 16)
            if tt != H.TT_USERDATA:
                continue
            hd = H.read(val, 0x20)
            if hd and len(hd) >= 0x18 and hd[3] == 0x1A and struct.unpack_from("<I", hd, 4)[0] == 16:
                inst = struct.unpack_from("<Q", hd, 0x10)[0]
                if inst:
                    lines.append("I %d %x" % (i + 1, inst))
        return "OK %d\n%s" % (len(lines), "\n".join(lines))
    if cmd == "udretarget":
        slot_ud = int(parts[2])
        target = int(parts[3], 16)
        tv = slot(slot_ud)
        if not tv or tv["tt"] != H.TT_USERDATA:
            return "ERR slot not userdata"
        ud = tv["value"]
        hd = H.read(ud, 0x20)
        if (not hd or hd[0] != H.GC_USERDATA or hd[3] != H.USERDATA_INSTANCE_TAG
                or struct.unpack_from("<I", hd, 4)[0] != 16):
            return "ERR not instance userdata"
        if not H.write(ud + 0x10, struct.pack("<Q", target)):
            return "ERR write failed"
        return "OK %x %x" % (ud, target)
    if cmd == "instaddr":
        slot_inst = int(parts[2])
        a = _slot_inst_addr(H, slot, slot_inst)
        return "OK %x" % a
    if cmd == "dbgsetconst":
        slot_fn = int(parts[2]); idx = int(parts[3]); slot_val = int(parts[4])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        ci = H.read_closure(tv["value"])
        if not ci or ci["isC"]:
            raise RuntimeError("not a Lua closure")
        pr = ci["proto"]
        ph = H.read(pr, 0xb8) if pr else None
        if not ph or ph[0] != H.GC_PROTO:
            raise RuntimeError("unreadable proto")
        kptr = struct.unpack_from("<Q", ph, 0x48)[0]
        sizek = struct.unpack_from("<I", ph, 0xa4)[0]
        if idx < 1 or idx > sizek or not kptr:
            raise RuntimeError("constant index %d out of range (%d)" % (idx, sizek))
        raw = slot_raw(slot_val)
        if not H.write(kptr + (idx - 1) * 16, raw):
            raise RuntimeError("cannot write constant")
        return "OK"
    if cmd == "protograft":
        slot_fn = int(parts[2]); slot_parent = int(parts[3]); idx = int(parts[4])
        tvp = slot(slot_parent)
        if not tvp or tvp["tt"] != H.TT_FUNCTION:
            raise RuntimeError("parent slot is not a function")
        cip = H.read_closure(tvp["value"])
        if not cip or cip["isC"]:
            raise RuntimeError("parent is not a Lua closure")
        ph = H.read(cip["proto"], 0xb8) if cip["proto"] else None
        if not ph or ph[0] != H.GC_PROTO:
            raise RuntimeError("unreadable parent proto")
        pptr = struct.unpack_from("<Q", ph, 0x18)[0]
        sizep = struct.unpack_from("<I", ph, 0xb4)[0]
        if sizep > 4096:
            raise RuntimeError("suspicious proto count %d" % sizep)
        if idx == 0:
            return "OK %d" % sizep
        if idx < 1 or idx > sizep or not pptr:
            raise RuntimeError("proto index %d out of range (%d)" % (idx, sizep))
        raw_child = H.read(pptr + (idx - 1) * 8, 8)
        if not raw_child:
            raise RuntimeError("cannot read child proto pointer")
        child = struct.unpack_from("<Q", raw_child, 0)[0]
        ch = H.read(child, 0xb8) if child else None
        if not ch or ch[0] != H.GC_PROTO:
            raise RuntimeError("bad child proto 0x%x" % child)
        stack_child = ch[4]
        nups_child = ch[5]
        tvf = slot(slot_fn)
        if not tvf or tvf["tt"] != H.TT_FUNCTION:
            raise RuntimeError("dummy slot is not a function")
        cif = H.read_closure(tvf["value"])
        if not cif or cif["isC"]:
            raise RuntimeError("dummy is not a Lua closure")
        if cif["nupvalues"] < nups_child:
            raise RuntimeError("dummy closure has %d upvalues, child proto needs %d" % (cif["nupvalues"], nups_child))
        dec = _opdecode_table(R)
        caps = None
        if nups_child:
            code_ptr = struct.unpack_from("<Q", ph, 0x50)[0]
            sizecode = struct.unpack_from("<I", ph, 0xB0)[0]
            if dec and code_ptr and 0 < sizecode <= 2000000:
                rawc = H.read(code_ptr, sizecode * 4)
                ins = _decode_code_words(rawc, dec) if rawc and len(rawc) == sizecode * 4 else None
                if ins:
                    for k, (pc, op, w) in enumerate(ins):
                        if op != 19 or ((w >> 16) & 0xFFFF) != idx - 1:
                            continue
                        cand = []
                        okcap = True
                        for j in range(nups_child):
                            if k + 1 + j >= len(ins):
                                okcap = False
                                break
                            pc2, op2, w2 = ins[k + 1 + j]
                            if op2 != 70:  # LOP_CAPTURE
                                okcap = False
                                break
                            cand.append(((w2 >> 8) & 0xFF, (w2 >> 16) & 0xFF))
                        if okcap:
                            caps = cand
                            break
        if nups_child:
            if caps is None:
                caps = [(0, 0)] * nups_child
            parent_upbase = tvp["value"] + cip["upvals_offset"]
            dummy_upbase = tvf["value"] + cif["upvals_offset"]
            updesc = []
            for i, (ctype, src) in enumerate(caps):
                if ctype == 2:  # LCT_UPVAL: copy the parent upref verbatim
                    if src >= cip["nupvalues"]:
                        raise RuntimeError("capture %d upval %d out of range (%d)" % (i, src, cip["nupvalues"]))
                    raw_up = H.read(parent_upbase + src * 16, 16)
                    if not raw_up or len(raw_up) != 16:
                        raise RuntimeError("cannot read parent upvalue %d" % src)
                else:  # LCT_VAL/LCT_REF: parent frame is not available, nil placeholder
                    raw_up = b"\x00" * 16
                if not H.write(dummy_upbase + i * 16, raw_up):
                    raise RuntimeError("cannot write dummy upvalue %d" % i)
                tt = struct.unpack_from("<i", raw_up, 12)[0]
                updesc.append("%d:%d/%d" % (ctype, src, tt))
            ccode_ptr = struct.unpack_from("<Q", ch, 0x50)[0]
            csizecode = struct.unpack_from("<I", ch, 0xB0)[0]
            if dec and ccode_ptr and 0 < csizecode <= 2000000:
                craw = H.read(ccode_ptr, csizecode * 4)
                cins = _decode_code_words(craw, dec) if craw and len(craw) == csizecode * 4 else None
                if cins:
                    for pc, op, w in cins:
                        if op != 10:  # LOP_SETUPVAL A B
                            continue
                        b = (w >> 16) & 0xFF
                        if b >= nups_child:
                            continue
                        tvb = H.read(dummy_upbase + b * 16, 16)
                        if not tvb or struct.unpack_from("<i", tvb, 12)[0] != H.TT_UPVAL:
                            raise RuntimeError("child writes upvalue %d without UpVal backing (capture %s)" % (
                                b, updesc[b] if b < len(updesc) else "?"))
            _dbg("protograft idx=%d nups=%d caps=%s" % (idx, nups_child, ",".join(updesc)))
        if not (H.write(tvf["value"] + 3, bytes([stack_child, 0, 0, nups_child])) and
                H.write(tvf["value"] + 24, struct.pack("<Q", child)) and
                H.write(tvf["value"] + 16, struct.pack("<Q", cip["env"]))):
            raise RuntimeError("protograft write failed")
        return "OK %d" % sizep
    if cmd == "protofind":
        slot_thr = int(parts[2]); slot_parent = int(parts[3]); idx = int(parts[4]); slot_out = int(parts[5])
        tvt = slot(slot_thr)
        if not tvt or tvt["tt"] != H.TT_THREAD:
            raise RuntimeError("slot %d is not a thread" % slot_thr)
        gp = H.read_u64(tvt["value"] + 0x20)
        if not gp:
            raise RuntimeError("cannot resolve global state from thread")
        tvp = slot(slot_parent)
        if not tvp or tvp["tt"] != H.TT_FUNCTION:
            raise RuntimeError("parent slot is not a function")
        cip = H.read_closure(tvp["value"])
        if not cip or cip["isC"]:
            raise RuntimeError("parent is not a Lua closure")
        ph = H.read(cip["proto"], 0xb8) if cip["proto"] else None
        if not ph or ph[0] != H.GC_PROTO:
            raise RuntimeError("unreadable parent proto")
        pptr = struct.unpack_from("<Q", ph, 0x18)[0]
        sizep = struct.unpack_from("<I", ph, 0xb4)[0]
        if idx < 1 or idx > sizep or not pptr:
            raise RuntimeError("proto index %d out of range (%d)" % (idx, sizep))
        child = struct.unpack_from("<Q", H.read(pptr + (idx - 1) * 8, 8), 0)[0]
        if not child:
            raise RuntimeError("bad child proto")
        groups, _cands = H.gc_scan_candidates(gp, mode=0)
        found = 0
        handles = R.suspend_threads(R.PID)
        try:
            for grp in groups:
                addr, ps, bs = grp["addr"], grp["ps"], grp["bs"]
                hd = H.read(addr, H.PAGE_HEADER_SIZE)
                pg = H.parse_page_header(addr, hd) if hd else None
                if not pg or pg["pageSize"] != ps or pg["blockSize"] != bs or pg["busy"] <= 0:
                    continue
                nb = (ps - H.PAGE_HEADER_SIZE) // bs
                if nb <= 0:
                    continue
                data = H.read(addr + H.PAGE_HEADER_SIZE, nb * bs)
                if not data or len(data) != nb * bs:
                    continue
                mask = H._page_free_mask(pg, data, nb)
                for gidx, tt in grp["items"]:
                    if tt != 7 or gidx >= nb or mask[gidx]:
                        continue
                    o = gidx * bs
                    if data[o] != 7 or data[o + 5]:
                        continue
                    if struct.unpack_from("<Q", data, o + 24)[0] != child:
                        continue
                    found = addr + H.PAGE_HEADER_SIZE + o
                    break
                if found:
                    break
            if found:
                put_slot(slot_out, H.encode_tvalue({"tt": H.TT_FUNCTION, "value": found, "extra": 0}))
                H.gc_shade_table(gp, table)
        finally:
            R.resume_threads(handles)
        if found:
            return "OK 1"
        return "OK 0"
    if cmd == "gcstop":
        slot_thr = int(parts[2]); mode = parts[3] if len(parts) > 3 else "set"
        tvt = slot(slot_thr)
        if not tvt or tvt["tt"] != H.TT_THREAD:
            raise RuntimeError("slot %d is not a thread" % slot_thr)
        globalp = H.read_u64(tvt["value"] + 0x20)
        if not globalp:
            raise RuntimeError("cannot resolve global state from thread")
        if mode == "run" or mode == "0":
            if not H.write(globalp + 0x10, b"\x00"):
                raise RuntimeError("cannot write gcdisabled")
        elif mode != "q":
            if not H.write(globalp + 0x10, b"\x01"):
                raise RuntimeError("cannot write gcdisabled")
        raw = H.read(globalp, 0x18)
        if not raw or len(raw) != 0x18:
            raise RuntimeError("cannot read global state")
        thresh, total = struct.unpack_from("<2Q", raw, 0)
        return "OK 0x%x %d %d %d %d %d" % (globalp, thresh, total, raw[0x10], raw[0x11], raw[0x12])
    if cmd == "gvmgcstop":
        # Toggle the GAME VM collector: "run"/"0" resumes it, "q" queries,
        # anything else (or no argument) stops it (gcdisabled=1).
        mode = parts[2] if len(parts) > 2 else "set"
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            raise RuntimeError("cannot resolve game global state")
        if mode == "run" or mode == "0":
            if not H.write(gp + 0x10, b"\x00"):
                raise RuntimeError("cannot start game gc")
        elif mode != "q":
            if not H.write(gp + 0x10, b"\x01"):
                raise RuntimeError("cannot stop game gc")
        raw = H.read(gp, 0x18)
        if not raw or len(raw) != 0x18:
            raise RuntimeError("cannot read game global state")
        thresh, total = struct.unpack_from("<2Q", raw, 0)
        return "OK 0x%x %d %d %d %d %d" % (gp, thresh, total, raw[0x10], raw[0x11], raw[0x12])
    if cmd == "gvmgp":
        gp, thr = _gvm_gp(R, H)
        if not gp:
            return "ERR no game VM global"
        return "OK 0x%x 0x%x" % (gp, thr)
    if cmd == "gvmimt":
        # Game VM's shared Instance userdata metatable (root userdata share the
        # same metatable as every other Instance userdata in that VM).
        slot_out = int(parts[2]) if len(parts) > 2 else 0
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            return "ERR no game VM global"
        groups, _tot = H.gc_scan_candidates(gp, mode=2)
        counts = {}
        for grp in groups:
            addr, ps, bs, nb = grp["addr"], grp["ps"], grp["bs"], grp["nblocks"]
            hd = H.read(addr, H.PAGE_HEADER_SIZE)
            pg = H.parse_page_header(addr, hd) if hd else None
            if not pg or pg["pageSize"] != ps or pg["blockSize"] != bs or pg["busy"] <= 0:
                continue
            data = H.read(addr + H.PAGE_HEADER_SIZE, nb * bs)
            if not data or len(data) != nb * bs:
                continue
            mask = H._page_free_mask(pg, data, nb)
            base = addr + H.PAGE_HEADER_SIZE
            for idx, tt in grp["items"]:
                if idx >= nb or mask[idx]:
                    continue
                o = idx * bs
                stored = struct.unpack_from("<Q", data, o + 8)[0]
                if not stored:
                    continue
                mt = (stored - (base + o + 8)) & 0xffffffffffffffff
                counts[mt] = counts.get(mt, 0) + 1
        if not counts:
            return "OK 0"
        mt, cnt = max(counts.items(), key=lambda kv: kv[1])
        if not H.read_table(mt):
            return "ERR bad instance mt 0x%x" % mt
        if slot_out:
            put_slot(slot_out, H.encode_tvalue({"tt": H.TT_TABLE, "value": mt, "extra": 0}))
        return "OK 0x%x %d" % (mt, cnt)
    if cmd == "gvmudmts":
        # Distinct metatables of the game VM's Instance userdata (scanned from the
        # game heap). Used to install temporary __index shims on the game VM.
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            return "ERR no game VM global"
        groups, _tot = H.gc_scan_candidates(gp, mode=2)
        counts = {}
        total = 0
        for grp in groups:
            addr, ps, bs, nb = grp["addr"], grp["ps"], grp["bs"], grp["nblocks"]
            hd = H.read(addr, H.PAGE_HEADER_SIZE)
            pg = H.parse_page_header(addr, hd) if hd else None
            if not pg or pg["pageSize"] != ps or pg["blockSize"] != bs or pg["busy"] <= 0:
                continue
            data = H.read(addr + H.PAGE_HEADER_SIZE, nb * bs)
            if not data or len(data) != nb * bs:
                continue
            mask = H._page_free_mask(pg, data, nb)
            base = addr + H.PAGE_HEADER_SIZE
            for idx, tt in grp["items"]:
                if idx >= nb or mask[idx]:
                    continue
                o = idx * bs
                if data[o] != tt or data[o + 3] != H.USERDATA_INSTANCE_TAG:
                    continue
                if struct.unpack_from("<I", data, o + 4)[0] != H.USERDATA_INSTANCE_LEN:
                    continue
                instp = struct.unpack_from("<Q", data, o + 0x10)[0]
                if not instp or not H.read_u64(instp + H.INSTANCE_CLASS_DESCRIPTOR_OFFSET):
                    continue
                stored = struct.unpack_from("<Q", data, o + 8)[0]
                if not stored:
                    continue
                ud = base + o
                mt = (stored - (ud + 8)) & 0xffffffffffffffff
                if not H.read_table(mt):
                    continue
                total += 1
                counts[mt] = counts.get(mt, 0) + 1
        lines = ["M %x %d" % (mt, c) for mt, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
        return "OK %d %d\n%s" % (total, len(counts), "\n".join(lines))
    if cmd == "tstrfind":
        needle = bytes.fromhex(parts[2])
        addrs = H.find_tstring_addrs([needle])[0]
        lines = ["OK %d" % len(addrs)]
        for a in addrs:
            hd = H.read(a, 0x18)
            hh = struct.unpack_from("<I", hd, 0x10)[0] if hd else 0
            nx = struct.unpack_from("<Q", hd, 8)[0] if hd else 0
            lines.append("T 0x%x hash=0x%08x next=0x%x" % (a, hh, nx))
        return "\n".join(lines)
    if cmd == "ptrfind":
        val = int(parts[2], 16)
        pat = struct.pack("<Q", val)
        hits = H.scan_patterns([pat])
        lines = ["OK %d" % len(hits)]
        for a, _i in hits:
            lines.append("P 0x%x" % a)
        return "\n".join(lines)
    if cmd == "memrd":
        addr = int(parts[2], 16)
        ln = int(parts[3], 16) if len(parts) > 3 else 0x40
        if ln > 0x4000:
            return "ERR too long"
        b = H.read(addr, ln)
        if not b:
            return "ERR unreadable"
        return "OK " + b.hex()
    if cmd == "gvmptrs":
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            return "ERR no game VM global"
        buf = H.read(gp, 0x800)
        if not buf:
            return "ERR unreadable"
        lines = []
        for off in range(0, 0x800 - 8, 8):
            w = struct.unpack_from("<Q", buf, off)[0]
            if w < 0x10000000000 or w > 0x7FFFFFFFFFFF:
                continue
            b = H.read(w, 32)
            if not b:
                continue
            lines.append("P %x %x %s" % (off, w, b.hex()))
        return "OK %d\n%s" % (len(lines), "\n".join(lines))
    if cmd == "gvmgs":
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            return "ERR no game VM global"
        off = int(parts[2], 0) if len(parts) > 2 else 0
        ln = int(parts[3], 0) if len(parts) > 3 else 0x100
        b = H.read(gp + off, ln)
        if not b:
            return "ERR unreadable"
        return "OK %x\n%s" % (gp, b.hex())
    if cmd == "gvmstrt":
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            return "ERR no game VM global"
        span = 0x800
        buf = H.read(gp, span)
        if not buf:
            return "ERR unreadable global_State"
        lines = []
        for off in range(0, span - 16, 8):
            hp = struct.unpack_from("<Q", buf, off)[0]
            nuse, size = struct.unpack_from("<ii", buf, off + 8)
            if hp < 0x10000 or size <= 0 or size > (1 << 20) or size < 4:
                continue
            if (size & (size - 1)) != 0:
                continue
            if nuse < 0 or nuse > size:
                continue
            nb = min(size, 512)
            arrp = H.read(hp, nb * 8)
            if not arrp:
                continue
            nz = 0
            okc = 0
            for i in range(nb):
                t = struct.unpack_from("<Q", arrp, i * 8)[0]
                if not t:
                    continue
                nz += 1
                hd = H.read(t, 0x18)
                if hd and hd[0] == H.GC_STRING and struct.unpack_from("<I", hd, 0x14)[0] < (1 << 20):
                    okc += 1
            if nz >= 1 and okc == nz:
                lines.append("CAND off=0x%x hash=0x%x nuse=%d size=%d sample=%d/%d" % (off, hp, nuse, size, okc, nz))
        if not lines:
            return "ERR no stringtable candidate"
        return "OK gp=0x%x\n%s" % (gp, "\n".join(lines))
    if cmd == "gvmstrfind" or cmd == "gvmstrins" or cmd == "gvmstrdel":
        gp, _thr = _gvm_gp(R, H)
        strt = _gvm_strt(R, H, gp)
        if not strt:
            return "ERR game stringtable not found"
        sz = strt["size"]
        arr = H.read(strt["hashp"], sz * 8)
        if not arr:
            return "ERR unreadable bucket array"
        def _str_walk():
            for i in range(sz):
                t = struct.unpack_from("<Q", arr, i * 8)[0]
                steps = 0
                while t and steps < 64:
                    hd = H.read(t, 0x18)
                    if not hd or hd[0] != H.GC_STRING:
                        break
                    ln = struct.unpack_from("<I", hd, 0x14)[0]
                    if ln > (1 << 20):
                        break
                    gt = H.read(t + 0x18, ln) if ln else b""
                    yield i, t, hd, gt
                    t = struct.unpack_from("<Q", hd, 8)[0]
                    steps += 1
        if cmd == "gvmstrfind":
            needle = bytes.fromhex(parts[2])
            lines = ["OK size=%d" % sz]
            for i, t, hd, gt in _str_walk():
                if gt == needle:
                    hh = struct.unpack_from("<I", hd, 0x10)[0]
                    nx = struct.unpack_from("<Q", hd, 8)[0]
                    lines.append("T 0x%x bucket=%d hash=0x%08x next=0x%x hdr=%s" % (
                        t, i, hh, nx, hd.hex()))
            return "\n".join(lines)
        slot_i = int(parts[2])
        tv = slot(slot_i)
        if not tv or tv["tt"] != H.TT_STRING:
            return "ERR slot %d is not a string" % slot_i
        v = tv["value"]
        vb = H.read_tstring_bytes(v)
        if vb is None:
            return "ERR cannot read slot TString"
        if cmd == "gvmstrins":
            match = None
            for i, t, hd, gt in _str_walk():
                if gt == vb:
                    match = (i, t, hd)
                    break
            if not match:
                return "ERR no game TString with these bytes (%d) yet" % len(vb)
            bi, gts, ghd = match
            ghash = struct.unpack_from("<I", ghd, 0x10)[0]
            if (ghash & (sz - 1)) != bi:
                return "ERR bucket/hash mismatch bucket=%d hash=0x%x" % (bi, ghash)
            vhd = H.read(v, 0x18)
            if not vhd:
                return "ERR cannot read slot TString header"
            oldhash = struct.unpack_from("<I", vhd, 0x10)[0]
            oldnext = struct.unpack_from("<Q", vhd, 8)[0]
            head = struct.unpack_from("<Q", arr, bi * 8)[0]
            if not H.write(v + 8, struct.pack("<Q", head)):
                return "ERR write v.next failed"
            if not H.write(v + 0x10, struct.pack("<I", ghash)):
                return "ERR write v.hash failed"
            if not H.write(strt["hashp"] + bi * 8, struct.pack("<Q", v)):
                return "ERR write bucket failed"
            return "OK v=0x%x bucket=%d head=0x%x hash=0x%08x oldhash=0x%08x oldnext=0x%x" % (
                v, bi, head, ghash, oldhash, oldnext)
        oldhash = int(parts[3], 16)
        oldnext = int(parts[4], 16)
        vhd = H.read(v, 0x18)
        if not vhd:
            return "ERR cannot read v header"
        ghash = struct.unpack_from("<I", vhd, 0x10)[0]
        bi = ghash & (sz - 1)
        head = struct.unpack_from("<Q", arr, bi * 8)[0]
        if head == v:
            nxt = struct.unpack_from("<Q", vhd, 8)[0]
            H.write(strt["hashp"] + bi * 8, struct.pack("<Q", nxt))
        else:
            cur = head
            steps = 0
            found = False
            while cur and steps < 128:
                chd = H.read(cur, 0x18)
                if not chd:
                    break
                nx = struct.unpack_from("<Q", chd, 8)[0]
                if nx == v:
                    H.write(cur + 8, struct.pack("<Q", struct.unpack_from("<Q", vhd, 8)[0]))
                    found = True
                    break
                cur = nx
                steps += 1
            if not found:
                return "ERR v not linked in bucket %d" % bi
        H.write(v + 8, struct.pack("<Q", oldnext))
        H.write(v + 0x10, struct.pack("<I", oldhash))
        return "OK unlinked bucket=%d" % bi
    if cmd == "mmpoke":
        mm_names_p = ("__index", "__newindex", "__mode", "__namecall", "__call", "__iter",
                      "__len", "__eq", "__add", "__sub", "__mul", "__div", "__idiv", "__mod",
                      "__pow", "__unm", "__lt", "__le", "__concat", "__type", "__metatable")
        tv_mt = slot(int(parts[2]))
        ev = int(parts[3])
        slot_val = int(parts[4])
        which = int(parts[5]) if len(parts) > 5 else 3
        if not tv_mt or tv_mt["tt"] != H.TT_TABLE:
            raise RuntimeError("mmpoke: slot is not a table")
        t = H.read_table(tv_mt["value"])
        if not t:
            raise RuntimeError("mmpoke: unreadable table")
        raw = slot_raw(slot_val)
        applied_a = 0
        applied_n = 0
        if which & 1:
            if not H.write(t["array"] - (1 + ev) * 16, raw):
                raise RuntimeError("mmpoke: array write failed")
            tb = H.read(t["addr"] + 7, 1)
            if tb and ev <= 7:
                b = tb[0]
                if struct.unpack_from("<i", raw, 12)[0] == H.TT_NIL:
                    b |= (1 << ev)
                else:
                    b &= ~(1 << ev) & 0xFF
                H.write(t["addr"] + 7, bytes([b]))
            applied_a = 1
        if which & 2:
            nd = H.table_find(tv_mt["value"], mm_names_p[ev].encode())
            if nd and H.write(nd["addr"], raw):
                applied_n = 1
        return "OK array=%d node=%d" % (applied_a, applied_n)
    if cmd == "mtdump":
        slot_t = int(parts[2]); mn = int(parts[3]) if len(parts) > 3 else 24
        tv = slot(slot_t)
        if not tv or tv["tt"] != H.TT_TABLE:
            return "ERR not a table"
        t = H.read_table(tv["value"])
        if not t:
            return "ERR unreadable table"
        lines = ["OK addr=%x arr=%x sa=%d node=%x ls=%d ro=%d tmc=%d" % (
            tv["value"], t["array"], t["sizearray"], t["node"], t["lsizenode"],
            t["readonly"], t["tmcache"])]
        for i in range(1, mn + 1):
            b = H.read(t["array"] - i * 16, 16)
            if not b or len(b) != 16:
                continue
            tt, val, extra, num = H.decode_tvalue(b, 0)
            if tt == H.TT_NIL:
                continue
            lines.append("NEG %d tt=%d val=%x extra=%d" % (i, tt, val, extra))
        n = 1 << t["lsizenode"]
        buf = H.read(t["node"], n * H.NODE_SIZE) if t["node"] else None
        if buf and len(buf) == n * H.NODE_SIZE:
            for i in range(min(n, 32)):
                off = i * H.NODE_SIZE
                ktword = struct.unpack_from("<i", buf, off + 28)[0]
                kt = ktword & 0xF
                if kt == H.TT_NIL:
                    continue
                kv = struct.unpack_from("<Q", buf, off + 16)[0]
                tt = buf[off]
                val = struct.unpack_from("<Q", buf, off)[0]
                if kt == H.TT_STRING:
                    ks = "S:" + (H.read_tstring_bytes(kv) or b"").hex()
                else:
                    ks = "K%d:%x" % (kt, kv)
                lines.append("NODE %d %s tt=%d val=%x" % (i, ks, tt, val))
        return "\n".join(lines)
    if cmd == "tabkeys":
        slot_t = int(parts[2]); mx = int(parts[3]) if len(parts) > 3 else 64
        tv = slot(slot_t)
        if not tv or tv["tt"] != H.TT_TABLE:
            raise RuntimeError("not a table")
        t = H.read_table(tv["value"])
        if not t:
            raise RuntimeError("unreadable table")
        n = 1 << t["lsizenode"]
        buf = H.read(t["node"], n * H.NODE_SIZE) if t["node"] else None
        lines = []
        if buf and len(buf) == n * H.NODE_SIZE:
            for i in range(min(n, mx)):
                off = i * H.NODE_SIZE
                ktword = struct.unpack_from("<i", buf, off + 28)[0]
                kt = ktword & 0xF
                if kt == H.TT_NIL:
                    continue
                kv = struct.unpack_from("<Q", buf, off + 16)[0]
                tt = buf[off]
                val = struct.unpack_from("<Q", buf, off)[0]
                if kt == H.TT_STRING:
                    ks = "S:" + (H.read_tstring_bytes(kv) or b"").hex()
                elif kt == H.TT_NUMBER:
                    ks = "N:" + repr(struct.unpack_from("<d", buf, off + 16)[0])
                else:
                    ks = "T%d:%x" % (kt, kv)
                lines.append("K %s V%d:%x" % (ks, tt, val))
        return "OK %d\n%s" % (len(lines), "\n".join(lines))
    if cmd == "gvmudstat":
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            return "ERR no game VM global"
        groups, _tot = H.gc_scan_candidates(gp, mode=0)
        hist = {}
        histmt = {}
        n_ud, n_inst = 0, 0
        samples = []
        for grp in groups:
            addr, ps, bs, nb = grp["addr"], grp["ps"], grp["bs"], grp["nblocks"]
            hd = H.read(addr, H.PAGE_HEADER_SIZE)
            pg = H.parse_page_header(addr, hd) if hd else None
            if not pg or pg["pageSize"] != ps or pg["blockSize"] != bs or pg["busy"] <= 0:
                continue
            data = H.read(addr + H.PAGE_HEADER_SIZE, nb * bs)
            if not data or len(data) != nb * bs:
                continue
            mask = H._page_free_mask(pg, data, nb)
            base = addr + H.PAGE_HEADER_SIZE
            for idx, tt in grp["items"]:
                if tt != H.GC_USERDATA or idx >= nb or mask[idx]:
                    continue
                o = idx * bs
                n_ud += 1
                tag = data[o + 3]
                hist[tag] = hist.get(tag, 0) + 1
                if tag == H.USERDATA_INSTANCE_TAG:
                    n_inst += 1
                    udaddr = base + o
                    stored = struct.unpack_from("<Q", data, o + 8)[0]
                    mt = (stored - (udaddr + 8)) & 0xffffffffffffffff if stored else 0
                    histmt[mt] = histmt.get(mt, 0) + 1
                    if len(samples) < 4:
                        ln = struct.unpack_from("<I", data, o + 4)[0]
                        instp = struct.unpack_from("<Q", data, o + 0x10)[0]
                        cd = H.read_u64(instp + H.INSTANCE_CLASS_DESCRIPTOR_OFFSET) if instp else None
                        samples.append("%x bs=%x ln=%d instp=%x cd=%s mt=%x" % (
                            udaddr, bs, ln, instp, ("%x" % cd) if cd else "0", mt))
        lines = ["UD %d INST %d" % (n_ud, n_inst)]
        lines += ["T %d %d" % (t, c) for t, c in sorted(hist.items(), key=lambda kv: -kv[1])[:12]]
        lines += ["M %x %d" % (m, c) for m, c in sorted(histmt.items(), key=lambda kv: -kv[1])[:12]]
        lines += ["S " + s for s in samples]
        return "OK\n" + "\n".join(lines)
    if cmd == "gvmprotos":
        flt = bytes.fromhex(parts[2]) if len(parts) > 2 and parts[2] != "-" else b""
        limit = int(parts[3]) if len(parts) > 3 else 20
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            return "ERR no game VM global"
        groups, _tot = H.gc_scan_candidates(gp, mode=4)
        out = []
        seen = 0
        for grp in groups:
            addr, ps, bs, nb = grp["addr"], grp["ps"], grp["bs"], grp["nblocks"]
            hd = H.read(addr, H.PAGE_HEADER_SIZE)
            pg = H.parse_page_header(addr, hd) if hd else None
            if not pg or pg["pageSize"] != ps or pg["blockSize"] != bs or pg["busy"] <= 0:
                continue
            if bs < 0xb8 or nb <= 0:
                continue
            data = H.read(addr + H.PAGE_HEADER_SIZE, nb * bs)
            if not data or len(data) != nb * bs:
                continue
            mask = H._page_free_mask(pg, data, nb)
            for idx, tt in grp["items"]:
                if idx >= nb or mask[idx]:
                    continue
                o = idx * bs
                if data[o] != H.GC_PROTO:
                    continue
                ph = data[o:o + 0xb8]
                # +0x38 is the proto's closure back-pointer (not source); debugname is
                # a self-relative TString pointer at +0x40.
                clos = struct.unpack_from("<Q", ph, 0x38)[0]
                relv = struct.unpack_from("<q", ph, 0x40)[0]
                dbgp = (addr + H.PAGE_HEADER_SIZE + o + 0x40 + relv) & 0xffffffffffffffff
                dbg = H.read_tstring(dbgp) if relv else None
                db = (dbg or "").encode("utf-8", "replace")
                if flt and flt not in db:
                    continue
                seen += 1
                if len(out) < limit:
                    pa = addr + H.PAGE_HEADER_SIZE + o
                    out.append("P %x k=%x line=%d sizek=%d sizecode=%d b0=%d b4=%d clos=%x dbgp=%x dbg=%r" % (
                        pa,
                        struct.unpack_from("<Q", ph, 0x48)[0],
                        struct.unpack_from("<I", ph, 0xa0)[0],
                        struct.unpack_from("<I", ph, 0xa4)[0],
                        struct.unpack_from("<I", ph, 0xa8)[0],
                        struct.unpack_from("<I", ph, 0xb0)[0],
                        struct.unpack_from("<I", ph, 0xb4)[0],
                        clos, dbgp, dbg))
        return "OK %d\n%s" % (seen, "\n".join(out))
    if cmd == "gvmscan":
        gp, _thr = _gvm_gp(R, H)
        if not gp:
            return "ERR no game VM global"
        st = _gvm_scan(R, H, gp, force=True)
        return "OK gp=0x%x envs=%d insts=%d clos=%d unmapped=%d thr=%d" % (
            gp, len(st["env_clos"]), len(st["inst_envs"]), len(st["all_clos"]),
            len(st["unmapped"]), len(st["threads"]))
    if cmd == "gvminsts":
        gp, _thr = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        lines = ["#INSTS %d" % len(st["inst_envs"])]
        for inst, envs in st["inst_envs"].items():
            env = st["primary"].get(inst) or envs[0]
            cls = name = parent = ""
            try:
                node = R.Inst(inst)
                cls = str(node.cls or "")
                name = str(node.name or "")
                if node.parent:
                    parent = "%x" % node.parent.addr
            except Exception:
                pass
            lines.append("I %x %x %s %s %s" % (inst, env, cls.encode("utf-8").hex(),
                                               parent, name.encode("utf-8").hex()))
        return "\n".join(lines)
    if cmd == "gvmthreads":
        gp, _thr = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        lines = ["#THR %d" % len(st["threads"])]
        for a in st["threads"]:
            lines.append("T %x" % a)
        return "\n".join(lines)
    if cmd == "gvmthrwalk":
        # Walk the game VM threads to find the frame(s) belonging to the script
        # environment of the given Instance and dump its register TValues.
        slot_inst = int(parts[2])
        gp, _thr = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        inst = _slot_inst_addr(H, slot, slot_inst)
        envs = st["inst_envs"].get(inst) or []
        if not envs:
            return "OK NOENV"
        env = st["primary"].get(inst) or envs[0]
        lay = _stack_layout_load()
        ci_off = int(lay.get("thread_ci_off", 120))
        stride = int(lay.get("ci_stride", 48))
        func_off = int(lay.get("ci_func_off", 8))
        base_off = int(lay.get("ci_base_off", 0))
        lines = ["OK env=%x threads=%d" % (env, len(st["threads"]))]
        found = 0
        for thr in st["threads"]:
            try:
                ci = H.read_u64(thr + ci_off)
            except Exception:
                continue
            steps = 0
            hit_ci = 0
            while ci and ci >= 0x10000 and steps < 512:
                fp = H.read_u64(ci + func_off)
                if fp:
                    tv = H.read_tvalue(fp)
                    if tv and tv["tt"] == H.TT_FUNCTION:
                        cl = H.read_closure(tv["value"])
                        if cl and not cl["isC"] and cl["env"] == env:
                            hit_ci = ci
                            break
                ci -= stride
                steps += 1
            if hit_ci:
                found += 1
                base = H.read_u64(hit_ci + base_off) or 0
                fp = H.read_u64(hit_ci + func_off)
                tv = H.read_tvalue(fp) if fp else None
                cls = H.read_closure(tv["value"]) if tv and tv["tt"] == H.TT_FUNCTION else None
                proto = cls["proto"] if cls and not cls.get("isC") else 0
                lines.append("THR %x ci=%x base=%x proto=%x" % (thr, hit_ci, base, proto))
                if base:
                    for i in range(0, 24):
                        rv = H.read_tvalue(base + i * 16)
                        if not rv:
                            continue
                        tt = rv["tt"]
                        if tt == H.TT_NIL:
                            continue
                        extra = ""
                        if tt == H.TT_USERDATA:
                            raw = H.read(rv["value"], 16)
                            if raw and len(raw) >= 16 and raw[3] == H.USERDATA_INSTANCE_TAG:
                                stored = struct.unpack_from("<Q", raw, 8)[0]
                                mt = (stored - (rv["value"] + 8)) & 0xffffffffffffffff if stored else 0
                                extra = "mt=%x" % mt
                        lines.append("R %d tt=%d val=%x %s" % (i, tt, rv["value"], extra))
                if found >= 4:
                    break
        lines.append("FOUND %d" % found)
        return "\n".join(lines)
    if cmd == "gvmscript":
        slot_inst = int(parts[2]); slot_fn = int(parts[3]); slot_env = int(parts[4])
        gp, _thr = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        inst = _slot_inst_addr(H, slot, slot_inst)
        envs = st["inst_envs"].get(inst) or []
        if not envs:
            return "OK NONE"
        env = st["primary"].get(inst) or envs[0]
        ca, pa = _gvm_main_closure(H, st["env_clos"].get(env) or [])
        if slot_fn:
            put_slot(slot_fn, H.encode_tvalue({"tt": H.TT_FUNCTION, "value": ca, "extra": 0}))
        if slot_env:
            put_slot(slot_env, H.encode_tvalue({"tt": H.TT_TABLE, "value": env, "extra": 0}))
        return "OK %x %x %x" % (env, ca, pa)
    if cmd == "scriptbc":
        slot_inst = int(parts[2])
        inst = _slot_inst_addr(H, slot, slot_inst)
        rb = _script_blob_read(H, inst)
        if not rb:
            return "OK NONE"
        return "OK " + rb[1].hex()
    if cmd == "scripthash":
        slot_inst = int(parts[2])
        inst = _slot_inst_addr(H, slot, slot_inst)
        rb = _script_blob_read(H, inst)
        if not rb:
            return "OK NONE"
        return "OK " + hashlib.sha384(rb[0]).hexdigest()
    if cmd == "scriptslot":
        slot_inst = int(parts[2])
        place = parts[3] if len(parts) > 3 else ""
        inst = _slot_inst_addr(H, slot, slot_inst)
        rb = _script_blob_read(H, inst)
        if not rb:
            return "OK NONE"
        path = _dyn_stage_locked(_rsb_container(rb[1]), place)
        return "OK " + path
    if cmd == "gvmenv":
        slot_inst = int(parts[2]); key_hex = parts[3]; slot_out = int(parts[4])
        key = bytes.fromhex(key_hex) if key_hex and key_hex != "-" else b""
        gp, _thr = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        inst = _slot_inst_addr(H, slot, slot_inst)
        envs = st["inst_envs"].get(inst) or []
        if not envs:
            return "OK NONE"
        env = st["primary"].get(inst) or envs[0]
        rf = H.table_find(env, key)
        if not rf:
            return "OK NIL"
        v = rf["val"]
        tt = v["tt"]
        if tt == H.TT_NIL:
            return "OK NIL"
        if tt == H.TT_STRING:
            sb = H.read_tstring_bytes(v["value"])
            if sb is None:
                return "OK NIL"
            return "OK S " + (sb.hex() if sb else "-")
        if slot_out:
            put_slot(slot_out, v["raw"])
        return "OK V %d" % tt
    if cmd == "gvmenvkeys":
        slot_inst = int(parts[2])
        gp, _thr = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        inst = _slot_inst_addr(H, slot, slot_inst)
        envs = st["inst_envs"].get(inst) or []
        if not envs:
            return "OK NONE"
        env = st["primary"].get(inst) or envs[0]
        t = H.read_table(env)
        if not t:
            raise RuntimeError("unreadable env table 0x%x" % env)
        lines = []
        lsz = t["lsizenode"]
        if lsz < 22 and t["node"]:
            n = 1 << lsz
            buf = H.read(t["node"], n * 32)
            if buf:
                for i in range(n):
                    o = i * 32
                    ktword = struct.unpack_from("<I", buf, o + 28)[0]
                    ktt = ktword & 0xF
                    vtt = struct.unpack_from("<i", buf, o + 12)[0]
                    if ktt == 0 and vtt == 0:
                        continue
                    kv = struct.unpack_from("<Q", buf, o + 16)[0]
                    if ktt == H.TT_STRING:
                        kb = H.read_tstring_bytes(kv)
                        if kb is not None:
                            lines.append("K " + (kb.hex() if kb else "-"))
                    elif ktt == H.TT_NUMBER:
                        lines.append("N %r" % struct.unpack_from("<d", buf, o + 16)[0])
                    elif ktt == H.TT_BOOL:
                        lines.append("B %d" % (1 if kv else 0))
                    else:
                        lines.append("X %d %x" % (ktt, kv))
        sa = t["sizearray"]
        if sa and t["array"] and sa <= 100000:
            buf = H.read(t["array"], sa * 16)
            if buf:
                for i in range(sa):
                    if struct.unpack_from("<i", buf, i * 16 + 12)[0] != 0:
                        lines.append("A %d" % (i + 1))
        return "OK %d\n%s" % (len(lines), "\n".join(lines))
    if cmd == "gvmenvkeysaddr":
        env = int(parts[2], 16)
        lines = _env_key_lines(H, env, with_types=True)
        return "OK %d\n%s" % (len(lines), "\n".join(lines))
    if cmd == "gvmisenv":
        env = int(parts[2], 16)
        gp, _thr = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        hit = env in st.get("env_clos", {})
        if not hit:
            for _inst, lst in st.get("inst_envs", {}).items():
                if env in lst:
                    hit = True
                    break
        if not hit and env in st.get("unmapped", []):
            hit = True
        return "OK 1" if hit else "OK 0"
    if cmd == "gvmenvdump":
        env = int(parts[2], 16); slot_base = int(parts[3]); cursor = int(parts[4])
        maxn = int(parts[5]) if len(parts) > 5 else 120
        t = H.read_table(env)
        if not t:
            raise RuntimeError("unreadable env table 0x%x" % env)
        entries = []
        lsz = t["lsizenode"]
        if lsz < 22 and t["node"]:
            n = 1 << lsz
            buf = H.read(t["node"], n * 32)
            if buf:
                for i in range(n):
                    o = i * 32
                    ktword = struct.unpack_from("<I", buf, o + 28)[0]
                    ktt = ktword & 0xF
                    vtt = struct.unpack_from("<i", buf, o + 12)[0]
                    if ktt == 0 and vtt == 0:
                        continue
                    if vtt == 0:
                        continue
                    kv = struct.unpack_from("<Q", buf, o + 16)[0]
                    vraw = buf[o:o + 16]
                    if ktt == H.TT_STRING:
                        kb = H.read_tstring_bytes(kv)
                        if kb is None:
                            continue
                        key = ("S", kb.hex() if kb else "-")
                    elif ktt == H.TT_NUMBER:
                        key = ("N", "%.17g" % struct.unpack_from("<d", buf, o + 16)[0])
                    elif ktt == H.TT_BOOL:
                        key = ("B", "1" if kv else "0")
                    else:
                        continue
                    entries.append((key, vraw))
        sa = t["sizearray"]
        if sa and t["array"] and sa <= 100000:
            buf = H.read(t["array"], sa * 16)
            if buf:
                for i in range(sa):
                    vtt = struct.unpack_from("<i", buf, i * 16 + 12)[0]
                    if vtt != 0:
                        entries.append((("N", "%d" % (i + 1)), buf[i * 16:i * 16 + 16]))
        total = len(entries)
        chunk = entries[cursor:cursor + maxn]
        lines = []
        nslots = 0
        for key, vraw in chunk:
            vtt = struct.unpack_from("<i", vraw, 12)[0]
            if vtt == H.TT_STRING:
                sb = H.read_tstring_bytes(struct.unpack_from("<Q", vraw, 0)[0])
                if sb is None:
                    continue
                val = ("S", sb.hex() if sb else "-")
            elif vtt == H.TT_NUMBER:
                val = ("N", "%.17g" % struct.unpack_from("<d", vraw, 0)[0])
            elif vtt == H.TT_BOOL:
                val = ("B", "1" if struct.unpack_from("<Q", vraw, 0)[0] else "0")
            else:
                idx = slot_base + nslots
                if idx > HUB_SIZE:
                    break
                put_slot(idx, vraw)
                nslots += 1
                val = ("V", "%d" % idx)
            lines.append("E %s %s %s %s" % (key[0], key[1], val[0], val[1]))
        nxt = cursor + len(chunk)
        more = 1 if nxt < total else 0
        return "OK %d %d %d\n%s" % (total, more, nxt, "\n".join(lines))
    if cmd == "gvmenvaddr":
        env = int(parts[2], 16); key_hex = parts[3]; slot_out = int(parts[4])
        key = bytes.fromhex(key_hex) if key_hex and key_hex != "-" else b""
        rf = H.table_find(env, key)
        if not rf:
            return "OK NIL"
        v = rf["val"]
        tt = v["tt"]
        if tt == H.TT_NIL:
            return "OK NIL"
        if tt == H.TT_STRING:
            sb = H.read_tstring_bytes(v["value"])
            if sb is None:
                return "OK NIL"
            return "OK S " + (sb.hex() if sb else "-")
        if slot_out:
            put_slot(slot_out, v["raw"])
        return "OK V %d" % tt
    if cmd == "gvmenvinst":
        slot_inst = int(parts[2]); slot_out = int(parts[3])
        gp, _thr = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        inst = _slot_inst_addr(H, slot, slot_inst)
        envs = st["inst_envs"].get(inst) or []
        if not envs:
            return "OK NONE"
        env = st["primary"].get(inst) or envs[0]
        if slot_out:
            put_slot(slot_out, H.encode_tvalue({"tt": H.TT_TABLE, "value": env, "extra": 0}))
        return "OK %x" % env
    if cmd == "gvmenvclos":
        env = int(parts[2], 16); idx = int(parts[3]); slot_out = int(parts[4])
        gp, _thr = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        lst = st["env_clos"].get(env) or []
        if idx < 1 or idx > len(lst):
            return "OK NONE"
        ca = lst[idx - 1][0]
        if slot_out:
            put_slot(slot_out, H.encode_tvalue({"tt": H.TT_FUNCTION, "value": ca, "extra": 0}))
        return "OK %x" % ca
    if cmd == "gvmunmapped":
        idx = int(parts[2]); slot_out = int(parts[3])
        gp, _thr = _gvm_gp(R, H)
        st = _gvm_scan(R, H, gp)
        envs = st["unmapped"]
        if idx <= 0 or idx > len(envs):
            return "OK 0 %d" % len(envs)
        env = envs[idx - 1]
        if slot_out:
            put_slot(slot_out, H.encode_tvalue({"tt": H.TT_TABLE, "value": env, "extra": 0}))
        return "OK 1 %x" % env
    if cmd == "gvmfirstfunc":
        env = int(parts[2], 16); slot_out = int(parts[3])
        fn = _env_first_function(H, env)
        if not fn:
            return "OK NONE"
        if slot_out:
            put_slot(slot_out, H.encode_tvalue({"tt": H.TT_FUNCTION, "value": fn, "extra": 0}))
        return "OK %x" % fn
    if cmd == "gvmprotofind":
        slot_parent = int(parts[2]); idx = int(parts[3]); slot_out = int(parts[4])
        gp, _thr = _gvm_gp(R, H)
        tvp = slot(slot_parent)
        if not tvp or tvp["tt"] != H.TT_FUNCTION:
            raise RuntimeError("parent slot is not a function")
        cip = H.read_closure(tvp["value"])
        if not cip or cip["isC"]:
            raise RuntimeError("parent is not a Lua closure")
        ph = H.read(cip["proto"], 0xb8) if cip["proto"] else None
        if not ph or ph[0] != H.GC_PROTO:
            raise RuntimeError("unreadable parent proto")
        pptr = struct.unpack_from("<Q", ph, 0x18)[0]
        sizep = struct.unpack_from("<I", ph, 0xb4)[0]
        if idx == 0:
            return "OK 2 %d" % sizep
        if idx < 1 or idx > sizep or not pptr:
            raise RuntimeError("proto index %d out of range (%d)" % (idx, sizep))
        raw_child = H.read(pptr + (idx - 1) * 8, 8)
        if not raw_child:
            raise RuntimeError("cannot read child proto pointer")
        child = struct.unpack_from("<Q", raw_child, 0)[0]
        if not child:
            raise RuntimeError("bad child proto")
        st = _gvm_scan(R, H, gp)
        las = st["proto_clos"].get(child) or []
        if not las:
            st = _gvm_scan(R, H, gp, force=True)
            las = st["proto_clos"].get(child) or []
        if not las:
            return "OK 0"
        put_slot(slot_out, H.encode_tvalue({"tt": H.TT_FUNCTION, "value": las[0], "extra": 0}))
        return "OK 1 %x" % las[0]
    if cmd == "protoinfo":
        slot_fn = int(parts[2])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        ci = H.read_closure(tv["value"])
        if not ci:
            raise RuntimeError("unreadable closure")
        if ci["isC"]:
            return "OK C %x" % (ci.get("debugname") or 0)
        pr = ci["proto"]
        ph = H.read(pr, 0xb8) if pr else None
        if not ph or ph[0] != H.GC_PROTO:
            raise RuntimeError("unreadable proto at 0x%x" % pr)
        kptr = struct.unpack_from("<Q", ph, 0x48)[0]
        sizek = struct.unpack_from("<I", ph, 0xa4)[0]
        lines = ["#PROTO %x nups=%d maxstk=%d vararg=%d flags=%d np=%d sizep=%d sizek=%d nup=%d env=%x" % (
            pr, ph[5], ph[4], ph[3], ph[6], ph[7],
            struct.unpack_from("<I", ph, 0xb4)[0], sizek, ci["nupvalues"], ci["env"])]
        if kptr and sizek <= 4096:
            for i in range(sizek):
                raw = H.read(kptr + i * 16, 16)
                if not raw:
                    break
                tt = struct.unpack_from("<i", raw, 12)[0]
                if tt == H.TT_STRING:
                    sb = H.read_tstring_bytes(struct.unpack_from("<Q", raw, 0)[0])
                    lines.append("S %d %s" % (i, sb.hex() if sb else "-"))
                elif tt == H.TT_NUMBER:
                    lines.append("N %d %r" % (i, struct.unpack_from("<d", raw, 0)[0]))
                elif tt == H.TT_BOOL:
                    lines.append("B %d %d" % (i, struct.unpack_from("<Q", raw, 0)[0] & 1))
                elif tt == H.TT_NIL:
                    lines.append("Z %d" % i)
                else:
                    lines.append("X %d %d" % (i, tt))
        return "\n".join(lines)
    if cmd == "ksetconst":
        slot_fn = int(parts[2]); idx = int(parts[3]); slot_src = int(parts[4])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        src = slot(slot_src)
        if not src:
            raise RuntimeError("slot %d empty" % slot_src)
        ci = H.read_closure(tv["value"])
        if not ci or ci["isC"]:
            raise RuntimeError("not a Lua closure")
        pr = ci["proto"]
        ph = H.read(pr, 0xb8) if pr else None
        if not ph or ph[0] != H.GC_PROTO:
            raise RuntimeError("unreadable proto")
        kptr = struct.unpack_from("<Q", ph, 0x48)[0]
        sizek = struct.unpack_from("<I", ph, 0xa4)[0]
        if idx < 1 or idx > sizek or not kptr:
            raise RuntimeError("constant index %d out of range (%d)" % (idx, sizek))
        H.write(kptr + (idx - 1) * 16, src["raw"])
        return "OK set %d tt=%d" % (idx, src["tt"])
    if cmd == "kconst":
        slot_fn = int(parts[2]); idx = int(parts[3]); slot_out = int(parts[4])
        tv = slot(slot_fn)
        if not tv or tv["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        ci = H.read_closure(tv["value"])
        if not ci:
            raise RuntimeError("unreadable closure")
        if ci["isC"]:
            raise RuntimeError("C closure has no constants")
        pr = ci["proto"]
        ph = H.read(pr, 0xb8) if pr else None
        if not ph or ph[0] != H.GC_PROTO:
            raise RuntimeError("unreadable proto")
        kptr = struct.unpack_from("<Q", ph, 0x48)[0]
        sizek = struct.unpack_from("<I", ph, 0xa4)[0]
        if idx < 1 or idx > sizek or not kptr:
            raise RuntimeError("constant index %d out of range (%d)" % (idx, sizek))
        raw = H.read(kptr + (idx - 1) * 16, 16)
        if not raw or len(raw) != 16:
            raise RuntimeError("cannot read constant")
        put_slot(slot_out, raw)
        return "OK %d" % struct.unpack_from("<i", raw, 12)[0]
    if cmd == "crypt":
        sub = parts[2]
        if sub == "b64e":
            data = bytes.fromhex(parts[3]) if len(parts) > 3 and parts[3] != "-" else b""
            import base64 as _b64
            return "OK " + _b64.b64encode(data).decode("ascii")
        if sub == "b64d":
            import base64 as _b64
            data = parts[3] if len(parts) > 3 and parts[3] != "-" else ""
            try:
                return "OK " + _b64.b64decode(data).hex()
            except Exception as ex:
                raise RuntimeError("base64 decode failed: %s" % ex)
        if sub == "rand":
            n = int(parts[3])
            if n < 0 or n > 1 << 20:
                raise RuntimeError("bad random size")
            import base64 as _b64
            return "OK " + _b64.b64encode(os.urandom(n)).decode("ascii")
        if sub == "hash":
            alg = parts[3].lower().replace("-", "_")
            if alg in ("sha3", "sha3256", "sha3_256"):
                alg = "sha3_256"
            data = bytes.fromhex(parts[4]) if len(parts) > 4 and parts[4] != "-" else b""
            try:
                h = hashlib.new(alg)
            except Exception:
                raise RuntimeError("unsupported hash algorithm: %s" % alg)
            h.update(data)
            return "OK " + h.hexdigest()
        if sub in ("enc", "dec"):
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from cryptography.hazmat.primitives import padding
            data = bytes.fromhex(parts[3]) if parts[3] != "-" else b""
            key = bytes.fromhex(parts[4]) if parts[4] != "-" else b""
            ivh = parts[5] if len(parts) > 5 else "-"
            if len(key) not in (16, 24, 32):
                key = hashlib.sha256(key).digest()
            if ivh != "-":
                iv = bytes.fromhex(ivh)
                if len(iv) > 16:
                    iv = iv[:16]
                elif len(iv) < 16:
                    iv = hashlib.sha256(iv).digest()[:16]
            elif sub == "enc":
                iv = os.urandom(16)
            else:
                raise RuntimeError("bad iv length")
            if sub == "enc":
                padder = padding.PKCS7(128).padder()
                padded = padder.update(data) + padder.finalize()
                enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
                ct = enc.update(padded) + enc.finalize()
                return "OK %s %s" % (iv.hex(), ct.hex())
            dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
            pt = dec.update(data) + dec.finalize()
            unpadder = padding.PKCS7(128).unpadder()
            pt = unpadder.update(pt) + unpadder.finalize()
            return "OK " + pt.hex()
        raise RuntimeError("unknown crypt sub: " + sub)
    if cmd == "lz4":
        sub = parts[2]
        if sub == "c":
            data = bytes.fromhex(parts[3]) if len(parts) > 3 and parts[3] != "-" else b""
            out = bytearray()
            n = len(data)
            i = 0
            while i < n:
                chunk = data[i:i + 65535]
                ln = len(chunk)
                tok = (15 << 4) if ln >= 15 else (ln << 4)
                out.append(tok)
                if ln >= 15:
                    rem = ln - 15
                    while rem >= 255:
                        out.append(255); rem -= 255
                    out.append(rem)
                out.extend(chunk)
                i += ln
            if n == 0:
                out.append(0)
            return "OK " + bytes(out).hex()
        if sub == "d":
            data = bytes.fromhex(parts[3]) if len(parts) > 3 and parts[3] != "-" else b""
            out = bytearray()
            i = 0
            n = len(data)
            while i < n:
                tok = data[i]; i += 1
                ll = tok >> 4
                ml = tok & 15
                if ll == 15:
                    while i < n:
                        b = data[i]; i += 1
                        ll += b
                        if b != 255: break
                if i + ll > n:
                    raise RuntimeError("lz4 literal overrun")
                out.extend(data[i:i + ll]); i += ll
                if i >= n: break
                if i + 2 > n:
                    raise RuntimeError("lz4 offset overrun")
                off = data[i] | (data[i + 1] << 8); i += 2
                if off == 0 or off > len(out):
                    raise RuntimeError("lz4 bad offset")
                if ml == 15:
                    while i < n:
                        b = data[i]; i += 1
                        ml += b
                        if b != 255: break
                ml += 4
                start = len(out) - off
                for k in range(ml):
                    out.append(out[start + k])
            return "OK " + bytes(out).hex()
        raise RuntimeError("unknown lz4 sub: " + sub)
    if cmd == "stackget" or cmd == "stackset":
        lay = _stack_layout_load()
        if not lay or int(lay.get("pid") or 0) not in (0, R.PID):
            return "ERR NOLAYOUT"
        level = int(parts[2]); index = int(parts[3]); slot_out = int(parts[4])
        slot_thr = int(parts[5]); slot_fn = int(parts[6])
        tvt = slot(slot_thr); tvf = slot(slot_fn)
        if not tvt or tvt["tt"] != H.TT_THREAD:
            raise RuntimeError("slot %d is not a thread" % slot_thr)
        if not tvf or tvf["tt"] != H.TT_FUNCTION:
            raise RuntimeError("slot %d is not a function" % slot_fn)
        L = tvt["value"]; W = tvf["value"]
        skip_fns = set()
        skip_target = 0
        dispatch_val = 0
        for pi in (7, 8):
            if len(parts) > pi:
                try:
                    si = int(parts[pi])
                except Exception:
                    si = 0
                if si:
                    tvs = slot(si)
                    if tvs and tvs["tt"] == H.TT_FUNCTION:
                        skip_fns.add(tvs["value"])
                        if pi == 7:
                            skip_target = tvs["value"]
                        else:
                            dispatch_val = tvs["value"]
        fwd_proto = H.read_u64(skip_target + 24) if skip_target else 0
        ci_w = _stack_find_frame(H, lay, L, W)
        if not ci_w:
            raise RuntimeError("wrapper frame not found on Lua stack")
        stride = int(lay["ci_stride"])
        func_off = int(lay["ci_func_off"])

        def _frame_func_val(ci):
            fp = H.read_u64(ci + func_off)
            if not fp or fp < 0x10000:
                return 0, None
            tv = H.read_tvalue(fp)
            if not tv or tv["tt"] != H.TT_FUNCTION:
                return 0, tv
            return tv["value"], tv

        def _frame_internal(ci):
            val, tv = _frame_func_val(ci)
            if not tv or tv["tt"] != H.TT_FUNCTION:
                return True
            if val in skip_fns or (dispatch_val and val == dispatch_val):
                return True
            if dispatch_val:
                oval, _ = _frame_func_val(ci - stride)
                if oval == dispatch_val:
                    return True
            if fwd_proto:
                cl = H.read_closure(val)
                if cl and not cl["isC"] and cl.get("proto") == fwd_proto:
                    return True
            return False

        target = ci_w
        if os.environ.get("HAUMEA_STACKDBG") == "1":
            try:
                def _cname(val):
                    cl = H.read_closure(val)
                    if not cl:
                        return "?"
                    if cl.get("isC"):
                        return "C:" + (H.read_tstring(cl.get("debugname") or 0) or "")
                    pr = cl.get("proto") or 0
                    if not pr:
                        return "L:"
                    pb = H.read(pr, 0x48)
                    if not pb:
                        return "L:?"
                    relv = struct.unpack_from("<q", pb, 0x40)[0]
                    if not relv:
                        return "L:"
                    dbgp = (pr + 0x40 + relv) & ((1 << 64) - 1)
                    return "L:" + (H.read_tstring(dbgp) or "")
                topci = H.read_u64(L + int(lay["thread_ci_off"]))
                cur = topci
                rows = []
                fi = 0
                while cur and cur >= 0x10000 and fi < 80:
                    val, tv = _frame_func_val(cur)
                    nm = _cname(val) if (tv and tv["tt"] == H.TT_FUNCTION and val) else "-"
                    b = H.read_u64(cur + int(lay["ci_base_off"]))
                    t = H.read_u64(cur + int(lay["ci_top_off"]))
                    cnt = ((t - b) // 16) if (b and t and t >= b) else -1
                    marks = ""
                    if cur == ci_w:
                        marks += "W"
                    if val in skip_fns:
                        marks += "SK"
                    if _frame_internal(cur):
                        marks += "IN"
                    rows.append("%d:%x %s v=%x c=%s%s" % (fi, cur, nm, val, cnt, ("[" + marks + "]") if marks else ""))
                    cur -= stride
                    fi += 1
                _dbg("stackdbg lvl=%d idx=%d w=%x fwdproto=%x :: %s" % (
                    level, index, W, fwd_proto, " | ".join(rows)))
            except Exception as ex:
                _dbg("stackdbg err %r" % (ex,))
        rem = level
        steps = 0
        while rem > 0 and steps < 512:
            target -= stride
            steps += 1
            if target < 0x10000:
                target = 0
                break
            if _frame_internal(target):
                continue
            rem -= 1
        if rem != 0 or not target:
            raise RuntimeError("unreadable target frame at level %d" % level)
        base = H.read_u64(target + int(lay["ci_base_off"]))
        top = H.read_u64(target + int(lay["ci_top_off"]))
        if not base or not top or top < base:
            raise RuntimeError("unreadable target frame at level %d" % level)
        count = (top - base) // 16
        if count > 4096:
            raise RuntimeError("implausible frame size %d" % count)
        if os.environ.get("HAUMEA_STACKDBG") == "1":
            _dbg("stackdbg pick lvl=%d ci=%x cnt=%d idx=%d" % (level, target, count, index))
        if cmd == "stackget":
            if index <= 0:
                n = min(count, 40)
                nil_raw = b"\x00" * 16
                for i in range(n):
                    raw = H.read(base + i * 16, 16)
                    if not raw:
                        put_slot(200 + i, nil_raw)
                        continue
                    put_slot(200 + i, raw if _tvalue_sane(H, raw) else nil_raw)
                return "OK %d" % count
            if index > count:
                return "OK NIL"
            raw = H.read(base + (index - 1) * 16, 16)
            if not raw or not _tvalue_sane(H, raw):
                return "OK NIL"
            put_slot(slot_out, raw)
            return "OK"
        if index < 1 or index > count:
            raise RuntimeError("stack slot %d out of range (%d)" % (index, count))
        raw = slot_raw(slot_out)
        fixed = _stack_tv_for_vm(H, L, slot(slot_out))
        if fixed is not None:
            raw = fixed
        if not H.write(base + (index - 1) * 16, raw):
            raise RuntimeError("cannot write stack slot %d" % index)
        return "OK"
    if cmd == "repsig":
        # repsig <slot_sig> <slot_arg>... : publish a replicated signal through
        # the engine's Signals::Publish (same path Helper.cpp ReplicateSignal uses).
        if len(parts) < 3:
            return "ERR repsig needs a signal slot"
        slot_sig = int(parts[2])
        arg_slots = [int(x) for x in parts[3:]]
        if len(arg_slots) > 12:
            return "ERR too many args"
        tv = slot(slot_sig)
        if not tv or tv["tt"] != H.TT_USERDATA:
            return "ERR signal slot not userdata"
        su = H.read_signal_ud(tv["value"])
        if not su:
            return "ERR not a signal userdata"
        bd = H.read_signal_binding(su["event"])
        if not bd:
            return "ERR unreadable signal binding"
        src = bd["source_ptr"]
        desc = bd["descriptor"]
        if not src or not desc:
            return "ERR bad signal binding"
        pbh = H.read(desc + 0x60, 24)
        if not pbh:
            return "ERR unreadable descriptor"
        pbeg, pend, _pcap = struct.unpack("<3Q", pbh)
        nparams = (pend - pbeg) // 0x70 if pend > pbeg else 0
        if nparams != len(arg_slots):
            return "ERR arg count %d != %d" % (len(arg_slots), nparams)
        base = R.get_base()
        if not base:
            return "ERR no base"
        ops_i32 = base + 0x92AF1F0
        ops_i64 = base + 0x92AF7D8
        ops_dbl = base + 0x92B0E20
        ops_shared = base + 0x92AF650
        variants = []
        for i, aslot in enumerate(arg_slots):
            pr = H.read(pbeg + i * 0x70, 0x70)
            if not pr:
                return "ERR unreadable parameter %d" % i
            ty = struct.unpack_from("<Q", pr, 8)[0]
            kb = H.read(ty + 0x30, 4)
            if not kb:
                return "ERR unreadable parameter type %d" % i
            kind = struct.unpack("<I", kb)[0]
            atv = slot(aslot)
            if not atv:
                return "ERR unreadable arg slot %d" % aslot
            if kind == 2:
                if atv["tt"] != H.TT_NUMBER:
                    return "ERR arg %d expects a number" % i
                data = struct.pack("<I", int(atv["num"]) & 0xFFFFFFFF)
                ops = ops_i32
            elif kind == 3:
                if atv["tt"] != H.TT_NUMBER:
                    return "ERR arg %d expects a number" % i
                data = struct.pack("<q", int(atv["num"]))
                ops = ops_i64
            elif kind == 4:
                if atv["tt"] != H.TT_NUMBER:
                    return "ERR arg %d expects a number" % i
                data = struct.pack("<f", float(atv["num"]))
                ops = ops_i32
            elif kind == 5:
                if atv["tt"] != H.TT_NUMBER:
                    return "ERR arg %d expects a number" % i
                data = struct.pack("<d", float(atv["num"]))
                ops = ops_dbl
            elif kind == 8:
                if atv["tt"] != H.TT_USERDATA:
                    return "ERR arg %d expects an Instance" % i
                hd = H.read(atv["value"], 0x20)
                if (not hd or hd[3] != H.USERDATA_INSTANCE_TAG
                        or struct.unpack_from("<I", hd, 4)[0] != H.USERDATA_INSTANCE_LEN):
                    return "ERR arg %d userdata is not an Instance" % i
                inst, ctrl = struct.unpack_from("<QQ", hd, 0x10)
                if not inst or not ctrl:
                    return "ERR arg %d instance is null" % i
                data = struct.pack("<QQ", inst, ctrl)
                ops = ops_shared
            elif kind == 33:
                if atv["tt"] != H.TT_USERDATA:
                    return "ERR arg %d expects an EnumItem" % i
                ib = H.read(atv["value"] + 0x10, 8)
                if not ib:
                    return "ERR arg %d unreadable enum userdata" % i
                item = struct.unpack("<Q", ib)[0]
                ib2 = H.read(item + 0x28, 0x10)
                if not ib2:
                    return "ERR arg %d unreadable enum item" % i
                idesc, ival = struct.unpack("<Qq", ib2)
                if idesc != ty:
                    return "ERR arg %d enum type mismatch" % i
                data = struct.pack("<I", ival & 0xFFFFFFFF)
                ops = ops_i32
            else:
                return "ERR unsupported parameter kind %d" % kind
            variants.append(struct.pack("<QQ", ty, ops) + data.ljust(64, b"\0"))
        buf = R.valloc(0x1000, 0x04)
        if not buf:
            return "ERR valloc failed"
        try:
            voff = 0x100
            toff = 0xA00
            end = buf + voff + len(variants) * 0x50
            if not R.wmem(buf, struct.pack("<3Q", buf + voff, end, end)):
                return "ERR args write failed"
            if variants and not R.wmem(buf + voff, b"".join(variants)):
                return "ERR variants write failed"
            if not R.wmem(buf + toff, b"\0" * 24):
                return "ERR target write failed"
            s1 = R.rq(src)
            pub = R.rq(s1 + 0x18) if s1 else None
            if not pub:
                return "ERR no publish function"
            ok, rax = R.call_native(pub, rcx=src, rdx=desc, r8=buf, r9=buf + toff, timeout_ms=5000)
        finally:
            R.vfree(buf)
        if not R.process_alive():
            return "ERR client died"
        if not ok:
            return "ERR publish timeout"
        return "OK %x" % (rax or 0)
    if cmd == "promptfire":
        # promptfire <slot_inst> : call ProximityPrompt::onTriggered on the prompt Instance.
        if len(parts) < 3:
            return "ERR promptfire needs an instance slot"
        slot_inst = int(parts[2])
        inst = _slot_inst_addr(H, slot, slot_inst)
        base = R.get_base()
        if not base:
            return "ERR no base"
        ok, rax = R.call_native(base + 0x3B5C370, rcx=inst, rdx=0, r8=0, r9=0, timeout_ms=5000)
        if not R.process_alive():
            return "ERR client died"
        if not ok:
            return "ERR call timeout"
        return "OK %x" % (rax or 0)
    if cmd == "ncall":
        if len(parts) < 3:
            raise ValueError("ncall needs a target address")
        fn = int(parts[2], 16)
        args = [int(parts[3 + i], 16) if len(parts) > 3 + i else 0 for i in range(4)]
        to = int(os.environ.get("HAUMEA_NCALL_TIMEOUT", "8000"))
        ok, rax = R.call_native(fn, args[0], args[1], args[2], args[3], timeout_ms=to)
        if not ok:
            return "OK TIMEOUT"
        return "OK %x" % rax
    raise ValueError("unknown hx op: " + cmd)


def _hx(body):
    tag = (body[:60] if isinstance(body, (bytes, bytearray)) else str(body)[:60]).decode("utf-8", "replace") if isinstance(body, (bytes, bytearray)) else str(body)[:60]
    t0 = time.time()
    _dbg("hx begin %s" % tag)
    try:
        with _DYN_LOCK:
            return _hx_locked(body)
    finally:
        _dbg("hx end %s dt=%.3f" % (tag.split(" ", 2)[0] if tag else "?", time.time() - t0))


def _resolve(rel):
    rel = (rel or "").replace("\\", "/").strip()
    while rel.startswith("/"):
        rel = rel[1:]
    root = os.path.realpath(WORKSPACE)
    full = os.path.realpath(os.path.join(root, rel))
    if full != root and not full.startswith(root + os.sep):
        raise ValueError("path escapes workspace")
    return full


def _read(rel):
    p = _resolve(rel)
    if not os.path.isfile(p):
        raise FileNotFoundError("no such file: " + (rel or ""))
    with open(p, "rb") as f:
        data = f.read()
    return data.decode("utf-8", "replace")


def _write(rel, data, append=False):
    p = _resolve(rel)
    if not (rel or "").strip() or os.path.isdir(p):
        raise ValueError("invalid file path: " + (rel or ""))
    parent = os.path.dirname(p)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(p, "ab" if append else "wb") as f:
        f.write(data)
    return str(len(data))


def _list(rel):
    p = _resolve(rel)
    if not os.path.isdir(p):
        raise FileNotFoundError("no such folder: " + (rel or ""))
    base = (rel or "").replace("\\", "/").strip("/")
    out = []
    for name in sorted(os.listdir(p)):
        full = os.path.join(p, name)
        pre = (base + "/") if base else ""
        out.append(pre + name)
    return "\n".join(out)


def _resolve_any(rel):
    rel = (rel or "").replace("\\", "/").strip()
    while rel.startswith("/"):
        rel = rel[1:]
    root = os.path.realpath(WORKSPACE)
    full = os.path.realpath(rel if os.path.isabs(rel) else os.path.join(root, rel))
    if full != root and not full.startswith(root + os.sep):
        raise ValueError("path escapes workspace")
    return full


_QUEUE_FILE = os.path.join(WORKSPACE, "teleport_queue.json")


def _queue_load():
    try:
        with open(_QUEUE_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, list):
            return [e for e in d if isinstance(e, dict) and isinstance(e.get("src"), str)]
    except Exception:
        pass
    return []


def _queue_save(entries):
    try:
        os.makedirs(WORKSPACE, exist_ok=True)
        with open(_QUEUE_FILE, "w", encoding="utf-8") as f:
            json.dump(entries, f)
    except OSError:
        pass


def _queue_add(place, job, src):
    entries = _queue_load()
    entries.append({"place": str(place), "job": str(job), "src": str(src)})
    _queue_save(entries)
    return len(entries)


def _queue_take(place, job):
    place = str(place)
    job = str(job)
    entries = _queue_load()
    taken = []
    remain = []
    for e in entries:
        if str(e.get("place") or "") != place or str(e.get("job") or "") != job:
            taken.append(e["src"])
        else:
            remain.append(e)
    if taken:
        _queue_save(remain)
    return taken


def _active_exe_path():
    pid = _hx_active_pid()
    if not pid:
        return ""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.OpenProcess.restype = wt.HANDLE
    k32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    k32.QueryFullProcessImageNameW.restype = wt.BOOL
    k32.CloseHandle.argtypes = [wt.HANDLE]
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        n = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return buf.value
        return ""
    finally:
        k32.CloseHandle(h)


def _content_url(rel):
    src = _resolve_any(rel)
    if not os.path.isfile(src):
        raise FileNotFoundError("no such file: " + (rel or ""))
    exe = _active_exe_path()
    if not exe:
        raise RuntimeError("cannot resolve Roblox executable path")
    content = os.path.join(os.path.dirname(exe), "content")
    if not os.path.isdir(content):
        raise RuntimeError("Roblox content directory not found: " + content)
    with open(src, "rb") as f:
        data = f.read()
    base = os.path.basename(src)
    safe = "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in base)[:64] or "asset"
    name = "haumea_%s_%s" % (hashlib.sha1(data).hexdigest()[:12], safe)
    dst = os.path.join(content, name)
    if not os.path.isfile(dst) or os.path.getsize(dst) != len(data):
        with open(dst, "wb") as f:
            f.write(data)
    return "rbxasset://" + name


def _user32():
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.OpenClipboard.argtypes = [wt.HWND]
    u32.OpenClipboard.restype = wt.BOOL
    u32.EmptyClipboard.restype = wt.BOOL
    u32.CloseClipboard.restype = wt.BOOL
    u32.GetClipboardData.argtypes = [wt.UINT]
    u32.GetClipboardData.restype = wt.HANDLE
    u32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
    u32.SetClipboardData.restype = wt.HANDLE
    return u32


def _kernel32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    k32.GlobalAlloc.restype = wt.HGLOBAL
    k32.GlobalLock.argtypes = [wt.HGLOBAL]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [wt.HGLOBAL]
    k32.GlobalUnlock.restype = wt.BOOL
    return k32


def _set_clipboard(text):
    u32 = _user32()
    k32 = _kernel32()
    if not u32.OpenClipboard(None):
        raise OSError("OpenClipboard failed")
    try:
        u32.EmptyClipboard()
        data = (text + "\x00").encode("utf-16le")
        h = k32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        if not h:
            raise OSError("GlobalAlloc failed")
        ptr = k32.GlobalLock(h)
        if not ptr:
            raise OSError("GlobalLock failed")
        ctypes.memmove(ptr, data, len(data))
        k32.GlobalUnlock(h)
        if not u32.SetClipboardData(13, h):  # CF_UNICODETEXT
            raise OSError("SetClipboardData failed")
    finally:
        u32.CloseClipboard()
    return len(text)


def _get_clipboard():
    u32 = _user32()
    k32 = _kernel32()
    if not u32.OpenClipboard(None):
        raise OSError("OpenClipboard failed")
    try:
        h = u32.GetClipboardData(13)
        if not h:
            return ""
        ptr = k32.GlobalLock(h)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            k32.GlobalUnlock(h)
    finally:
        u32.CloseClipboard()


def _is_roblox_active():
    try:
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.GetForegroundWindow.restype = wt.HWND
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return False
        buf = ctypes.create_unicode_buffer(64)
        u32.GetClassNameW(hwnd, buf, 64)
        return buf.value.upper() == "WINDOWSCLIENT"
    except Exception:
        return False


class _WSConn:
    """Minimal RFC6455 client used by the WebSocket executor API."""

    def __init__(self, url):
        self.url = url
        self.sock = None
        self.buf = bytearray()
        self.closed = False
        self.events = []
        self.lock = threading.Lock()
        self.send_lock = threading.Lock()

    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self.buf)))
            if not chunk:
                raise OSError("socket closed")
            self.buf.extend(chunk)
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def connect(self, timeout=15.0):
        url = self.url
        for _hop in range(5):
            res = self._connect_once(url, timeout)
            if res is None:
                return
            url = urllib.parse.urljoin(url, res)
            u2 = urllib.parse.urlsplit(url)
            if u2.scheme == "https":
                url = "wss://" + url[len("https://"):]
            elif u2.scheme == "http":
                url = "ws://" + url[len("http://"):]
        raise OSError("too many websocket redirects")

    def _connect_once(self, url, timeout=15.0):
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("ws", "wss"):
            raise ValueError("unsupported scheme")
        host = u.hostname
        if not host:
            raise ValueError("missing host")
        port = u.port or (443 if u.scheme == "wss" else 80)
        path = u.path or "/"
        if u.query:
            path += "?" + u.query
        raw = socket.create_connection((host, port), timeout=timeout)
        if u.scheme == "wss":
            ctx = ssl.create_default_context()
            raw = ctx.wrap_socket(raw, server_hostname=host)
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        hosthdr = host if u.port is None else "%s:%d" % (host, port)
        hdr = (
            "GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nUser-Agent: Haumea/2.0\r\n\r\n"
        ) % (path, hosthdr, key)
        raw.sendall(hdr.encode("utf-8"))
        resp = bytearray()
        while b"\r\n\r\n" not in resp:
            chunk = raw.recv(4096)
            if not chunk:
                raise OSError("handshake closed")
            resp.extend(chunk)
            if len(resp) > 65536:
                raise OSError("handshake too large")
        head, _, rest = bytes(resp).partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        parts = lines[0].split(b" ", 2)
        hdrs = {}
        for line in lines[1:]:
            if b":" in line:
                k, v = line.split(b":", 1)
                hdrs[k.strip().lower()] = v.strip()
        if len(parts) < 2 or parts[1] != b"101":
            try:
                raw.close()
            except Exception:
                pass
            loc = hdrs.get(b"location")
            if parts[1] in (b"301", b"302", b"303", b"307", b"308") and loc:
                return loc.decode("latin1", "replace")
            raise OSError("handshake failed: " + lines[0].decode("latin1", "replace"))
        acc = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest())
        if hdrs.get(b"sec-websocket-accept") != acc:
            raise OSError("bad websocket accept")
        self.sock = raw
        self.buf = bytearray(rest)
        raw.settimeout(None)
        threading.Thread(target=self._reader, daemon=True).start()
        return None

    def _reader(self):
        frag = bytearray()
        try:
            while True:
                b0, b1 = self._recv_exact(2)
                fin = b0 & 0x80
                opcode = b0 & 0x0F
                masked = b1 & 0x80
                ln = b1 & 0x7F
                if ln == 126:
                    ln = struct.unpack(">H", self._recv_exact(2))[0]
                elif ln == 127:
                    ln = struct.unpack(">Q", self._recv_exact(8))[0]
                mask = self._recv_exact(4) if masked else None
                data = self._recv_exact(ln) if ln else b""
                if mask:
                    data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
                if opcode == 0x8:
                    self._mark_closed()
                    break
                if opcode == 0x9:
                    try:
                        self._send_frame(0xA, data)
                    except Exception:
                        pass
                    continue
                if opcode == 0xA:
                    continue
                if opcode in (0x0, 0x1, 0x2):
                    frag.extend(data)
                    if fin:
                        text = frag.decode("utf-8", "replace")
                        frag = bytearray()
                        with self.lock:
                            self.events.append(("msg", text))
        except Exception:
            self._mark_closed()

    def _mark_closed(self):
        with self.lock:
            if not self.closed:
                self.closed = True
                self.events.append(("close", ""))
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass

    def _send_frame(self, opcode, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        hdr = bytearray([0x80 | opcode])
        ln = len(data)
        if ln < 126:
            hdr.append(0x80 | ln)
        elif ln < 65536:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack(">H", ln))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack(">Q", ln))
        mask = secrets.token_bytes(4)
        hdr.extend(mask)
        payload = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        with self.send_lock:
            self.sock.sendall(bytes(hdr) + payload)

    def send_text(self, text):
        if self.closed:
            raise OSError("closed")
        self._send_frame(0x1, text)

    def close(self):
        if not self.closed:
            try:
                self._send_frame(0x8, b"")
            except Exception:
                pass
            self._mark_closed()


_WS = {}
_WS_LOCK = threading.Lock()
_WS_NEXT = [1]


def _ws_new(url):
    conn = _WSConn(url)
    conn.connect()
    with _WS_LOCK:
        wid = _WS_NEXT[0]
        _WS_NEXT[0] += 1
        _WS[wid] = conn
    return wid


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _reply(self, text, code=200):
        data = text.encode("utf-8", "replace")
        try:
            _dbg("reply %s code=%d len=%d body=%s" % (
                self.path.split("?", 1)[0], code, len(data),
                data[:60].decode("utf-8", "replace").replace("\n", " ")), verbose=True)
        except Exception:
            pass
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(data)
        except Exception:
            pass

    def _parts(self):
        u = urllib.parse.urlsplit(self.path)
        q = urllib.parse.parse_qs(u.query, keep_blank_values=True)
        return u.path, {k: (v[0] if v else "") for k, v in q.items()}

    def _handle(self, body=b"", is_post=False):
        path, q = self._parts()
        if path == "/ping":
            return self._reply("OK:pong")
        if not TOKEN or q.get("t") != TOKEN:
            return self._reply("ERR:bad token", 403)
        try:
            p = q.get("p", "")
            _dbg("req %s p=%s blen=%d body=%s" % (
                path, p[:50], len(body),
                body[:90].decode("utf-8", "replace").replace("\n", " ")), verbose=True)
            _warm_hub_async()
            if path == "/read":
                return self._reply("OK:" + _read(p))
            if path == "/write":
                return self._reply("OK:" + _write(p, body, False))
            if path == "/append":
                return self._reply("OK:" + _write(p, body, True))
            if path == "/isfile":
                return self._reply("OK:1" if os.path.isfile(_resolve(p)) else "OK:0")
            if path == "/isfolder":
                return self._reply("OK:1" if os.path.isdir(_resolve(p)) else "OK:0")
            if path == "/makefolder":
                os.makedirs(_resolve(p), exist_ok=True)
                return self._reply("OK:")
            if path == "/delfile":
                fp = _resolve(p)
                if os.path.isfile(fp):
                    os.remove(fp)
                return self._reply("OK:")
            if path == "/delfolder":
                fp = _resolve(p)
                if os.path.isdir(fp):
                    shutil.rmtree(fp, ignore_errors=True)
                return self._reply("OK:")
            if path == "/listfiles":
                return self._reply("OK:" + _list(p))
            if path == "/clipboard":
                if is_post:
                    _set_clipboard(body.decode("utf-8", "replace"))
                    return self._reply("OK:")
                return self._reply("OK:" + _get_clipboard())
            if path == "/isactive":
                return self._reply("OK:1" if _is_roblox_active() else "OK:0")
            if path == "/httpget":
                try:
                    req = urllib.request.Request(p, headers={"User-Agent": "Haumea/2.0"})
                    with urllib.request.urlopen(req, timeout=25) as r:
                        data = r.read()
                    return self._reply("OK:" + data.decode("utf-8", "replace"))
                except Exception as ex:
                    return self._reply("ERR:" + str(ex).replace("\n", " "))
            if path == "/wsopen":
                try:
                    wid = _ws_new(p)
                    return self._reply("OK:%d" % wid)
                except Exception as ex:
                    return self._reply("ERR:" + str(ex).replace("\n", " "))
            if path == "/wssend":
                try:
                    wid = int(p)
                except Exception:
                    return self._reply("ERR:bad id")
                conn = _WS.get(wid)
                if not conn:
                    return self._reply("ERR:no such websocket")
                try:
                    conn.send_text(body.decode("utf-8", "replace"))
                    return self._reply("OK:")
                except Exception as ex:
                    return self._reply("ERR:" + str(ex).replace("\n", " "))
            if path == "/wspoll":
                try:
                    wid = int(p)
                except Exception:
                    return self._reply("ERR:bad id")
                conn = _WS.get(wid)
                if not conn:
                    return self._reply("OK:C")
                with conn.lock:
                    ev = conn.events[:]
                    conn.events.clear()
                out = []
                for kind, val in ev:
                    if kind == "msg":
                        out.append("M" + val.encode("utf-8").hex())
                    else:
                        out.append("C")
                return self._reply("OK:" + "\n".join(out))
            if path == "/wsclose":
                try:
                    wid = int(p)
                except Exception:
                    return self._reply("ERR:bad id")
                with _WS_LOCK:
                    conn = _WS.pop(wid, None)
                if conn:
                    conn.close()
                return self._reply("OK:")
            if path == "/queue":
                ph = p.split("|", 1)
                place = ph[0] if ph else ""
                job = ph[1] if len(ph) > 1 else ""
                if is_post:
                    n = _queue_add(place, job, body.decode("utf-8", "replace"))
                    return self._reply("OK:%d" % n)
                return self._reply("OK:" + json.dumps(_queue_take(place, job)))
            if path == "/asset":
                return self._reply("OK:" + _content_url(p))
            if path == "/setting":
                try:
                    sp = os.path.join(DATA_ROOT, "settings.json")
                    cur = {}
                    if os.path.isfile(sp):
                        with open(sp, "r", encoding="utf-8-sig") as fh:
                            cur = json.load(fh) or {}
                    v = cur.get(p or "UnlockFps", False)
                    if isinstance(v, bool):
                        return self._reply("OK:1" if v else "OK:0")
                    return self._reply("OK:" + str(1 if v else 0))
                except Exception:
                    return self._reply("OK:0")
            if path == "/lsc":
                return self._reply("OK:" + _dyn_lsc(body if is_post else p, q.get("pl", "")))
            if path == "/lscrestore":
                return self._reply("OK:" + _dyn_restore())
            if path == "/cg":
                import kuiper as _K
                pid = _hx_active_pid()
                if pid and _K.PID != pid:
                    _K.set_pid(pid)
                dm = _K.get_datamodel()
                cg = None
                for ch in dm.children:
                    if ch.cls == "CoreGui":
                        cg = ch
                        break
                if not cg:
                    return self._reply("ERR:no CoreGui")
                node = cg.find(p) if p else cg
                if not node:
                    return self._reply("OK:NOWS")
                return self._reply("OK:" + ",".join(str(x.name) for x in node.children))
            if path == "/hx":
                return self._reply("OK:" + _hx(body if is_post else p.encode("utf-8", "replace")))
            return self._reply("ERR:unknown op", 404)
        except Exception as ex:
            _dbg("err " + str(ex).replace("\n", " "))
            return self._reply("ERR:" + str(ex).replace("\n", " "))

    def do_GET(self):
        self._handle()

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        data = self.rfile.read(n) if n > 0 else b""
        self._handle(data, True)


def serve():
    global TOKEN
    os.makedirs(WORKSPACE, exist_ok=True)
    TOKEN = ensure_token()
    http.server.ThreadingHTTPServer.allow_reuse_address = True
    srv = http.server.ThreadingHTTPServer((HOST, PORT), _Handler)
    srv.serve_forever()


def ping(timeout=0.4):
    try:
        with urllib.request.urlopen("http://%s:%d/ping" % (HOST, PORT), timeout=timeout) as r:
            return r.read(16).strip() == b"OK:pong"
    except Exception:
        return False


def ensure_running(wait=3.0):
    if ping():
        return True
    os.makedirs(DATA_ROOT, exist_ok=True)
    try:
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
            cwd=DATA_ROOT,
        )
    except Exception:
        return False
    deadline = time.time() + wait
    while time.time() < deadline:
        if ping(0.3):
            return True
        time.sleep(0.1)
    return False


if __name__ == "__main__":
    if "--serve" in sys.argv:
        serve()
    else:
        ok = ensure_running()
        print("bridge", "ok" if ok else "failed", "port", PORT)
