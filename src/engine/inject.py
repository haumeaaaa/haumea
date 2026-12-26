# Inject - injects Haumea's session bootstrap into Roblox without running any
# user script, so the workspace can unlock Execute for that process.
import argparse, json, os, sys, time, traceback

ENGINE = os.path.dirname(os.path.abspath(__file__))
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
if os.path.join(ENGINE, "vendor") not in sys.path:
    sys.path.insert(0, os.path.join(ENGINE, "vendor"))

import kuiper as K
import namaka as N
import roblox_compat as RC

BOOTSTRAP_SOURCE = (
    'local __cg = game:GetService("CoreGui")\n'
    'if not __cg:FindFirstChild("__HAUMEA_SESSION") then\n'
    '  local __f = Instance.new("Folder")\n'
    '  __f.Name = "__HAUMEA_SESSION"\n'
    '  __f.Parent = __cg\n'
    'end\n'
)


def emit(result):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.stdout.write(json.dumps(result, ensure_ascii=True) + "\n")
    sys.stdout.flush()


def main():
    ap = argparse.ArgumentParser(description="Haumea / Namaka Inject")
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--timeout", type=float, default=8.0, help="seconds to wait for the bootstrap module to finish")
    ap.add_argument("--ready-timeout", type=float, default=12.0, help="seconds to wait for Roblox CoreGui objects")
    args = ap.parse_args()

    t0 = time.time()
    ready_deadline = time.time() + max(0.5, args.ready_timeout)
    last_err = None
    objects = None
    gate_checked = False
    while time.time() < ready_deadline:
        K.set_pid(args.pid)
        if not K.h:
            last_err = "cannot open Roblox process %d" % args.pid
            break
        if not gate_checked:
            gate_checked = True
            gate = RC.check_target(handle=K.h)
            if not gate["ok"]:
                emit(dict(ok=False, status="roblox_unsupported", pid=args.pid, error=gate["error"],
                          client_version=gate["client_version"], supported_versions=gate["supported"],
                          latest_roblox=gate["latest_roblox"], elapsed=round(time.time() - t0, 3)))
                return 1
        try:
            objects = N.resolve_objects()
            break
        except Exception as ex:
            last_err = str(ex)
            time.sleep(0.4)
    if objects is None:
        status = "attach_failed" if last_err and last_err.startswith("cannot open Roblox process") else "roblox_not_ready"
        emit(dict(ok=False, status=status, pid=args.pid, error=last_err or "timeout",
                  elapsed=round(time.time() - t0, 3)))
        return 1

    dm, _cg, modules, _pm = objects
    try:
        candidates = N.collect_candidates(modules)
    except Exception as ex:
        emit(dict(ok=False, status="executor_error", pid=args.pid, error="candidate scan failed: %s" % ex,
                  elapsed=round(time.time() - t0, 3)))
        return 1
    if not candidates:
        emit(dict(ok=False, status="no_target", pid=args.pid,
                  error="no fresh ModuleScript targets left (restart Roblox to refresh the pool)",
                  elapsed=round(time.time() - t0, 3)))
        return 1

    target = candidates[0]
    target_name = target["path"]
    place = ""
    try:
        place = dm.name or ""
    except Exception:
        pass

    res = None
    try:
        res = N.inject(args.pid, BOOTSTRAP_SOURCE, target["addr"], target_name=target_name,
                       wait_start=min(4.0, max(1.0, args.timeout)), wait_done=args.timeout,
                       prepared=False, done_grace=max(1.0, args.timeout))
    except Exception as ex:
        msg = str(ex)
        status = "compile_error" if msg.startswith("luau compile failed") else "executor_error"
        emit(dict(ok=False, status=status, pid=args.pid, error=msg, target=target_name, place=place,
                  elapsed=round(time.time() - t0, 3)))
        return 1

    restore_err = res.get("restore_pm_err") or res.get("restore_e_err")
    base = dict(pid=args.pid, target=target_name, token=res.get("token"),
                started=bool(res.get("started")), done=bool(res.get("done")),
                elapsed=round(res.get("elapsed", time.time() - t0), 3),
                place=place,
                pool_left=len(candidates) - (1 if res.get("started") else 0))
    for key in ("window_was_hidden", "window_hidden", "window_restored", "retried", "menu_ok", "menu_closed",
                "start_latency", "done_latency", "close_err", "window_err", "loadmodule"):
        if key in res:
            base[key] = res[key]
    if restore_err:
        base.update(ok=False, status="restore_failed", error=restore_err)
        emit(base)
        return 1
    if res.get("done"):
        if res.get("err_msg"):
            base.update(ok=False, status="script_error", error=res.get("err_msg"))
            emit(base)
            return 1
        base.update(ok=True, status="injected")
        emit(base)
        return 0
    if res.get("started"):
        base.update(ok=False, status="timeout", error="injection started but did not finish in time")
        emit(base)
        return 1
    base.update(ok=False, status="not_started",
                error="injection marker was not created (ESC/menu toggle did not execute the module)")
    emit(base)
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
