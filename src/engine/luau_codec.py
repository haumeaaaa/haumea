import struct

LBC_CONSTANT_NIL = 0
LBC_CONSTANT_BOOLEAN = 1
LBC_CONSTANT_NUMBER = 2
LBC_CONSTANT_STRING = 3
LBC_CONSTANT_IMPORT = 4
LBC_CONSTANT_TABLE = 5
LBC_CONSTANT_CLOSURE = 6
LBC_CONSTANT_VECTOR = 7
LBC_CONSTANT_TABLE_WITH_CONSTANTS = 8
LBC_CONSTANT_INTEGER_DEPRECATED = 9
LBC_CONSTANT_CLASS_SHAPE = 10
LBC_CONSTANT_VECTORD = 11

# opcodes with AUX second word; 89 FASTPCALL and 92 FINCONSTRUCT are single-word,
# 73 FASTCALL1 carries its argument in B and jump in C (no AUX).
TWO_WORD_OPS = {
    7, 8, 12, 15, 16, 20, 27, 28, 29, 30, 31, 32, 53, 55, 58, 60, 66, 74, 75, 77, 78, 79, 80,
    83, 84, 85, 86, 87, 88, 90, 91, 93, 94,
}


def oplen(op):
    return 2 if op in TWO_WORD_OPS else 1


def rv(b, p):
    v = 0
    s = 0
    while True:
        x = b[p]
        p += 1
        v |= (x & 0x7f) << s
        if not (x & 0x80):
            break
        s += 7
    return v, p


def parse_function_data(b, p, end, strings=None):
    start = p
    maxstacksize = b[p]
    numparams = b[p + 1]
    nups = b[p + 2]
    is_vararg = b[p + 3]
    flags = b[p + 4]
    p += 5
    ti, p = rv(b, p)
    p += ti
    sizecode, p = rv(b, p)
    code_off = p
    p += sizecode * 4
    nconst, p = rv(b, p)
    consts = []
    for _ in range(nconst):
        t = b[p]
        p += 1
        if t == LBC_CONSTANT_NIL:
            consts.append(("nil", None))
        elif t == LBC_CONSTANT_BOOLEAN:
            consts.append(("bool", b[p] & 1))
            p += 1
        elif t == LBC_CONSTANT_NUMBER:
            consts.append(("num", bytes(b[p:p + 8])))
            p += 8
        elif t == LBC_CONSTANT_STRING:
            sid, p = rv(b, p)
            val = strings[sid - 1] if (strings is not None and 1 <= sid <= len(strings)) else None
            consts.append(("str", val))
        elif t == LBC_CONSTANT_IMPORT:
            p += 4
            consts.append(("imp", None))
        elif t == LBC_CONSTANT_TABLE:
            n, p = rv(b, p)
            for _ in range(n):
                _, p = rv(b, p)
            consts.append(("tbl", None))
        elif t == LBC_CONSTANT_TABLE_WITH_CONSTANTS:
            n, p = rv(b, p)
            for _ in range(n):
                _, p = rv(b, p)
                p += 4
            consts.append(("tbl", None))
        elif t == LBC_CONSTANT_CLOSURE:
            _, p = rv(b, p)
            consts.append(("fun", None))
        elif t == LBC_CONSTANT_VECTOR:
            p += 16
            consts.append(("vec", None))
        elif t == LBC_CONSTANT_VECTORD:
            p += 32
            consts.append(("vec", None))
        elif t == LBC_CONSTANT_CLASS_SHAPE:
            _, p = rv(b, p)
            p += 2
            nprops, p = rv(b, p)
            nmeth, p = rv(b, p)
            for _ in range(nprops + nmeth):
                _, p = rv(b, p)
            consts.append(("cls", None))
        elif t == LBC_CONSTANT_INTEGER_DEPRECATED:
            raise ValueError("integer deprecated const")
        else:
            raise ValueError("unknown const tag %d at %d" % (t, p - 1))
    nproto, p = rv(b, p)
    for _ in range(nproto):
        _, p = rv(b, p)
    _, p = rv(b, p)  # debuglinedefined
    _, p = rv(b, p)  # debugname
    haslines = b[p]; p += 1
    if haslines:
        logspan = b[p]; p += 1
        span = 1 << logspan
        p += sizecode
        baseline = (sizecode - 1) // span + 1 if sizecode else 0
        p += baseline * 4
    hasdebug = b[p]; p += 1
    if hasdebug:
        nloc, p = rv(b, p)
        for _ in range(nloc):
            _, p = rv(b, p)
            _, p = rv(b, p)
            _, p = rv(b, p)
            p += 1
        nup, p = rv(b, p)
        for _ in range(nup):
            _, p = rv(b, p)
    nfb, p = rv(b, p)
    for _ in range(nfb):
        kind = b[p]; p += 1
        if kind == 0 or kind == 1:
            _, p = rv(b, p)
    if flags & 8:
        _, p = rv(b, p)
    return dict(code_off=code_off, sizecode=sizecode, flags=flags, func_end=p, func_start=start,
                meta=dict(nups=nups, numparams=numparams, is_vararg=is_vararg,
                          maxstacksize=maxstacksize, flags=flags),
                sizek=nconst, consts=consts)


