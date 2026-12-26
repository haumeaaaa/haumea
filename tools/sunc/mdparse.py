import struct, sys, os
from collections import OrderedDict

def parse(path):
    data = open(path, 'rb').read()
    sig, ver, nstreams, srva, chk, ts, flags = struct.unpack_from('<4sIIIIII', data, 0)
    assert sig == b'MDMP', sig
    streams = {}
    for i in range(nstreams):
        st, sz, rva = struct.unpack_from('<III', data, srva + i * 12)
        streams[st] = (sz, rva)

    modules = []
    if 4 in streams:
        sz, rva = streams[4]
        cnt = struct.unpack_from('<I', data, rva)[0]
        for i in range(cnt):
            o = rva + 4 + i * 108
            base, size, csum, tstamp, namerva = struct.unpack_from('<QIIII', data, o)
            nlen = struct.unpack_from('<I', data, namerva)[0]
            name = data[namerva + 4: namerva + 4 + nlen].decode('utf-16-le', 'replace')
            modules.append((base, size, name))

    mem = []
    if 9 in streams:
        sz, rva = streams[9]
        cnt, base_rva = struct.unpack_from('<QQ', data, rva)
        for i in range(cnt):
            start, size = struct.unpack_from('<QQ', data, rva + 16 + i * 16)
            mem.append((start, size, base_rva))
            base_rva += size
    elif 5 in streams:
        sz, rva = streams[5]
        cnt = struct.unpack_from('<I', data, rva)[0]
        for i in range(cnt):
            start, size, mrva = struct.unpack_from('<QII', data, rva + 4 + i * 16)
            mem.append((start, size, mrva))

    exc = None
    if 6 in streams:
        sz, rva = streams[6]
        tid, align = struct.unpack_from('<II', data, rva)
        code, eflags, rec, addr, nparams = struct.unpack_from('<IIQQI', data, rva + 8)
        info = struct.unpack_from('<15Q', data, rva + 40)
        csz, crva = struct.unpack_from('<II', data, rva + 160)
        ctx = crva
        regs = {}
        for name, off in (('rax', 0x78), ('rcx', 0x80), ('rdx', 0x88), ('rbx', 0x90),
                          ('rsp', 0x98), ('rbp', 0xA0), ('rsi', 0xA8), ('rdi', 0xB0),
                          ('r8', 0xB8), ('r9', 0xC0), ('r10', 0xC8), ('r11', 0xD0),
                          ('r12', 0xD8), ('r13', 0xE0), ('r14', 0xE8), ('r15', 0xF0),
                          ('rip', 0xF8)):
            regs[name] = struct.unpack_from('<Q', data, ctx + off)[0]
        exc = dict(tid=tid, code=code, addr=addr, nparams=nparams,
                   info=info[:nparams], regs=regs)
    return data, modules, mem, exc

def main(path):
    data, modules, mem, exc = parse(path)
    def mod_of(addr):
        best = None
        for b, s, n in modules:
            if b <= addr < b + s:
                if best is None or (addr - b) < best[2]:
                    best = (n, b, addr - b)
        return best
    def get_mem(addr, n):
        for s, sz, m in mem:
            if s <= addr and addr + n <= s + sz:
                return data[m + (addr - s): m + (addr - s) + n]
        return None

    print("modules:", len(modules), "ranges:", len(mem))
    if not exc:
        print("no exception stream")
        return
    print("tid=%d code=0x%x excaddr=0x%x" % (exc['tid'], exc['code'], exc['addr']))
    m = mod_of(exc['addr'])
    print("exception address in: %s" % (("%s+0x%x" % (os.path.basename(m[0]), m[2])) if m else "??? (not in module)"))
    r = exc['regs']
    print("rip=0x%x rsp=0x%x rbp=0x%x" % (r['rip'], r['rsp'], r['rbp']))
    m = mod_of(r['rip'])
    print("rip in: %s" % (("%s+0x%x" % (os.path.basename(m[0]), m[2])) if m else "??? (heap/jit)"))
    for k in ('rax', 'rbx', 'rcx', 'rdx', 'rsi', 'rdi', 'r8', 'r9', 'r10', 'r11', 'r12', 'r13', 'r14', 'r15'):
        v = r[k]
        mm = mod_of(v)
        print("  %-3s = 0x%016x%s" % (k, v, (" %s+0x%x" % (os.path.basename(mm[0]), mm[2])) if mm else ""))
    print("  info:", [hex(x) for x in exc['info']])

    rsp = r['rsp']
    raw = get_mem(rsp, 0x3000)
    if raw is None:
        # try smaller windows
        for a in range(rsp - 0x400, rsp + 0x400, 0x40):
            raw = get_mem(a, 0x100)
            if raw:
                print("stack readable near 0x%x" % a)
                break
    if raw:
        print("--- stack scan @rsp=0x%x" % rsp)
        for i in range(0, len(raw) - 8, 8):
            v = struct.unpack_from('<Q', raw, i)[0]
            mm = mod_of(v)
            if mm:
                print("  [rsp+0x%03x] 0x%x %s+0x%x" % (i, v, os.path.basename(mm[0]), mm[2]))
    else:
        print("no stack memory for rsp 0x%x" % rsp)
        for s, sz, m in mem:
            if abs(s - rsp) < 0x1000000:
                print("  nearby range 0x%x+0x%x" % (s, sz))

if __name__ == '__main__':
    main(sys.argv[1])
