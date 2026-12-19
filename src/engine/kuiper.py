# Kuiper - c1f9 process memory reader used by Haumea's Namaka injector.
import ctypes, ctypes.wintypes as wt, struct

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.ReadProcessMemory.restype = wt.BOOL
k32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.WriteProcessMemory.restype = wt.BOOL
k32.VirtualProtectEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, ctypes.POINTER(wt.DWORD)]
k32.VirtualProtectEx.restype = wt.BOOL
k32.CloseHandle.argtypes = [wt.HANDLE]
k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.Module32First.argtypes = [wt.HANDLE, ctypes.c_void_p]
k32.Module32Next.argtypes = [wt.HANDLE, ctypes.c_void_p]

# c1f9 build offsets (Roblox 0.751.0.7511602, version-c1f9d027352b4852)
FAKE_DATAMODEL_PTR = 0x940D350
REAL_DATAMODEL_OFF = 0x1F8
OFF_SELF = 0x08
OFF_CLASS_DESCRIPTOR = 0x18
OFF_PARENT = 0x60
OFF_NAME = 0x68
OFF_CHILDREN = 0x70
OFF_EMBEDDED = 0x120
OFF_MODULE_STATE = 0x130
OFF_CLASS_NAME = 8
# EnableLoadModule FFlag entry in .data (c1f9): { u8 flag; 7 pad; const char* name; size_t len }
LOADMODULE_FLAG_RVA = 0x86BF358
LOADMODULE_NAME = b"EnableLoadModule"

PID = 0
h = None


def set_pid(pid):
    global PID, h
    if h:
        k32.CloseHandle(h)
    PID = pid
    h = k32.OpenProcess(0x001F0FFF, False, pid)
    return h


def process_alive():
    if not h:
        return False
    return bool(get_base())


def rmem(addr, size):
    buf = (ctypes.c_ubyte * size)()
    rd = ctypes.c_size_t(0)
    ok = k32.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(rd))
    if not ok:
        return None
    return bytes(buf[:rd.value])


def rq(addr):
    b = rmem(addr, 8)
    return struct.unpack("<Q", b)[0] if b and len(b) == 8 else None


def rstr_obj(addr):
    if not addr:
        return None
    b = rmem(addr, 0x20)
    if not b:
        return None
    ln = struct.unpack("<Q", b[0x10:0x18])[0]
    if 0 < ln < 16:
        s = b[:ln].decode("latin1", "replace")
    elif 16 <= ln < 300:
        p = struct.unpack("<Q", b[:8])[0]
        raw = rmem(p, ln)
        if not raw:
            return None
        s = raw.decode("latin1", "replace")
    else:
        return None
    if all(31 <= ord(c) < 127 for c in s):
        return s
    return None


def get_base():
    TH32CS_SNAPMODULE = 0x8

    class MODULEENTRY32(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("th32ModuleID", wt.DWORD), ("th32ProcessID", wt.DWORD),
                    ("GlblcntUsage", wt.DWORD), ("ProccntUsage", wt.DWORD), ("modBaseAddr", ctypes.c_void_p),
                    ("modBaseSize", wt.DWORD), ("hModule", wt.HMODULE), ("szModule", ctypes.c_char * 256),
                    ("szExePath", ctypes.c_char * 260)]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, PID)
    if not snap or snap == (1 << 64) - 1:
        return None
    me = MODULEENTRY32()
    me.dwSize = ctypes.sizeof(MODULEENTRY32)
    base = None
    if k32.Module32First(snap, ctypes.byref(me)):
        while True:
            if me.szModule.lower() == b"robloxplayerbeta.exe":
                base = me.modBaseAddr
                break
            if not k32.Module32Next(snap, ctypes.byref(me)):
                break
    k32.CloseHandle(snap)
    return base


