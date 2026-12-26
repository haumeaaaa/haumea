# Luau heap object decoding for Roblox 52ce (Luau 0.650-style layouts).
# Reads live GC objects through Kuiper without executing code inside Roblox.
import ctypes
import ctypes.wintypes as wt
import struct

import kuiper as R

# 52ce TValue/GC tags (observed in production: string=5, table=6, function=7)
TT_NIL = 0
TT_BOOL = 1
TT_LIGHTUSERDATA = 2
TT_NUMBER = 3
TT_VECTOR = 4
TT_STRING = 5
TT_TABLE = 6
TT_FUNCTION = 7
TT_USERDATA = 8
TT_THREAD = 9
TT_BUFFER = 10
TT_PROTO = 14
TT_UPVAL = 15

GC_STRING = 5
GC_TABLE = 6
GC_FUNCTION = 7
GC_USERDATA = 8
GC_PROTO = 14
GC_UPVAL = 15

NODE_SIZE = 32
TVALUE_SIZE = 16
HUB_SIZE = 256

# 52ce GC page layout: global_State +0x1b8 = allgcopages (doubly linked via lua_Page
# prev/next), page header 0x40 bytes, data right after, freegcolink at block+8.
GLOBAL_ALLGCOPAGES_OFFSET = 0x1B8
PAGE_HEADER_SIZE = 0x40
PAGE_GCO_LINK_OFFSET = 8
USERDATA_INSTANCE_TAG = 0x1A
USERDATA_INSTANCE_LEN = 16
INSTANCE_PARENT_OFFSET = 0x60
INSTANCE_CLASS_DESCRIPTOR_OFFSET = 0x18
# global_State GC fields for Roblox version-52ce6b53b208434f (0.751.0.7511605, struct dump):
# +0x00 GCthreshold, +0x08 totalbytes, +0x10 gcdisabled, +0x11 gcstate,
# +0x12 currentwhite (low 2 bits = color, bit 3 = GC phase flag),
# +0x18 gray, +0x20 weak, +0x28 grayagain, +0x1b8 allgcopages, +0x1e8 mainthread.
# CommonHeader order is tt(+0), memcat(+1), marked(+2).
GLOBAL_CURRENTWHITE_OFFSET = 0x12
GLOBAL_GCSTATE_OFFSET = 0x11
GLOBAL_GRAYAGAIN_OFFSET = 0x28
GLOBAL_GRAY_OFFSET = 0x18
GLOBAL_WEAK_OFFSET = 0x20
GLOBAL_GCDISABLED_OFFSET = 0x10
GLOBAL_MAINTHREAD_OFFSET = 0x1E8
TABLE_GCLIST_OFFSET = 24
GC_KEEPINVARIANT_STATES = (1, 2, 3)  # propagate, propagateagain, atomic


def _u32(b, off):
    return struct.unpack_from("<I", b, off)[0]


def _u64(b, off):
    return struct.unpack_from("<Q", b, off)[0]


def _i32(b, off):
    return struct.unpack_from("<i", b, off)[0]


def read(addr, size):
    b = R.rmem(addr, size)
    if b is None or len(b) != size:
        return None
    return b


def write(addr, data):
    data = bytes(data)
    buf = ctypes.create_string_buffer(data, len(data))
    wr = ctypes.c_size_t(0)
    if R.k32.WriteProcessMemory(R.h, ctypes.c_void_p(addr), buf, len(data), ctypes.byref(wr)) and wr.value == len(data):
        return True
    old = wt.DWORD(0)
    if not R.k32.VirtualProtectEx(R.h, ctypes.c_void_p(addr), len(data), 0x04, ctypes.byref(old)):
        return False
    ok = R.k32.WriteProcessMemory(R.h, ctypes.c_void_p(addr), buf, len(data), ctypes.byref(wr)) and wr.value == len(data)
    rest = wt.DWORD(0)
    R.k32.VirtualProtectEx(R.h, ctypes.c_void_p(addr), len(data), old.value if old.value else 0x04, ctypes.byref(rest))
    return bool(ok)


def read_gc_header(ptr):
    h = read(ptr, 8)
    if not h:
        return None
    return {
        "tt": h[0],
        "memcat": h[1],
        "marked": h[2],
        "raw": h,
    }


def read_tstring(ptr):
    """Return decoded text for a TString pointer, or None."""
    if not ptr:
        return None
    h = read(ptr, 0x18)
    if not h or h[0] != GC_STRING:
        return None
    ln = _u32(h, 0x14)
    if ln > 1 << 20:
        return None
    d = read(ptr + 0x18, ln) if ln else b""
    if d is None:
        return None
    return d.decode("utf-8", "replace")


def read_tstring_bytes(ptr):
    if not ptr:
        return None
    h = read(ptr, 0x18)
    if not h or h[0] != GC_STRING:
        return None
    ln = _u32(h, 0x14)
    if ln > 1 << 20:
        return None
    return read(ptr + 0x18, ln) if ln else b""


def decode_tvalue(buf, off=0):
    """Decode one 16-byte TValue. Returns (tt, raw_value_u64, extra_i32, double_or_none)."""
    v = _u64(buf, off)
    extra = _i32(buf, off + 8)
    tt = _u32(buf, off + 12)
    num = None
    if tt == TT_NUMBER:
        num = struct.unpack_from("<d", buf, off)[0]
    return tt, v, extra, num


