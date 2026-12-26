# Kuiper - process memory reader used by Haumea's Namaka injector.
import ctypes, ctypes.wintypes as wt, struct, time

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

# Build offsets for Roblox 0.751.0.7511605, version-52ce6b53b208434f
# (supported builds live in engine/roblox_compat.json; roblox_compat.py gates inject)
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
# EnableLoadModule FFlag entry in .data (52ce): { u8 flag; 7 pad; const char* name; size_t len }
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
    # c_char (not c_ubyte): buf.raw returns the bytes in one C copy. Slicing a
    # c_ubyte array builds a Python int list first (~25 MB/s vs ~2 GB/s).
    buf = (ctypes.c_char * size)()
    rd = ctypes.c_size_t(0)
    ok = k32.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(rd))
    if not ok:
        return None
    n = rd.value
    if n == size:
        return buf.raw
    return buf.raw[:n]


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


# --- Process thread freeze (consistent heap snapshot for GC walking) ---

class _THREADENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ThreadID", wt.DWORD),
                ("th32OwnerProcessID", wt.DWORD), ("tpBasePri", wt.LONG),
                ("tpDeltaPri", wt.LONG), ("dwFlags", wt.DWORD)]


k32.OpenThread.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.OpenThread.restype = wt.HANDLE
k32.SuspendThread.argtypes = [wt.HANDLE]
k32.SuspendThread.restype = wt.DWORD
k32.ResumeThread.argtypes = [wt.HANDLE]
k32.ResumeThread.restype = wt.DWORD
k32.Thread32First.argtypes = [wt.HANDLE, ctypes.POINTER(_THREADENTRY32)]
k32.Thread32First.restype = wt.BOOL
k32.Thread32Next.argtypes = [wt.HANDLE, ctypes.POINTER(_THREADENTRY32)]
k32.Thread32Next.restype = wt.BOOL


def suspend_threads(pid=None):
    """Suspend every thread of the target process; returns handles for resume_threads()."""
    pid = pid or PID
    snap = k32.CreateToolhelp32Snapshot(0x00000004, 0)
    if not snap or snap == (1 << 64) - 1:
        return []
    handles = []
    te = _THREADENTRY32()
    te.dwSize = ctypes.sizeof(_THREADENTRY32)
    try:
        if k32.Thread32First(snap, ctypes.byref(te)):
            while True:
                if te.th32OwnerProcessID == pid:
                    th = k32.OpenThread(0x0002, False, te.th32ThreadID)
                    if th:
                        if k32.SuspendThread(th) != 0xFFFFFFFF:
                            handles.append(th)
                        else:
                            k32.CloseHandle(th)
                if not k32.Thread32Next(snap, ctypes.byref(te)):
                    break
    finally:
        k32.CloseHandle(snap)
    return handles


def resume_threads(handles):
    for th in handles:
        try:
            k32.ResumeThread(th)
        finally:
            k32.CloseHandle(th)
    handles.clear()


# --- Remote native call: redirect a waiting thread (Hyperion kills CreateRemoteThread) ---

MEM_COMMIT_RESERVE = 0x3000
MEM_RELEASE = 0x8000
PAGE_EXECUTE_READWRITE = 0x40
k32.VirtualAllocEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, wt.DWORD]
k32.VirtualAllocEx.restype = ctypes.c_void_p
k32.VirtualFreeEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD]
k32.VirtualFreeEx.restype = wt.BOOL


def valloc(size, protect=PAGE_EXECUTE_READWRITE):
    p = k32.VirtualAllocEx(h, None, size, MEM_COMMIT_RESERVE, protect)
    return int(p) if p else 0


def vfree(addr):
    if addr:
        k32.VirtualFreeEx(h, ctypes.c_void_p(addr), 0, MEM_RELEASE)


def wmem(addr, data):
    data = bytes(data)
    wr = ctypes.c_size_t(0)
    buf = ctypes.create_string_buffer(data, len(data))
    if not k32.WriteProcessMemory(h, ctypes.c_void_p(addr), buf, len(data), ctypes.byref(wr)):
        return False
    return wr.value == len(data)


