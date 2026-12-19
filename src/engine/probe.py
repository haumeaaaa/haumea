# Probe - readiness check used by Haumea's Dock panel to tell which Roblox
# processes have a live DataModel/CoreGui and how many injection targets remain.
import argparse, json, os, sys

ENGINE = os.path.dirname(os.path.abspath(__file__))
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
if os.path.join(ENGINE, "vendor") not in sys.path:
    sys.path.insert(0, os.path.join(ENGINE, "vendor"))

import kuiper as K
import namaka as N


def main():
    ap = argparse.ArgumentParser(description="Haumea / Kuiper probe")
    ap.add_argument("--pid", type=int, required=True)
    args = ap.parse_args()
    K.set_pid(args.pid)
    try:
        dm, cg, modules, _pm = N.resolve_objects()
    except Exception as ex:
        print(json.dumps({"ok": False, "pid": args.pid, "error": str(ex)}))
        return 1
    pool = None
    try:
        pool = len(N.collect_candidates(modules))
    except Exception:
        pass
    session = None
    try:
        session = cg.find("__HAUMEA_SESSION") is not None
    except Exception:
        pass
    print(json.dumps({"ok": True, "pid": args.pid, "datamodel": dm.cls,
                      "place": dm.name or "", "pool_left": pool, "session": session}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
