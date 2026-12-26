"""Send a command to the in-game Haumea daemon through workspace/daemon/ and wait
for the result.

usage:
  python hcmd.py <cmd.luau> [timeout_s] [--wait-file relpath] [--no-wait]
"""
import os, sys, time

LA = os.environ["LOCALAPPDATA"]
WS = os.path.join(LA, "Haumea", "workspace")
D = os.path.join(WS, "daemon")
TMP = os.path.dirname(os.path.abspath(__file__))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opts = [a for a in sys.argv[1:] if a.startswith("--")]
    cmd = args[0]
    timeout = float(args[1]) if len(args) > 1 else 30.0
    path = cmd if os.path.isabs(cmd) else os.path.join(TMP, cmd)
    with open(path, "r", encoding="utf-8-sig") as f:
        src = f.read()
    seq = "%.6f" % time.time()
    os.makedirs(D, exist_ok=True)
    with open(os.path.join(D, "cmd.luau"), "w", encoding="utf-8") as f:
        f.write(src)
    with open(os.path.join(D, "seq.txt"), "w", encoding="utf-8") as f:
        f.write(seq)
    if "--no-wait" in opts:
        print("sent", seq)
        return 0
    deadline = time.time() + timeout
    out = ""
    while time.time() < deadline:
        try:
            with open(os.path.join(D, "out.txt"), "r", encoding="utf-8", errors="replace") as f:
                out = f.read()
        except OSError:
            out = ""
        first = out.split("\n", 1)[0] if out else ""
        if first == seq:
            rest = out.split("\n", 1)[1] if "\n" in out else ""
            if rest.strip() and rest.strip() != "RUNNING":
                print("seq", seq, "->", rest.strip()[:2000])
                return 0 if rest.startswith("OK") else 1
        time.sleep(0.15)
    print("TIMEOUT seq", seq, "last:", out[:400].replace("\n", " | "))
    return 2


if __name__ == "__main__":
    sys.exit(main())