THREAD_SUSPEND_RESUME = 0x0002
THREAD_GET_CONTEXT = 0x0008
THREAD_SET_CONTEXT = 0x0010
THREAD_QUERY_INFORMATION = 0x0040
THREAD_CALL_ACCESS = (THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT |
                      THREAD_SET_CONTEXT | THREAD_QUERY_INFORMATION)
CONTEXT_FULL = 0x0010000B

k32.GetThreadContext.argtypes = [wt.HANDLE, ctypes.c_void_p]
k32.GetThreadContext.restype = wt.BOOL
k32.SetThreadContext.argtypes = [wt.HANDLE, ctypes.c_void_p]
k32.SetThreadContext.restype = wt.BOOL


class _CONTEXT64(ctypes.Structure):
    _fields_ = [
        ("P1Home", ctypes.c_uint64), ("P2Home", ctypes.c_uint64), ("P3Home", ctypes.c_uint64),
        ("P4Home", ctypes.c_uint64), ("P5Home", ctypes.c_uint64), ("P6Home", ctypes.c_uint64),
        ("ContextFlags", wt.DWORD), ("MxCsr", wt.DWORD),
        ("SegCs", wt.WORD), ("SegDs", wt.WORD), ("SegEs", wt.WORD),
        ("SegFs", wt.WORD), ("SegGs", wt.WORD), ("SegSs", wt.WORD),
        ("EFlags", wt.DWORD),
        ("Dr0", ctypes.c_uint64), ("Dr1", ctypes.c_uint64), ("Dr2", ctypes.c_uint64),
        ("Dr3", ctypes.c_uint64), ("Dr6", ctypes.c_uint64), ("Dr7", ctypes.c_uint64),
        ("Rax", ctypes.c_uint64), ("Rcx", ctypes.c_uint64), ("Rdx", ctypes.c_uint64),
        ("Rbx", ctypes.c_uint64), ("Rsp", ctypes.c_uint64), ("Rbp", ctypes.c_uint64),
        ("Rsi", ctypes.c_uint64), ("Rdi", ctypes.c_uint64), ("R8", ctypes.c_uint64),
        ("R9", ctypes.c_uint64), ("R10", ctypes.c_uint64), ("R11", ctypes.c_uint64),
        ("R12", ctypes.c_uint64), ("R13", ctypes.c_uint64), ("R14", ctypes.c_uint64),
        ("R15", ctypes.c_uint64), ("Rip", ctypes.c_uint64),
        ("FltSave", ctypes.c_byte * 512), ("VecReg", ctypes.c_byte * 416),
        ("VectorControl", ctypes.c_uint64), ("DebugControl", ctypes.c_uint64),
        ("LastBranchToRip", ctypes.c_uint64), ("LastBranchFromRip", ctypes.c_uint64),
        ("LastExceptionToRip", ctypes.c_uint64), ("LastExceptionFromRip", ctypes.c_uint64),
    ]


def _ctx_alloc():
    raw = ctypes.create_string_buffer(ctypes.sizeof(_CONTEXT64) + 16)
    addr = (ctypes.addressof(raw) + 15) & ~15
    return raw, addr


def _module_list(pid=None):
    pid = pid or PID

    class MODULEENTRY32(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("th32ModuleID", wt.DWORD), ("th32ProcessID", wt.DWORD),
                    ("GlblcntUsage", wt.DWORD), ("ProccntUsage", wt.DWORD), ("modBaseAddr", ctypes.c_void_p),
                    ("modBaseSize", wt.DWORD), ("hModule", wt.HMODULE), ("szModule", ctypes.c_char * 256),
                    ("szExePath", ctypes.c_char * 260)]

    snap = k32.CreateToolhelp32Snapshot(0x00000008, pid)
    if not snap or snap == (1 << 64) - 1:
        return []
    me = MODULEENTRY32()
    me.dwSize = ctypes.sizeof(MODULEENTRY32)
    out = []
    if k32.Module32First(snap, ctypes.byref(me)):
        while True:
            out.append((me.modBaseAddr or 0, me.modBaseSize, me.szModule.decode("latin1", "replace").lower()))
            if not k32.Module32Next(snap, ctypes.byref(me)):
                break
    k32.CloseHandle(snap)
    return out


