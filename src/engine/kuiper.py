# Kuiper - c1f9 process memory reader used by Haumea's Namaka injector.
import ctypes, ctypes.wintypes as wt, struct

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.ReadProcessMemory.restype = wt.BOOL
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
