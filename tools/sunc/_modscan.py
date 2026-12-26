"""Module memory scanner helper (temp probe tool)."""
import ctypes, ctypes.wintypes as wt, struct, sys, os, json

sys.path.insert(0, r"D:\HaumeaDev\haumea-repo\src\engine")
import kuiper as R

k32 = ctypes.WinDLL("kernel32", use_last_error=True)

class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wt.DWORD),
        ("PartitionId", wt.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
    ]

k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MEMORY_BASIC_INFORMATION), ctypes.c_size_t]
k32.VirtualQueryEx.restype = ctypes.c_size_t


def init(pid=None):
    base = os.path.join(os.environ["LOCALAPPDATA"], "Haumea")
    st = json.load(open(os.path.join(base, "hub_state.json")))
    R.set_pid(int(pid or st["pid"]))
    return R.get_base(), st


def sections(base):
    hdr = R.rmem(base, 0x1000)
    e_lfanew = struct.unpack_from("<I", hdr, 0x3C)[0]
    nsec = struct.unpack_from("<H", hdr, e_lfanew + 6)[0]
    optsz = struct.unpack_from("<H", hdr, e_lfanew + 20)[0]
    sec = e_lfanew + 24 + optsz
    out = []
    for i in range(nsec):
        o = sec + i * 40
        name = hdr[o:o + 8].rstrip(b"\0").decode("latin1")
        vsize, va, rsize, rptr = struct.unpack_from("<IIII", hdr, o + 8)
        out.append({"name": name, "addr": base + va, "vsize": vsize, "rsize": rsize})
    return out


def readable_regions(addr, size):
    """Yield (addr, size) readable committed chunks inside [addr, addr+size)."""
    cur = addr
    end = addr + size
    mbi = MEMORY_BASIC_INFORMATION()
    while cur < end:
        n = k32.VirtualQueryEx(R.h, ctypes.c_void_p(cur), ctypes.byref(mbi), ctypes.sizeof(mbi))
        if not n:
            cur += 0x1000
            continue
        rbase = mbi.BaseAddress or 0
        rsize = mbi.RegionSize
        prot = mbi.Protect
        readable = (mbi.State == 0x1000) and not (prot & 0x100) and not (prot & 0x01) and (prot != 0)
        if readable:
            s = max(cur, rbase)
            e = min(end, rbase + rsize)
            if e > s:
                yield s, e - s
            cur = rbase + rsize
        else:
            cur = max(cur, rbase + rsize)
        if rbase == 0 and rsize == 0:
            break


def read_chunk(addr, size, step=0x10000):
    out = bytearray()
    a = addr
    end = addr + size
    while a < end:
        n = min(step, end - a)
        b = R.rmem(a, n)
        if b:
            out += b
            a += len(b)
        else:
            b = R.rmem(a, 0x1000)
            if b:
                out += b
                a += len(b)
            else:
                out += b"\0" * 0x1000
                a += 0x1000
    return bytes(out)


def read_section(name):
    base, _ = init()
    for s in sections(base):
        if s["name"] == name:
            return s["addr"], read_chunk(s["addr"], s["vsize"])
    return None, None


def find_pattern(buf, base, pattern, limit=20):
    toks = pattern.split()
    masks = [t != "?" for t in toks]
    vals = bytes(int(t, 16) if t != "?" else 0 for t in toks)
    n = len(vals)
    # anchor on longest literal run
    best_i, best_len = 0, 0
    i = 0
    while i < n:
        if masks[i]:
            j = i
            while j < n and masks[j]:
                j += 1
            if j - i > best_len:
                best_len = j - i
                best_i = i
            i = j
        else:
            i += 1
    anchor = vals[best_i:best_i + best_len]
    hits = []
    pos = 0
    while len(hits) < limit:
        j = buf.find(anchor, pos)
        if j < 0:
            break
        start = j - best_i
        pos = j + 1
        if start < 0 or start + n > len(buf):
            continue
        ok = True
        for k in range(n):
            if masks[k] and buf[start + k] != vals[k]:
                ok = False
                break
        if ok:
            hits.append(base + start)
    return hits