def _thread_ids(pid=None):
    pid = pid or PID
    snap = k32.CreateToolhelp32Snapshot(0x00000004, 0)
    if not snap or snap == (1 << 64) - 1:
        return []
    out = []
    te = _THREADENTRY32()
    te.dwSize = ctypes.sizeof(te)
    try:
        if k32.Thread32First(snap, ctypes.byref(te)):
            while True:
                if te.th32OwnerProcessID == pid:
                    out.append(te.th32ThreadID)
                if not k32.Thread32Next(snap, ctypes.byref(te)):
                    break
    finally:
        k32.CloseHandle(snap)
    return out


_PARK_CACHE = {}


def _find_park(base):
    """Find a `jmp $` (EB FE) inside the module .text to park a thread on return."""
    if base in _PARK_CACHE:
        return _PARK_CACHE[base]
    park = 0
    for name, va, vsize, chars in _pe_sections(base):
        if name != ".text":
            continue
        off = 0
        step = 0x10000
        while off < vsize:
            n = min(step, vsize - off)
            chunk = rmem(va + off, n)
            if not chunk:
                if step > 0x1000:
                    step = 0x1000
                    continue
                off += 0x1000
                continue
            i = chunk.find(b"\xeb\xfe")
            if i >= 0:
                park = va + off + i
                break
            off += len(chunk)
        break
    _PARK_CACHE[base] = park
    return park


def _text_range(base):
    for name, va, vsize, chars in _pe_sections(base):
        if name == ".text":
            return va, va + vsize
    return 0, 0


def _open_in_text(tid, lo, hi, addr, ctx):
    """Suspend tid and return its handle only if it is executing inside module .text."""
    th = k32.OpenThread(THREAD_CALL_ACCESS, False, tid)
    if not th:
        return None
    if k32.SuspendThread(th) == 0xFFFFFFFF:
        k32.CloseHandle(th)
        return None
    ctypes.memset(addr, 0, ctypes.sizeof(_CONTEXT64))
    ctx.ContextFlags = CONTEXT_FULL
    ok = k32.GetThreadContext(th, ctypes.c_void_p(addr))
    if not ok or not (lo <= ctx.Rip < hi):
        k32.ResumeThread(th)
        k32.CloseHandle(th)
        return None
    return th


_ntdll = ctypes.WinDLL("ntdll")
_ntdll.NtQueryInformationThread.restype = ctypes.c_ulong
_ntdll.NtQueryInformationThread.argtypes = [wt.HANDLE, ctypes.c_ulong, ctypes.c_void_p,
                                            ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]


def _thread_stack(th):
    """Return (teb, stack_base, stack_limit) for a thread handle."""
    tbi = ctypes.create_string_buffer(0x40)
    ret = ctypes.c_ulong(0)
    if _ntdll.NtQueryInformationThread(th, 0, tbi, 0x30, ctypes.byref(ret)) != 0:
        return 0, 0, 0
    teb = struct.unpack_from("<Q", tbi.raw, 8)[0]
    if not teb:
        return 0, 0, 0
    b = rmem(teb + 0x08, 16)
    if not b or len(b) < 16:
        return teb, 0, 0
    return teb, struct.unpack_from("<Q", b, 0)[0], struct.unpack_from("<Q", b, 8)[0]