def read_tvalue(addr):
    b = read(addr, TVALUE_SIZE)
    if not b:
        return None
    tt, v, extra, num = decode_tvalue(b, 0)
    return {"tt": tt, "value": v, "extra": extra, "num": num, "raw": b}


def encode_tvalue(tv):
    if isinstance(tv, (bytes, bytearray)):
        if len(tv) != TVALUE_SIZE:
            raise ValueError("TValue byte length must be 16")
        return bytes(tv)
    tt = tv.get("tt", TT_NIL)
    if tt == TT_NUMBER:
        return struct.pack("<dii", float(tv.get("num", 0.0)), int(tv.get("extra", 0)), tt)
    return struct.pack("<Qii", int(tv.get("value", 0)), int(tv.get("extra", 0)), tt)


def fmt_tvalue(tv):
    if tv is None:
        return "<unread>"
    tt = tv["tt"]
    if tt == TT_NIL:
        return "nil"
    if tt == TT_BOOL:
        return "bool(%s)" % ("true" if tv["value"] else "false")
    if tt == TT_NUMBER:
        return "num(%r)" % (tv["num"],)
    if tt == TT_STRING:
        s = read_tstring(tv["value"])
        return "str(%r)@0x%x" % (s, tv["value"])
    names = {TT_FUNCTION: "fn", TT_TABLE: "tbl", TT_USERDATA: "ud", TT_THREAD: "thr",
             TT_PROTO: "proto", TT_UPVAL: "upval", TT_LIGHTUSERDATA: "lightud"}
    return "%s@0x%x(tt=%d ex=%d)" % (names.get(tt, "tt"), tv["value"], tt, tv["extra"])


# --- Tables (observed 52ce layout) ---

def read_table(ptr):
    """Decode a Table object. Observed 52ce layout: flags at +3..+7, sizearray +8,
    lastfree +12, metatable +16, gclist +24, node +32, array +40."""
    if not ptr:
        return None
    h = read(ptr, 48)
    if not h or h[0] != GC_TABLE:
        return None
    return {
        "addr": ptr,
        "safeenv": h[3],
        "lsizenode": h[4],
        "nodemask8": h[5],
        "readonly": h[6],
        "tmcache": h[7],
        "sizearray": _i32(h, 8),
        "lastfree": _i32(h, 12),
        "metatable": _u64(h, 16),
        "gclist": _u64(h, 24),
        "node": _u64(h, 32),
        "array": _u64(h, 40),
        "raw": h,
    }


def read_node(addr):
    b = read(addr, NODE_SIZE)
    if not b:
        return None
    tt, v, extra, num = decode_tvalue(b, 0)
    kv = _u64(b, 16)
    ke = _i32(b, 24)
    ktword = _u32(b, 28)
    return {
        "addr": addr,
        "val": {"tt": tt, "value": v, "extra": extra, "num": num, "raw": b[:16]},
        "key_tt": ktword & 0xF,
        "key_next": ktword >> 4,
        "key_value": kv,
        "key_extra": ke,
    }


def node_key_matches(node, key_bytes):
    if node is None or node["key_tt"] != TT_STRING:
        return False
    return read_tstring_bytes(node["key_value"]) == key_bytes


def table_find(table_ptr, key_bytes):
    t = read_table(table_ptr)
    if not t:
        return None
    n = 1 << t["lsizenode"]
    if n > 1 << 22 or not t["node"]:
        return None
    buf = read(t["node"], n * NODE_SIZE)
    if not buf:
        return None
    for i in range(n):
        off = i * NODE_SIZE
        ktword = _u32(buf, off + 28)
        if (ktword & 0xF) != TT_STRING:
            continue
        kv = _u64(buf, off + 16)
        if not kv:
            continue
        if read_tstring_bytes(kv) != key_bytes:
            continue
        tt, v, extra, num = decode_tvalue(buf, off)
        return {
            "addr": t["node"] + off,
            "val": {"tt": tt, "value": v, "extra": extra, "num": num, "raw": buf[off:off + 16]},
            "key_tt": ktword & 0xF,
            "key_next": ktword >> 4,
            "key_value": kv,
            "key_extra": _i32(buf, off + 24),
        }
    return None


def table_array_tvalue(table_ptr, index):
    t = read_table(table_ptr)
    if not t or index < 1 or index > t["sizearray"] or not t["array"]:
        return None
    return read_tvalue(t["array"] + (index - 1) * TVALUE_SIZE)


def table_write_array_tvalue(table_ptr, index, tv):
    t = read_table(table_ptr)
    if not t or index < 1 or index > t["sizearray"] or not t["array"]:
        return False
    addr = t["array"] + (index - 1) * TVALUE_SIZE
    return write(addr, encode_tvalue(tv))


# --- Closures (observed 52ce layout) ---
# +0 tt(7), +1 memcat, +2 marked, +3 stacksize, +4 preload, +5 isC, +6 nupvalues, +7 flags
# +8 gclist, +16 env
# Lua closure: +24 Proto* p, +32 TValue uprefs[nupvalues]
# C closure:   +24 TString* debugname, +32 self+0x20, +40 lua_CFunction f, +48 TValue upvals[nupvalues]