class Inst:
    def __init__(self, addr):
        self.addr = addr

    @property
    def name(self):
        return rstr_obj(rq(self.addr + OFF_NAME))

    @property
    def cls(self):
        d = rq(self.addr + OFF_CLASS_DESCRIPTOR)
        if not d:
            return None
        return rstr_obj(rq(d + OFF_CLASS_NAME))

    @property
    def parent(self):
        p = rq(self.addr + OFF_PARENT)
        return Inst(p) if p else None

    @property
    def children(self):
        c = rq(self.addr + OFF_CHILDREN)
        if not c:
            return []
        b = rq(c)
        e = rq(c + 8)
        if not b or not e or e <= b or (e - b) > 0x40000:
            return []
        out = []
        for a in range(b, e, 16):
            p = rq(a)
            if p:
                out.append(Inst(p))
        return out

    def find(self, name=None, cls=None):
        for ch in self.children:
            if name is not None and ch.name != name:
                continue
            if cls is not None and ch.cls != cls:
                continue
            return ch
        return None

    def __repr__(self):
        return f"<{self.cls} '{self.name}' @0x{self.addr:X}>"


def get_datamodel():
    base = get_base()
    if not base:
        raise RuntimeError("RobloxPlayerBeta.exe module not found")
    fake = rq(base + FAKE_DATAMODEL_PTR)
    if not fake:
        raise RuntimeError("no fake datamodel")
    real = rq(fake + REAL_DATAMODEL_OFF)
    if not real:
        raise RuntimeError("no real datamodel")
    dm = Inst(real)
    if dm.cls != "DataModel":
        raise RuntimeError("real datamodel class is %r" % (dm.cls,))
    return dm


def walk_all(root, max_depth=40, limit=20000):
    seen = set()
    stack = [(root, 0, "")]
    out = []
    while stack and len(out) < limit:
        node, depth, path = stack.pop()
        if node.addr in seen or depth > max_depth:
            continue
        seen.add(node.addr)
        out.append((node, depth, path))
        try:
            kids = node.children
        except Exception:
            kids = []
        for ch in reversed(kids):
            if ch.addr not in seen:
                nm = ch.name or "?"
                stack.append((ch, depth + 1, path + "/" + nm))
    return out


# --- EnableLoadModule flag (unlocks debug.loadmodule for require bypass) ---

MEM_COMMIT = 0x1000
PAGE_GUARD = 0x100
PAGE_READWRITE = 0x04
PAGE_READONLY = 0x02
READABLE_PROTECT = (0x02, 0x04, 0x08, 0x20, 0x40, 0x80)


class _MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wt.DWORD), ("RegionSize", ctypes.c_size_t),
                ("State", wt.DWORD), ("Protect", wt.DWORD), ("Type", wt.DWORD)]


k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(_MBI), ctypes.c_size_t]
k32.VirtualQueryEx.restype = ctypes.c_size_t