def call_native(fn, rcx=0, rdx=0, r8=0, r9=0, timeout_ms=8000, pick_timeout=2.5):
    """Call fn(rcx, rdx, r8, r9) by temporarily redirecting a running module thread.

    CreateRemoteThread is killed by Hyperion before the first instruction, and
    threads blocked in ntdll syscalls ignore SetThreadContext. A thread whose
    RIP is inside the module .text is suspended, given the target function and
    args, resumed on free space of its own stack (a `jmp $` gadget serves as
    the return address) and polled until it parks on that gadget. Using the
    thread's real stack matters: Hyperion's guard-page VEH declines execute
    faults whose RSP lies outside the thread's TEB stack bounds. The original
    context is restored afterwards. Returns (finished, rax).
    """
    if not h or not fn:
        return False, 0
    base = get_base()
    if not base:
        return False, 0
    park = _find_park(base)
    lo, hi = _text_range(base)
    if not park or not lo:
        return False, 0
    raw, addr = _ctx_alloc()
    ctx = _CONTEXT64.from_address(addr)

    th = None
    stack_avail = 0
    pick_end = time.time() + pick_timeout
    while time.time() < pick_end and th is None:
        for tid in _thread_ids():
            th = _open_in_text(tid, lo, hi, addr, ctx)
            if not th:
                continue
            _, sb, sl = _thread_stack(th)
            if not sl or ctx.Rsp <= sl + 0x1800 or (sb and ctx.Rsp > sb):
                k32.ResumeThread(th)
                k32.CloseHandle(th)
                th = None
                continue
            stack_avail = ctx.Rsp - sl
            break
        if th is None:
            time.sleep(0.002)
    if th is None:
        return False, 0

    orig = ctypes.string_at(addr, ctypes.sizeof(_CONTEXT64))
    orig_rsp = ctx.Rsp
    slack = min(0x4000, max(0x800, stack_avail - 0x1000))
    new_rsp = ((orig_rsp - slack) & ~0xF) + 8
    if not (wmem(new_rsp - 0x400, b"\x00" * 0x400) and wmem(new_rsp, struct.pack("<Q", park))):
        k32.ResumeThread(th)
        k32.CloseHandle(th)
        return False, 0

    ctx.Rax = 0
    ctx.Rbx = 0
    ctx.Rbp = 0
    ctx.Rsi = 0
    ctx.Rdi = 0
    ctx.Rsp = new_rsp
    ctx.R8 = r8 & 0xFFFFFFFFFFFFFFFF
    ctx.R9 = r9 & 0xFFFFFFFFFFFFFFFF
    ctx.R10 = 0
    ctx.R11 = 0
    ctx.R12 = 0
    ctx.R13 = 0
    ctx.R14 = 0
    ctx.R15 = 0
    ctx.Rcx = rcx & 0xFFFFFFFFFFFFFFFF
    ctx.Rdx = rdx & 0xFFFFFFFFFFFFFFFF
    ctx.Rip = fn
    ctx.EFlags = 0x202
    ctx.ContextFlags = CONTEXT_FULL
    if not k32.SetThreadContext(th, ctypes.c_void_p(addr)):
        k32.ResumeThread(th)
        k32.CloseHandle(th)
        return False, 0
    k32.ResumeThread(th)

    parked = False
    rax = 0
    t_end = time.time() + max(0.05, timeout_ms / 1000.0)
    while time.time() < t_end:
        if k32.SuspendThread(th) == 0xFFFFFFFF:
            break
        ctypes.memset(addr, 0, ctypes.sizeof(_CONTEXT64))
        ctx.ContextFlags = CONTEXT_FULL
        if not k32.GetThreadContext(th, ctypes.c_void_p(addr)):
            k32.ResumeThread(th)
            break
        if ctx.Rip == park:
            parked = True
            rax = ctx.Rax
            break
        k32.ResumeThread(th)
        time.sleep(0.002)
    if not parked:
        k32.SuspendThread(th)
    ctypes.memmove(addr, orig, len(orig))
    ctx.ContextFlags = CONTEXT_FULL
    k32.SetThreadContext(th, ctypes.c_void_p(addr))
    k32.ResumeThread(th)
    k32.CloseHandle(th)
    return (True, rax) if parked else (False, 0)