def read_closure(ptr, size=0x30):
    if not ptr:
        return None
    h = read(ptr, size)
    if not h or h[0] != GC_FUNCTION:
        return None
    is_c = h[5]
    nup = h[6]
    out = {
        "addr": ptr,
        "memcat": h[1],
        "marked": h[2],
        "stacksize": h[3],
        "preload": h[4],
        "isC": is_c,
        "nupvalues": nup,
        "flags": h[7],
        "gclist": _u64(h, 8),
        "env": _u64(h, 16),
        "raw": h,
    }
    if is_c:
        out["debugname"] = _u64(h, 24)
        if len(h) >= 0x30:
            out["cont_self"] = _u64(h, 32)
            out["f"] = _u64(h, 40)
        out["upvals_offset"] = 48
    else:
        out["proto"] = _u64(h, 24)
        out["upvals_offset"] = 32
    out["size"] = out["upvals_offset"] + TVALUE_SIZE * nup
    return out


def closure_bytes(ptr, info=None):
    info = info or read_closure(ptr)
    if not info:
        return None
    return read(ptr, info["size"])


def read_upval(ptr):
    """Decode an UpVal object (+8 v TValue*, union at +16: closed TValue or 3 open pointers)."""
    if not ptr:
        return None
    h = read(ptr, 0x28)
    if not h or h[0] != GC_UPVAL:
        return None
    v = _u64(h, 8)
    tt, val, extra, num = decode_tvalue(h, 16)
    return {
        "addr": ptr,
        "memcat": h[1],
        "marked": h[2],
        "markedopen": h[3],
        "v": v,
        "own_value": {"tt": tt, "value": val, "extra": extra, "num": num, "raw": h[16:32]},
        "prev": _u64(h, 16),
        "next": _u64(h, 24),
        "threadnext": _u64(h, 32),
        "raw": h,
    }


def closure_upvalues(ptr):
    """Return resolved upvalue records for a closure (1-based index in each dict)."""
    info = read_closure(ptr)
    if not info:
        return None
    nup = info["nupvalues"]
    if nup > 200:
        return None
    out = []
    base = ptr + info["upvals_offset"]
    for i in range(nup):
        slot = base + i * TVALUE_SIZE
        tv = read_tvalue(slot)
        if tv is None:
            return None
        rec = {
            "index": i + 1,
            "closure": ptr,
            "is_c": bool(info["isC"]),
            "upref_addr": slot,
            "raw_tt": tv["tt"],
            "raw_value": tv["value"],
            "raw": tv["raw"],
            "upval": 0,
            "value_addr": slot,
            "open": False,
            "value": tv,
        }
        if tv["tt"] == TT_UPVAL:
            u = read_upval(tv["value"])
            if u is None:
                return None
            rec["upval"] = tv["value"]
            rec["open"] = u["v"] != u["addr"] + 16
            rec["value_addr"] = u["v"]
            real = read_tvalue(u["v"])
            if real is None:
                return None
            rec["value"] = real
        out.append(rec)
    return out


def resolve_upvalue(ptr, index):
    """Resolve one 1-based upvalue of a closure. Returns dict or None."""
    info = read_closure(ptr)
    if not info or index < 1 or index > info["nupvalues"]:
        return None
    slot = ptr + info["upvals_offset"] + (index - 1) * TVALUE_SIZE
    tv = read_tvalue(slot)
    if tv is None:
        return None
    rec = {
        "index": index,
        "closure": ptr,
        "is_c": bool(info["isC"]),
        "upref_addr": slot,
        "raw_tt": tv["tt"],
        "raw_value": tv["value"],
        "raw": tv["raw"],
        "upval": 0,
        "value_addr": slot,
        "open": False,
        "value": tv,
    }
    if tv["tt"] == TT_UPVAL:
        u = read_upval(tv["value"])
        if u is None:
            return None
        rec["upval"] = tv["value"]
        rec["open"] = u["v"] != u["addr"] + 16
        rec["value_addr"] = u["v"]
        real = read_tvalue(u["v"])
        if real is None:
            return None
        rec["value"] = real
    return rec


def write_upvalue(ptr, index, raw16):
    """Overwrite the storage behind upvalue `index` (1-based) with a 16-byte TValue."""
    rec = resolve_upvalue(ptr, index)
    if rec is None:
        return None
    if not write(rec["value_addr"], bytes(raw16)):
        return None
    return rec


# --- Signals / connections (observed 52ce layout) ---
# Userdata header: +0 tt(8), +1 memcat, +2 marked, +3 tag, +4 i32 len, data at +0x10.
# Signal userdata (len 40) data = { Binding* Event, std::string* Name, std::string* Class,
#   bool Scriptable, padding, uintptr_t Capabilities }.
# Connection userdata (len 24) data = { Node* Value, weak_ptr Slot }.
# Node (48 bytes): Strong, Weak, Invoke, Next, Previous|flags, Graph, Destroy;
#   Lua connection nodes carry shared_ptr<Slot> at +0x30 (when Destroy == DestroyLua).
# Slot: +0 LuaSlotFn, +8 Node*, +0x20 Cancelled, +0x50 CallbackKind,
#   +0x68 weak_ptr<LiveReference> Callback.
# LiveReference: +0x28 lua_State* Thread, +0x30 ThreadReference, +0x34 ValueReference.
# lua_State* +0x20 = global_State*; global_State +0x620 = registry TValue.