def rmem_safe(addr, size):
    """Read a range that may span unreadable pages; unreadable parts read as zero."""
    out = bytearray(size)
    cur = addr
    end = addr + size
    while cur < end:
        mbi = _MBI()
        if not k32.VirtualQueryEx(h, ctypes.c_void_p(cur), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            break
        base = mbi.BaseAddress or 0
        rs = mbi.RegionSize
        if not rs or base + rs <= cur:
            break
        seg_end = min(end, base + rs)
        prot = mbi.Protect & 0xFF
        if mbi.State == MEM_COMMIT and prot in READABLE_PROTECT and not (mbi.Protect & PAGE_GUARD):
            d = rmem(cur, seg_end - cur)
            if d:
                off = cur - addr
                out[off:off + len(d)] = d
        cur = seg_end
    return bytes(out)


def _wbyte(addr, val):
    buf = ctypes.create_string_buffer(bytes([val]), 1)
    wr = ctypes.c_size_t(0)
    if k32.WriteProcessMemory(h, ctypes.c_void_p(addr), buf, 1, ctypes.byref(wr)) and wr.value == 1:
        return True
    old = wt.DWORD(0)
    if not k32.VirtualProtectEx(h, ctypes.c_void_p(addr), 1, PAGE_READWRITE, ctypes.byref(old)):
        return False
    ok = k32.WriteProcessMemory(h, ctypes.c_void_p(addr), buf, 1, ctypes.byref(wr)) and wr.value == 1
    rest = wt.DWORD(0)
    k32.VirtualProtectEx(h, ctypes.c_void_p(addr), 1, old.value if old.value else PAGE_READWRITE, ctypes.byref(rest))
    return bool(ok)


def _pe_sections(base):
    raw = rmem(base + 0x3C, 4)
    if not raw or len(raw) < 4:
        return []
    e_lfanew = struct.unpack("<I", raw)[0]
    hdr = rmem(base + e_lfanew, 24)
    if not hdr or len(hdr) < 24 or hdr[:4] != b"PE\x00\x00":
        return []
    nsec = struct.unpack_from("<H", hdr, 6)[0]
    optsz = struct.unpack_from("<H", hdr, 20)[0]
    tbl = rmem(base + e_lfanew + 24 + optsz, 40 * nsec)
    out = []
    if not tbl:
        return out
    for i in range(nsec):
        e = tbl[i * 40:(i + 1) * 40]
        if len(e) < 40:
            break
        name = e[:8].split(b"\x00")[0].decode("latin1", "replace")
        vsize, rva = struct.unpack_from("<II", e, 8)
        chars = struct.unpack_from("<I", e, 36)[0]
        if vsize > 0:
            out.append((name, base + rva, vsize, chars))
    return out


def _find_all(buf, needle, limit=16):
    out = []
    pos = 0
    while len(out) < limit:
        i = buf.find(needle, pos)
        if i < 0:
            break
        out.append(i)
        pos = i + 1
    return out


def _valid_flag_entry(flag_va, str_va):
    tag = rmem(flag_va, 24)
    if not tag or len(tag) < 24:
        return False
    if tag[0] not in (0, 1) or tag[1:8] != b"\x00" * 7:
        return False
    p, ln = struct.unpack_from("<QQ", tag, 8)
    if p != str_va or ln != len(LOADMODULE_NAME):
        return False
    nm = rmem(p, ln + 1)
    return nm == LOADMODULE_NAME + b"\x00"


def locate_loadmodule_flag(base=None):
    """Return the VA of the EnableLoadModule flag byte, or None."""
    base = base or get_base()
    if not base:
        return None
    fast = base + LOADMODULE_FLAG_RVA
    tag = rmem(fast, 24)
    if tag and len(tag) == 24 and tag[0] in (0, 1):
        p = struct.unpack_from("<Q", tag, 8)[0]
        if p and _valid_flag_entry(fast, p):
            return fast
    namez = LOADMODULE_NAME + b"\x00"
    sections = _pe_sections(base)
    str_vas = []
    for name, va, vsize, chars in sections:
        low = name.lower()
        if low in (".text", ".rsrc", ".reloc"):
            continue
        buf = rmem_safe(va, min(vsize, 0x4000000))
        for off in _find_all(buf, namez, 16):
            str_vas.append(va + off)
    if not str_vas:
        return None
    for name, va, vsize, chars in sections:
        low = name.lower()
        if low in (".text", ".rsrc", ".reloc") or not (chars & 0x80000000):
            continue
        buf = rmem_safe(va, min(vsize, 0x4000000))
        for sva in str_vas:
            pat = struct.pack("<Q", sva)
            for off in _find_all(buf, pat, 16):
                cand = va + off - 8
                if _valid_flag_entry(cand, sva):
                    return cand
    return None


def enable_loadmodule(base=None):
    """Set the EnableLoadModule FFlag byte to 1 so debug.loadmodule works. Idempotent."""
    if not h:
        return False
    base = base or get_base()
    if not base:
        return False
    flag = locate_loadmodule_flag(base)
    if flag is None:
        return False
    cur = rmem(flag, 1)
    if cur == b"\x01":
        return True
    if not _wbyte(flag, 1):
        return False
    return rmem(flag, 1) == b"\x01"
