import struct, sys

def rva_to_off(data, rva):
    e_lfanew = struct.unpack_from('<I', data, 0x3C)[0]
    nsec = struct.unpack_from('<H', data, e_lfanew + 6)[0]
    optsz = struct.unpack_from('<H', data, e_lfanew + 20)[0]
    sec = e_lfanew + 24 + optsz
    for i in range(nsec):
        o = sec + i * 40
        name = data[o:o + 8].rstrip(b'\0').decode('latin1')
        vsize, va, rsize, rptr = struct.unpack_from('<IIII', data, o + 8)
        if va <= rva < va + max(vsize, rsize):
            return rptr + (rva - va), name
    return None, None

def main():
    path = sys.argv[1]
    rva = int(sys.argv[2], 16)
    before = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x40
    after = int(sys.argv[4], 16) if len(sys.argv) > 4 else 0x80
    data = open(path, 'rb').read()
    imagebase = struct.unpack_from('<Q', data, struct.unpack_from('<I', data, 0x3C)[0] + 24 + 24)[0]
    off, secname = rva_to_off(data, rva)
    print("imagebase 0x%x rva 0x%x -> off 0x%x (%s)" % (imagebase, rva, off or 0, secname))
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    start = off - before
    code = data[start: off + after]
    for insn in md.disasm(code, rva - before):
        mark = " <<<" if insn.address == rva else ""
        print("0x%x: %-8s %s%s" % (insn.address, insn.mnemonic, insn.op_str, mark))

if __name__ == '__main__':
    main()