UDATA_DATA_OFFSET = 0x10
SIGNAL_UD_SIZE = 40
CONNECTION_UD_SIZE = 24
SIGNAL_NODE_READ_SIZE = 0x40
SIGNAL_SLOT_READ_SIZE = 0xc0
LIVE_REF_READ_SIZE = 0x38
GLOBAL_REGISTRY_OFFSET = 0x620
THREAD_GLOBAL_OFFSET = 0x20


def read_u32(addr):
    b = read(addr, 4)
    return _u32(b, 0) if b else None


def read_u64(addr):
    b = read(addr, 8)
    return _u64(b, 0) if b else None


def read_i32(addr):
    b = read(addr, 4)
    return _i32(b, 0) if b else None


def read_userdata(ptr):
    """Decode a Luau userdata header (tag + payload length)."""
    if not ptr:
        return None
    h = read(ptr, 0x10)
    if not h or h[0] != GC_USERDATA:
        return None
    return {
        "addr": ptr,
        "memcat": h[1],
        "marked": h[2],
        "tag": h[3],
        "len": _u32(h, 4),
        "raw": h,
    }


def read_userdata_payload(ptr, expect_len=None):
    u = read_userdata(ptr)
    if not u:
        return None
    if expect_len is not None and u["len"] != expect_len:
        return None
    data = read(ptr + UDATA_DATA_OFFSET, u["len"]) if u["len"] else b""
    if data is None:
        return None
    u["data"] = data
    return u


def read_signal_ud(ptr):
    u = read_userdata_payload(ptr, SIGNAL_UD_SIZE)
    if not u:
        return None
    d = u["data"]
    return {
        "addr": ptr,
        "tag": u["tag"],
        "event": _u64(d, 0),
        "name": _u64(d, 8),
        "class": _u64(d, 16),
        "scriptable": d[24],
        "capabilities": _u64(d, 32),
        "raw": d,
    }


def read_signal_binding(ptr):
    if not ptr:
        return None
    b = read(ptr, 0x28)
    if not b:
        return None
    return {
        "addr": ptr,
        "descriptor": _u64(b, 0),
        "custom_ptr": _u64(b, 8),
        "custom_ctrl": _u64(b, 16),
        "source_ptr": _u64(b, 24),
        "source_ctrl": _u64(b, 32),
        "raw": b,
    }


def read_connection_ud(ptr):
    u = read_userdata_payload(ptr, CONNECTION_UD_SIZE)
    if not u:
        return None
    d = u["data"]
    return {
        "addr": ptr,
        "tag": u["tag"],
        "node": _u64(d, 0),
        "slot_ptr": _u64(d, 8),
        "slot_ctrl": _u64(d, 16),
        "raw": d,
    }


def read_signal_node(addr):
    if not addr:
        return None
    b = read(addr, SIGNAL_NODE_READ_SIZE)
    if not b:
        return None
    prev_raw = _u64(b, 24)
    return {
        "addr": addr,
        "strong": _i32(b, 0),
        "weak": _i32(b, 4),
        "invoke": _u64(b, 8),
        "next": _u64(b, 16),
        "prev_raw": prev_raw,
        "prev": prev_raw & ~7,
        "lua_flag": bool(prev_raw & 4),
        "graph": _u64(b, 32),
        "destroy": _u64(b, 40),
        "slot": _u64(b, 48),
        "slot_ctrl": _u64(b, 56),
        "raw": b,
    }


def read_signal_slot(addr):
    if not addr:
        return None
    b = read(addr, SIGNAL_SLOT_READ_SIZE)
    if not b:
        return None
    return {
        "addr": addr,
        "slot_fn": _u64(b, 0),
        "node": _u64(b, 8),
        "cancelled": b[0x20],
        "kind": _u32(b, 0x50),
        "callback_ptr": _u64(b, 0x68),
        "callback_ctrl": _u64(b, 0x70),
        "cached_ptr": _u64(b, 0x90),
        "cached_ctrl": _u64(b, 0x98),
        "once": b[0xb5],
        "consumed": b[0xb6],
        "raw": b,
    }


def read_live_reference(addr):
    if not addr:
        return None
    b = read(addr, LIVE_REF_READ_SIZE)
    if not b:
        return None
    return {
        "addr": addr,
        "thread": _u64(b, 0x28),
        "thread_ref": _i32(b, 0x30),
        "value_ref": _i32(b, 0x34),
        "raw": b,
    }


def read_thread_global(thread):
    if not thread:
        return 0
    return read_u64(thread + THREAD_GLOBAL_OFFSET) or 0


