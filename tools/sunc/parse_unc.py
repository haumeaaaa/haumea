"""Parse workspace/unc/run.txt (Kawaii-sUNC captured output) into a pass/fail view."""
import os, re, sys

LA = os.environ["LOCALAPPDATA"]
UNC = os.path.join(LA, "Haumea", "workspace", "unc")
MAIN = os.path.join(UNC, "kaiddd", "main.lua")

EXTRA = [
    "checkcaller", "getcallingscript", "loadstring[complicated]", "loadstring[basic]",
    "loadstring[simple]", "debug.getinfo", "firetouchinterest", "fireclickdetector",
    "fireproximityprompt", "getconnections", "setthreadidentity", "getscriptbytecode",
    "WebSocket.connect", "getcustomasset", "getrenderproperty", "isrenderobj", "isrenderobj-2",
    "Drawing.new", "identifyexecutor", "hookfunction", "getfunctionhash", "clonefunction",
    "restorefunction", "newcclosure", "iscclosure", "islclosure", "isexecutorclosure",
]

TIME_RE = re.compile(r"^(\d+\.\d+)\s+(.*)$")


def known_names():
    names = set(EXTRA)
    try:
        src = open(MAIN, encoding="utf-8-sig").read()
        m = re.search(r"TEST_NAMES\s*=\s*\{(.*?)\}", src, re.S)
        if m:
            names.update(re.findall(r'"([^"]+)"', m.group(1)))
    except OSError:
        pass
    return names


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(UNC, "run.txt")
    raw = open(path, "rb").read()
    text = raw.decode("utf-8", "replace")
    lines = text.replace("\r\n", "\n").split("\n")
    print("file:", path, "bytes:", len(raw), "lines:", len(lines))
    print("head:", lines[0] if lines else "(empty)")
    names = known_names()
    fails = {}
    passes = set()
    summary = {}
    for ln in lines[1:]:
        m = TIME_RE.match(ln)
        if not m:
            continue
        body = m.group(2)
        for nm in sorted(names, key=len, reverse=True):
            if nm in body:
                # failure shape: "<mangled> <name>( <msg>)?"
                mm = re.match(r"^(?:[^\w\[]+\s+)?" + re.escape(nm) + r"(?:\s+(.*))?$", body)
                if mm:
                    msg = (mm.group(1) or "").strip()
                    if msg and msg.lower() not in ("true", "ok", "passed"):
                        fails.setdefault(nm, msg)
                    else:
                        passes.add(nm)
                    break
        ms = re.search(r"Passed the test with (\d+)%.*?\((\d+).*?out.*?of.*?(\d+)\)", body)
        if ms:
            summary["pct"] = ms.group(1)
            summary["passed"] = ms.group(2)
            summary["total"] = ms.group(3)
        mt = re.search(r"Total tests failed:\s*(?:\S+\s+)?(\d+)", body)
        if mt:
            summary["failed"] = mt.group(1)
    print("summary:", summary)
    print("fails(%d):" % len(fails))
    for k, v in fails.items():
        print("  %-26s %s" % (k, v[:150]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
