# Probe - readiness check used by Haumea's Dock panel to tell which Roblox
# processes have a live DataModel/CoreGui and how many injection targets remain.
import argparse, json, os, sys, time

ENGINE = os.path.dirname(os.path.abspath(__file__))
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
if os.path.join(ENGINE, "vendor") not in sys.path:
    sys.path.insert(0, os.path.join(ENGINE, "vendor"))

import kuiper as K
import namaka as N
import roblox_compat as RC


def main():
    ap = argparse.ArgumentParser(description="Haumea / Kuiper probe")
    ap.add_argument("--pid", type=int, required=True)
    args = ap.parse_args()
    K.set_pid(args.pid)
    gate = RC.check_target(handle=K.h) if K.h else None
    compat = {}
    if gate is not None:
        compat = {"supported": bool(gate["ok"]), "client_version": gate["client_version"],
                  "supported_versions": gate["supported"], "latest_roblox": gate["latest_roblox"]}
        if not gate["ok"]:
            print(json.dumps(dict(ok=False, pid=args.pid, error=gate["error"], **compat)))
            return 1
    # The LuaApp UI rebuilds Modules on place load; PlayerListManager is briefly
    # absent while that happens, so retry for a moment before calling it failed.
    deadline = time.time() + 1.5
    last_err = None
    objects = None
    while True:
        try:
            objects = N.resolve_objects()
            break
        except Exception as ex:
            last_err = ex
            if time.time() >= deadline:
                break
            time.sleep(0.15)
    if objects is None:
        print(json.dumps(dict(ok=False, pid=args.pid, error=str(last_err), **compat)))
        return 1
    dm, cg, modules, _pm = objects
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
    print(json.dumps(dict(ok=True, pid=args.pid, datamodel=dm.cls,
                          place=dm.name or "", pool_left=pool, session=session, **compat)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