def read_registry_tvalue(globalp, ref):
    """Resolve a Lua registry reference (1-based) to its TValue."""
    if not globalp or ref <= 0:
        return None
    rt = read_tvalue(globalp + GLOBAL_REGISTRY_OFFSET)
    if not rt or rt["tt"] != TT_TABLE:
        return None
    t = read_table(rt["value"])
    if not t:
        return None
    if t["array"] and ref <= t["sizearray"]:
        tv = read_tvalue(t["array"] + (ref - 1) * TVALUE_SIZE)
        if tv is not None:
            return tv
    ls = t["lsizenode"]
    if ls > 12 or not t["node"]:
        return None
    n = 1 << ls
    buf = read(t["node"], n * NODE_SIZE)
    if not buf:
        return None
    want = float(ref)
    for i in range(n):
        off = i * NODE_SIZE
        if (_u32(buf, off + 28) & 0xF) != TT_NUMBER:
            continue
        if struct.unpack_from("<d", buf, off + 16)[0] != want:
            continue
        tt, v, extra, num = decode_tvalue(buf, off)
        return {"tt": tt, "value": v, "extra": extra, "num": num, "raw": buf[off:off + 16]}
    return None


# --- Private-memory scanning + hub discovery ---

class _MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wt.DWORD), ("RegionSize", ctypes.c_size_t),
                ("State", wt.DWORD), ("Protect", wt.DWORD), ("Type", wt.DWORD)]


def _k32():
    k = R.k32
    k.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(_MBI), ctypes.c_size_t]
    k.VirtualQueryEx.restype = ctypes.c_size_t
    return k


