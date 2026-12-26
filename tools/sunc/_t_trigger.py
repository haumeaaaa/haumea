"""Call ProximityPrompt::Trigger on slot 100 (prompt1) through bridge ncall."""
import struct
import sys

sys.path.insert(0, r"D:\HaumeaDev\haumea-repo\src\engine")
sys.path.insert(0, r"D:\HaumeaDev\haumea-repo\tools\sunc")
import kuiper as R
import luau_heap as H
import _br

st = _br.state()
R.set_pid(int(st["pid"]))
arr = int(st["array"])
base = R.get_base()
tv = H.read_tvalue(arr + 99 * 16)
ud = H.read_userdata_payload(tv["value"])
inst = struct.unpack_from("<Q", ud["data"])[0]
print("prompt slot100 ud=0x%x tag=0x%x inst=0x%x cls=%r name=%r" % (
    tv["value"], ud["tag"], inst, R.Inst(inst).cls, R.Inst(inst).name))
fn = base + 0x3B5C370
print("trigger fn=0x%x" % fn)
r = _br.hx("ncall", "%x %x" % (fn, inst))
print("ncall ->", r)