def parse_module(blob, off=0):
    p = off
    ver = blob[p]; tv = blob[p + 1]; p += 2
    nstr, p = rv(blob, p)
    strings = []
    for _ in range(nstr):
        ln, p = rv(blob, p)
        strings.append(blob[p:p + ln]); p += ln
    while True:
        x = blob[p]; p += 1
        if x == 0:
            break
        _, p = rv(blob, p)
    nfun, p = rv(blob, p)
    funcs = []
    for _ in range(nfun):
        sz, p = rv(blob, p)
        fend = p + sz
        f = parse_function_data(blob, p, fend, strings)
        if f["func_end"] != fend:
            raise ValueError("func parse mismatch: end=%d expect=%d (delta %d)" % (f["func_end"], fend, f["func_end"] - fend))
        funcs.append(f)
        p = fend
    main, p = rv(blob, p)
    return dict(version=ver, typesver=tv, nstr=nstr, nfun=nfun, main=main, end=p, funcs=funcs, strings=strings)


def _const_sig_token(c):
    k, v = c
    if k == "nil":
        return "n"
    if k == "bool":
        return "b1" if v else "b0"
    if k == "num":
        return "d" + (v or b"").hex()
    if k == "str":
        return "s" + (v or b"").hex()
    if k == "tbl":
        return "t"
    if k == "fun":
        return "f"
    if k == "vec":
        return "v"
    if k == "imp":
        return "i"
    return "c"


def proto_signature(f):
    """Runtime-matchable signature of a parsed function (structure + O0 constants)."""
    m = f["meta"]
    head = "%d:%d:%d:%d:%d|%d|" % (m["nups"], m["numparams"], m["is_vararg"],
                                   m["maxstacksize"], m["flags"], f["sizek"])
    return head + ";".join(_const_sig_token(c) for c in f["consts"])


def o1_constants(f):
    """Descriptors for the -O1 constant view of a parsed function.
    Non-basic constants (resolved imports, tables, closures, vectors) become
    ('other', None), matching the runtime filter that maps them to nil."""
    out = []
    for k, v in f["consts"]:
        if k in ("nil", "bool", "num", "str"):
            out.append((k, v))
        else:
            out.append(("other", None))
    return out


def code_words(blob, f):
    o = f["code_off"]
    return list(struct.unpack_from("<%dI" % f["sizecode"], blob, o))


def last_op(blob, f):
    w = code_words(blob, f)
    return w[-1] & 0xFF if w else None


def decode_check(blob, f, mult):
    """Decode function with encoder multiplier mult; return (ok, msg, ops)."""
    inv = pow(mult, -1, 256)
    w = code_words(blob, f)
    pc = 0
    ops = []
    while pc < len(w):
        op = ((w[pc] & 0xFF) * inv) & 0xFF
        if op >= 96:
            return False, "bad op %d at pc %d" % (op, pc), ops
        ops.append((pc, op))
        pc += oplen(op)
    if pc != len(w):
        return False, "overrun pc=%d sizecode=%d" % (pc, len(w)), ops
    return True, "", ops
