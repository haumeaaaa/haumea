import sys, os, pickle, time
ENGINE = os.path.dirname(os.path.abspath(__file__))
if os.path.join(ENGINE, "vendor") not in sys.path:
    sys.path.insert(0, os.path.join(ENGINE, "vendor"))
import blake3

TAB = os.path.join(ENGINE, "signer", "tables")
def read_bits(path):
    d = open(path,'rb').read(); out = []
    for i in range(0, len(d), 16):
        lo = int.from_bytes(d[i:i+8],'little'); hi = int.from_bytes(d[i+8:i+12],'little')
        out.append(lo | (hi<<64))
    return out
CONST = read_bits(os.path.join(TAB,'signature-constant.bin'))[0]
LA = read_bits(os.path.join(TAB,'signature-linear-a.bin'))
LB = read_bits(os.path.join(TAB,'signature-linear-b.bin'))
TBL = read_bits(os.path.join(TAB,'signature-quadratic.bin'))

def pair_index(l, r): return l + 15*r - r*(r+1)//2 - 1
def byteterm(idx, val):
    if not val: return 0
    return LA[idx*256+val] ^ LB[idx*256+val]
LIN = [byteterm(i//8, 1<<(i%8)) for i in range(128)]
QUAD = [0]*(128*128)
for L in range(128):
    for R in range(L):
        if L//8 == R//8:
            c = byteterm(L//8, (1<<(L%8)) | (1<<(R%8))) ^ LIN[L] ^ LIN[R]
        else:
            c = TBL[(pair_index(L//8, R//8)*8 + 7 - (L%8))*256 + (1<<(R%8))]
        QUAD[L*128+R] = c; QUAD[R*128+L] = c

def polynomial(v):
    res = CONST
    x = v
    while x:
        lsb = x & -x; L = lsb.bit_length()-1; x ^= lsb
        res ^= LIN[L]
        base = L*128
        y = v & (lsb-1)
        while y:
            b2 = y & -y; R = b2.bit_length()-1; y ^= b2
            res ^= QUAD[base+R]
    return res

def evaluate_bytes(sig):
    res = CONST
    for L in range(16):
        bl = sig[L]
        res ^= byteterm(L, bl)
        for R in range(L):
            br = sig[R]
            if not br: continue
            for bit in range(8):
                if bl & (128>>bit):
                    res ^= TBL[(pair_index(L,R)*8+bit)*256+br]
    return res

class Basis:
    __slots__ = ('rows','count','pivots_desc')
    def __init__(self):
        self.rows = [0]*128; self.count = 0; self.pivots_desc = []
    def copy(self):
        b = Basis(); b.rows = self.rows[:]; b.count = self.count; b.pivots_desc = self.pivots_desc[:]; return b
    def insert(self, v):
        rows = self.rows
        while v:
            p = v.bit_length()-1
            r = rows[p]
            if not r:
                rows[p] = v; self.count += 1; self.pivots_desc.append(p); self.pivots_desc.sort(reverse=True); return
            v ^= r
    def reduce(self, v):
        rows = self.rows
        for p in self.pivots_desc:
            if (v >> p) & 1:
                v ^= rows[p]
        return v
    def reduce_full(self, v):
        rows = self.rows
        for p in range(127, -1, -1):
            if (v>>p)&1:
                v ^= rows[p]
        return v
    def kernel(self):
        rows = self.rows; res = []
        nonfree = [p for p in range(128) if rows[p]]
        for free in range(128):
            if rows[free]: continue
            v = 1 << free
            for p in nonfree:
                if (rows[p] & v).bit_count() & 1:
                    v |= 1 << p
            res.append(v)
        return res

def prepare_cpp_like():
    t0 = time.time()
    Images = Basis()
    layers = []
    step = 0
    while step < 16 and Images.count < 96:
        # Projected = Images.reduce(q)
        proj = [Images.reduce(q) for q in QUAD]
        Eqs = Basis()
        # only outputs not in pivot positions of Images can be nonzero after reduce
        piv = [p for p in range(96) if Images.rows[p]]
        # Actually Images may have pivots >= 96? Target space is 96 bits; Images rows come from Polynomial (96 bits) reduced.
        # Build equations for each output 0..95
        if Images.count == 0:
            # fast path: QUAD directly
            for o in range(96):
                bit = 1 << o
                for L in range(128):
                    row = 0
                    base = L*128
                    for R in range(128):
                        if QUAD[base+R] & bit:
                            row |= 1 << R
                    if row: Eqs.insert(row)
        else:
            # reduce rows: For each L, compute rows for each output using set bits
            for L in range(128):
                base = L*128
                arr = [0]*96
                for R in range(128):
                    v = proj[base+R]
                    while v:
                        b = v & -v; o = b.bit_length()-1; v ^= b
                        arr[o] |= 1 << R
                for o in range(96):
                    if arr[o]: Eqs.insert(arr[o])
        K = Eqs.kernel()
        Expanded = Images.copy()
        CurI = [0]*96; CurD = [0]*96
        for d in K:
            img = polynomial(d) ^ CONST
            Expanded.insert(img)
            img2 = Images.reduce(img)
            dd = d
            while img2:
                p = img2.bit_length()-1
                if not CurI[p]:
                    CurI[p] = img2; CurD[p] = dd; break
                img2 ^= CurI[p]; dd ^= CurD[p]
        print("step", step, "Images", Images.count, "->", Expanded.count, "kernel", len(K), "%.1fs" % (time.time()-t0)); sys.stdout.flush()
        if Expanded.count <= Images.count:
            raise RuntimeError("no progress")
        layers.append((Images.copy(), CurI, CurD))
        Images = Expanded
        step += 1
    if Images.count != 96:
        raise RuntimeError("incomplete image %d" % Images.count)
    return layers

def solve(layers, target):
    if target >> 96: raise ValueError("target > 96 bits")
    value = 0
    for Prev, CurI, CurD in reversed(layers):
        rem = Prev.reduce(target ^ polynomial(value))
        for p in range(95, -1, -1):
            if (rem>>p)&1:
                rem ^= CurI[p]; value ^= CurD[p]
        if rem:
            raise RuntimeError("outside layer image")
    if polynomial(value) != target:
        raise RuntimeError("preimage failed")
    return value

def sign_bc(bc):
    h = blake3.blake3(bc).digest()
    target = int.from_bytes(h[4:16], 'little')
    sig = solve(LAYERS, target)
    sig16 = sig.to_bytes(16, 'little')
    trailer = sig16 + bytes(sig16[i] ^ b for i,b in enumerate((0x70,0x18,0x17,0x74))) + bytes(sig16[i] ^ b for i,b in enumerate((0x32,0xc4,0x6a,0x01)))
    return bc + trailer

CACHE = os.path.join(ENGINE, 'signer', 'layers_cache.pkl')

def _wrap_basis(rows, count):
    b = Basis.__new__(Basis)
    b.rows = rows
    b.count = count
    b.pivots_desc = sorted([p for p in range(128) if rows[p]], reverse=True)
    return b

def get_layers():
    if os.path.exists(CACHE):
        try:
            raw = pickle.load(open(CACHE, 'rb'))
            if len(raw) >= 6:
                return [(_wrap_basis(r, c), I, D) for r, c, I, D in raw]
        except Exception as ex:
            print("cache load failed:", ex)
    layers = prepare_cpp_like()
    raw = [(p.rows[:], p.count, I, D) for p, I, D in layers]
    pickle.dump(raw, open(CACHE, 'wb'))
    return layers

_LAYERS = None
def layers():
    global _LAYERS
    if _LAYERS is None:
        _LAYERS = get_layers()
    return _LAYERS

def solve_target(target):
    return solve(layers(), target)

def sign_bc(bc):
    h = blake3.blake3(bc).digest()
    target = int.from_bytes(h[4:16], 'little')
    sig = solve_target(target)
    sig16 = sig.to_bytes(16, 'little')
    trailer = sig16 + bytes(sig16[i] ^ b for i, b in enumerate((0x70, 0x18, 0x17, 0x74))) + bytes(sig16[i] ^ b for i, b in enumerate((0x32, 0xc4, 0x6a, 0x01)))
    return bc + trailer

if __name__ == "__main__":
    import time
    t0 = time.time()
    test = b"\x0e\x03hello world"
    signed = sign_bc(test)
    sig = signed[-24:-8]
    h = blake3.blake3(test).digest()
    ev = evaluate_bytes(sig)
    print("first sign %.2fs" % (time.time()-t0))
    print("selftest ok:", ev == int.from_bytes(h[4:16],'little'), ev.to_bytes(12,'little').hex(), h[4:16].hex())
    print("KEYOK:", all((signed[-24+16+i]^signed[-24+i])==b for i,b in enumerate((0x70,0x18,0x17,0x74))), "MARKOK:", all((signed[-24+20+i]^signed[-24+i])==b for i,b in enumerate((0x32,0xc4,0x6a,0x01))))