def private_regions(min_size=0x10000):
    """Readable committed MEM_PRIVATE regions at least `min_size` bytes long."""
    k32 = _k32()
    out = []
    addr = 0
    while True:
        mbi = _MBI()
        if not k32.VirtualQueryEx(R.h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            break
        base = mbi.BaseAddress or 0
        rs = mbi.RegionSize
        if not rs:
            break
        if mbi.State == R.MEM_COMMIT and mbi.Type == 0x20000:
            prot = mbi.Protect & 0xFF
            if prot in R.READABLE_PROTECT and not (mbi.Protect & R.PAGE_GUARD) and rs >= min_size:
                out.append((base, rs))
        addr = base + rs
        if not addr:
            break
    return out


def scan_patterns(patterns, chunk_size=4 * 1024 * 1024, min_region=0x10000):
    """Scan private readable memory for raw byte patterns.
    Returns list of (address, pattern_index) for every occurrence."""
    k32 = _k32()
    pats = [bytes(p) for p in patterns]
    if not pats:
        return []
    hits = []
    buf = ctypes.create_string_buffer(chunk_size)
    rd = ctypes.c_size_t(0)
    for base, rs in private_regions(min_region):
        off = 0
        while off < rs:
            n = min(chunk_size, rs - off)
            ok = k32.ReadProcessMemory(R.h, ctypes.c_void_p(base + off), buf, n, ctypes.byref(rd))
            if ok and rd.value:
                data = buf.raw[:rd.value]
                for pi, pat in enumerate(pats):
                    pos = 0
                    while True:
                        i = data.find(pat, pos)
                        if i < 0:
                            break
                        hits.append((base + off + i, pi))
                        pos = i + 1
                off += rd.value
            else:
                off += 0x10000
    return hits


def find_tstring_addrs(needles):
    """Find verified TString objects whose content equals one of `needles` (bytes)."""
    needles = [bytes(n) for n in needles]
    found = {}
    for addr, idx in scan_patterns(needles):
        needle = needles[idx]
        ptr = addr - 0x18
        h = read(ptr, 0x18)
        if not h or h[0] != GC_STRING:
            continue
        if _u32(h, 0x14) != len(needle):
            continue
        if read(ptr + 0x18, len(needle)) != needle:
            continue
        found.setdefault(idx, []).append(ptr)
    return [sorted(set(found.get(i, []))) for i in range(len(needles))]


def discover_hub(first, last, hub_size=HUB_SIZE, gen=None, gen_index=2):
    """Locate the __haumea_hub array through its two marker strings.

    first = hub[1] marker string, last = hub[hub_size] marker string.
    gen, when given, must match the string at hub[gen_index].
    Returns {"array", "first_ts", "last_ts", "gen_ts"} or None.
    """
    first = first.encode("utf-8") if isinstance(first, str) else bytes(first)
    last = last.encode("utf-8") if isinstance(last, str) else bytes(last)
    gen_b = None
    if gen is not None:
        gen_b = gen.encode("utf-8") if isinstance(gen, str) else bytes(gen)
    needles = [first, last] + ([gen_b] if gen_b is not None else [])
    found = find_tstring_addrs(needles)
    t1s, t2s = found[0], found[1]
    t3s = found[2] if gen_b is not None else []
    if not t1s or not t2s or (gen_b is not None and not t3s):
        return None
    ptr_pats = [struct.pack("<Q", p) for p in t1s]
    candidates = []
    for addr, idx in scan_patterns(ptr_pats):
        tv = read(addr, 16)
        if not tv:
            continue
        if _u64(tv, 0) == t1s[idx] and _u32(tv, 12) == TT_STRING:
            candidates.append(addr)
    last_off = (hub_size - 1) * TVALUE_SIZE
    gen_off = (gen_index - 1) * TVALUE_SIZE
    t2set = set(t2s)
    t3set = set(t3s)
    valid = []
    for arr in sorted(set(candidates)):
        end = read(arr + last_off, 16)
        if not end:
            continue
        if _u32(end, 12) != TT_STRING or _u64(end, 0) not in t2set:
            continue
        ts1 = _u64(read(arr, 16), 0)
        gen_ts = 0
        if gen_b is not None:
            gv = read(arr + gen_off, 16)
            if not gv or _u32(gv, 12) != TT_STRING or _u64(gv, 0) not in t3set:
                continue
            gen_ts = _u64(gv, 0)
        valid.append((arr, ts1, _u64(end, 0), gen_ts))
    if not valid:
        return None
    arr, ts1, ts2, gen_ts = valid[0]
    return {"array": arr, "first_ts": ts1, "last_ts": ts2, "gen_ts": gen_ts,
            "candidates": valid}


def find_hub_in_gc(globalp, first, last, gen=None, hub_size=HUB_SIZE, gen_index=2, self_index=7):
    """Locate the __haumea_hub through its Table object in the game VM GC heap.

    The prelude creates the hub with table.create(hub_size) in the game VM, so
    walking that VM's GC pages and checking the slot contents of tables with a
    large enough array (~0.3s on a live process) beats scanning every private
    region for the marker strings (~5s). Returns {"array", "table", "first_ts",
    "last_ts", "gen_ts", "gen", "candidates"} or None; callers still validate
    the candidate with their own marker checks.
    """
    first_b = first.encode("utf-8") if isinstance(first, str) else bytes(first)
    last_b = last.encode("utf-8") if isinstance(last, str) else bytes(last)
    gen_b = None
    if gen is not None:
        gen_b = gen.encode("utf-8") if isinstance(gen, str) else bytes(gen)
    if not globalp:
        return None
    last_off = (hub_size - 1) * TVALUE_SIZE
    gen_off = (gen_index - 1) * TVALUE_SIZE
    self_off = (self_index - 1) * TVALUE_SIZE
    valid = []
    for page in iter_gco_pages(globalp):
        ps, bs, busy = page["pageSize"], page["blockSize"], page["busy"]
        if busy <= 0 or bs < 48 or bs > 0x10000 or ps > 0x200000:
            continue
        nblocks = (ps - PAGE_HEADER_SIZE) // bs
        if nblocks <= 0 or nblocks > 20000:
            continue
        data = read(page["addr"] + PAGE_HEADER_SIZE, nblocks * bs)
        if data is None or len(data) != nblocks * bs:
            continue
        full = busy >= nblocks and not page["freeList"] and page["freeNext"] < 0
        mask = None if full else _page_free_mask(page, data, nblocks)
        page_base = page["addr"] + PAGE_HEADER_SIZE
        for idx, tt in enumerate(data[0::bs]):
            if tt != GC_TABLE or (mask is not None and mask[idx]):
                continue
            o = idx * bs
            if _i32(data, o + 8) < hub_size:
                continue
            arr = _u64(data, o + 40)
            if arr < 0x10000 or (arr & 7):
                continue
            tv1 = read(arr, TVALUE_SIZE)
            if not tv1 or _u32(tv1, 12) != TT_STRING:
                continue
            ts1 = _u64(tv1, 0)
            if read_tstring_bytes(ts1) != first_b:
                continue
            tv2 = read(arr + last_off, TVALUE_SIZE)
            if not tv2 or _u32(tv2, 12) != TT_STRING:
                continue
            ts2 = _u64(tv2, 0)
            if read_tstring_bytes(ts2) != last_b:
                continue
            tvg = read(arr + gen_off, TVALUE_SIZE)
            if not tvg or _u32(tvg, 12) != TT_STRING:
                continue
            gen_ts = _u64(tvg, 0)
            if gen_b is not None and read_tstring_bytes(gen_ts) != gen_b:
                continue
            tvs = read(arr + self_off, TVALUE_SIZE)
            if not tvs or _u32(tvs, 12) != TT_TABLE:
                continue
            table_ptr = page_base + o
            if _u64(tvs, 0) != table_ptr:
                continue
            gen_txt = read_tstring(gen_ts) or ""
            valid.append((arr, table_ptr, ts1, ts2, gen_ts, gen_txt))
    if not valid:
        return None
    arr, table_ptr, ts1, ts2, gen_ts, gen_txt = valid[0]
    return {"array": arr, "table": table_ptr, "first_ts": ts1, "last_ts": ts2,
            "gen_ts": gen_ts, "gen": gen_txt, "candidates": valid}


# --- GC heap enumeration (getgc / getnilinstances) ---

_GC_TYPES_DEFAULT = frozenset((GC_FUNCTION, GC_USERDATA, TT_THREAD))
_GC_TYPES_WITH_TABLES = frozenset((GC_TABLE, GC_FUNCTION, GC_USERDATA, TT_THREAD))
_GC_MAX_PAGES = 1000000
_BYTE = {tt: bytes((tt,)) for tt in (GC_TABLE, GC_FUNCTION, GC_USERDATA, GC_PROTO, TT_THREAD)}
_UD_INSTANCE_TAG_BYTE = bytes((USERDATA_INSTANCE_TAG,))
_SIG_FIELDS = ("pageSize", "blockSize", "freeList", "freeNext", "busy")


def _page_sig(page):
    return (page["pageSize"], page["blockSize"], page["freeList"], page["freeNext"], page["busy"])


def parse_page_header(addr, h):
    """Decode a lua_Page header from raw bytes (0x40 bytes in 52ce)."""
    if not h or len(h) < PAGE_HEADER_SIZE:
        return None
    ps = _i32(h, 0x20)
    bs = _i32(h, 0x24)
    busy = _i32(h, 0x34)
    if not (0x100 <= ps <= 0x400000 and 0x10 <= bs <= ps):
        return None
    if busy < 0 or busy > ps // bs + 1:
        return None
    return {
        "addr": addr,
        "prev": _u64(h, 0),
        "next": _u64(h, 8),
        "lprev": _u64(h, 0x10),
        "lnext": _u64(h, 0x18),
        "pageSize": ps,
        "blockSize": bs,
        "freeList": _u64(h, 0x28),
        "freeNext": _i32(h, 0x30),
        "busy": busy,
    }


def read_page_header(addr):
    """Decode one lua_Page header (0x40 bytes in 52ce)."""
    if not addr:
        return None
    return parse_page_header(addr, read(addr, PAGE_HEADER_SIZE))


def iter_gco_pages(globalp, max_pages=_GC_MAX_PAGES):
    """Yield lua_Page dicts from global_State->allgcopages."""
    if not globalp:
        return
    cur = read_u64(globalp + GLOBAL_ALLGCOPAGES_OFFSET)
    seen = set()
    count = 0
    while cur and cur not in seen and count < max_pages:
        seen.add(cur)
        page = read_page_header(cur)
        if not page:
            break
        count += 1
        yield page
        cur = page["next"]


def _page_free_mask(page, data, nblocks):
    """Mark free block indices: untouched range [0..freeNext] plus the freeList chain."""
    bs = page["blockSize"]
    mask = bytearray(nblocks)
    fn = page["freeNext"]
    if fn >= 0:
        last = fn // bs
        if last >= nblocks:
            last = nblocks - 1
        for i in range(last + 1):
            mask[i] = 1
    base = page["addr"] + PAGE_HEADER_SIZE
    fl = page["freeList"]
    guard = 0
    while fl and guard <= nblocks + 4:
        guard += 1
        rel = fl - base
        if rel < 0 or rel % bs:
            break
        idx = rel // bs
        if idx >= nblocks or mask[idx]:
            break
        mask[idx] = 1
        fl = _u64(data, idx * bs + PAGE_GCO_LINK_OFFSET)
    return mask


def _gc_wanted(mode):
    if mode == 1:
        return _GC_TYPES_WITH_TABLES
    if mode == 2:
        return frozenset((GC_USERDATA,))
    if mode == 4:
        return frozenset((GC_PROTO,))
    return _GC_TYPES_DEFAULT


def _instance_candidate_ok(ptr):
    if not ptr:
        return False
    parent = read_u64(ptr + INSTANCE_PARENT_OFFSET)
    if parent is None or parent != 0:
        return False
    cd = read_u64(ptr + INSTANCE_CLASS_DESCRIPTOR_OFFSET)
    return bool(cd)


def gc_scan_candidates(globalp, mode=0, max_pages=_GC_MAX_PAGES, max_block_size=0x10000,
                       max_page_size=0x200000):
    """Walk all GCO pages (live process, no freeze) and collect candidate blocks.

    Returns a list of page groups: {"addr", "ps", "bs", "nblocks", "items": [(idx, tt)]}.
    No TValues are materialized here, so concurrent GC churn is harmless; the
    candidates are re-validated under a thread freeze by gc_build_blob().
    """
    wanted = _gc_wanted(mode)
    groups = []
    total = 0
    for page in iter_gco_pages(globalp, max_pages=max_pages):
        addr = page["addr"]
        ps, bs, busy = page["pageSize"], page["blockSize"], page["busy"]
        if busy <= 0 or ps > max_page_size or bs > max_block_size:
            continue
        nblocks = (ps - PAGE_HEADER_SIZE) // bs
        if nblocks <= 0 or nblocks > 20000:
            continue
        if mode == 2 and bs < 0x20:
            continue
        data = read(addr + PAGE_HEADER_SIZE, nblocks * bs)
        if data is None or len(data) != nblocks * bs:
            continue
        p2 = parse_page_header(addr, read(addr, PAGE_HEADER_SIZE))
        if not p2 or _page_sig(p2) != _page_sig(page):
            continue
        # A page with every block busy and no free chain has no free slots at
        # all, so the free mask is unnecessary (this is the common case and
        # dominates the scan time on large heaps).
        full = busy >= nblocks and not page["freeList"] and page["freeNext"] < 0
        mask = None if full else _page_free_mask(page, data, nblocks)
        tts = data[0::bs]
        items = []
        if mode == 2:
            for idx, tt in enumerate(tts):
                if tt != GC_USERDATA or (mask is not None and mask[idx]):
                    continue
                off = idx * bs
                if data[off + 3] != USERDATA_INSTANCE_TAG:
                    continue
                if _u32(data, off + 4) != USERDATA_INSTANCE_LEN:
                    continue
                if not _instance_candidate_ok(_u64(data, off + 0x10)):
                    continue
                items.append((idx, tt))
        else:
            for idx, tt in enumerate(tts):
                if (mask is not None and mask[idx]) or tt not in wanted:
                    continue
                items.append((idx, tt))
        if items:
            groups.append({"addr": addr, "ps": ps, "bs": bs, "nblocks": nblocks, "items": items})
            total += len(items)
    return groups, total


def gc_build_blob(groups, mode, currentwhite=None, pin=False):
    """Re-validate candidate blocks while the target process is frozen and pack TValues.

    Filters blocks whose tt changed (freed/reused) and blocks that are dead in
    the current GC cycle. 52ce layout: marked byte at header +2, currentwhite
    at global_State+0x12 (low 2 bits are the color). isdead() matches Luau:
    (marked & (WHITEBITS|FIXEDBIT)) == (otherwhite & WHITEBITS).

    pin=True sets FIXEDBIT on every packed object (for objects handed to the
    hub whose collector does not know them). Free blocks are re-derived from
    the frozen page header/free chain (their stale tt byte survives in freed
    blocks, and a GC cycle flip can make them look alive by color). Pinning
    writes only the one marked byte per object; the page is never rewritten.
    Returns (blob, count, pinned).
    """
    out = bytearray()
    count = 0
    pinned = 0
    pack = struct.Struct("<Qii").pack
    dead_color = None
    if currentwhite is not None:
        dead_color = (currentwhite ^ 0x03) & 0x03
    for grp in groups:
        addr, ps, bs, nblocks = grp["addr"], grp["ps"], grp["bs"], grp["nblocks"]
        hd = read(addr, PAGE_HEADER_SIZE)
        p = parse_page_header(addr, hd)
        if not p or p["pageSize"] != ps or p["blockSize"] != bs or p["busy"] <= 0:
            continue
        data = read(addr + PAGE_HEADER_SIZE, nblocks * bs)
        if data is None or len(data) != nblocks * bs:
            continue
        full = p["busy"] >= nblocks and not p["freeList"] and p["freeNext"] < 0
        mask = None if full else _page_free_mask(p, data, nblocks)
        base = addr + PAGE_HEADER_SIZE
        pins = []
        for idx, tt in grp["items"]:
            if mask is not None and mask[idx]:
                continue
            off = idx * bs
            if data[off] != tt:
                continue
            if dead_color is not None and (data[off + 2] & 0x0B) == dead_color:
                continue
            if mode == 2:
                if tt != GC_USERDATA:
                    continue
                if data[off + 3] != USERDATA_INSTANCE_TAG:
                    continue
                if _u32(data, off + 4) != USERDATA_INSTANCE_LEN:
                    continue
                if not _instance_candidate_ok(_u64(data, off + 0x10)):
                    continue
            if pin and not (data[off + 2] & FIXEDBIT):
                pins.append((base + off + 2, bytes((data[off + 2] | FIXEDBIT,))))
            out += pack(base + off, 0, tt)
            count += 1
        for paddr, pbyte in pins:
            if write(paddr, pbyte):
                pinned += 1
    return bytes(out), count, pinned


FIXEDBIT = 0x08


def gc_pin_objects(blob):
    """Set FIXEDBIT on every object in a TValue blob.

    The blob is written into a HUB table that holds raw pointers to GAME VM
    objects. The game collector does not know about that table, so without
    FIXEDBIT any object that turns garbage after the scan is swept and the hub
    TValue becomes a dangling pointer. isdead() masks the colour with 0x0B, so
    a set FIXEDBIT keeps the object alive for the rest of the session.
    Must be called while the target process is frozen.
    """
    pinned = 0
    n = len(blob)
    for off in range(0, n, 16):
        addr = _u64(blob, off)
        if not addr:
            continue
        cur = read(addr + 2, 1)
        if cur is None or (cur[0] & FIXEDBIT):
            continue
        if write(addr + 2, bytes((cur[0] | FIXEDBIT,))):
            pinned += 1
    return pinned


def gc_shade_table(globalp, table_ptr):
    """Re-shade a black table and push it onto grayagain (barrierback semantics).

    Called while the target process is frozen, after raw TValues were written
    into the table array. Returns True if the table was shaded.
    """
    if not globalp or not table_ptr:
        return False
    hdr = read(table_ptr, 8)
    if not hdr or hdr[0] != GC_TABLE:
        return False
    marked = hdr[2]
    if not (marked & 0x04):
        return False  # white/gray tables are already traversed in the current/next cycle
    old_head = read(globalp + GLOBAL_GRAYAGAIN_OFFSET, 8)
    if old_head is None:
        return False
    new_marked = bytes([marked & ~0x04])
    ok = True
    ok = write(table_ptr + 2, new_marked) and ok
    ok = write(table_ptr + TABLE_GCLIST_OFFSET, old_head) and ok
    ok = write(globalp + GLOBAL_GRAYAGAIN_OFFSET, struct.pack("<Q", table_ptr)) and ok
    if not ok:
        # best-effort rollback of the color byte
        write(table_ptr + 2, bytes([marked]))
        return False
    return True
