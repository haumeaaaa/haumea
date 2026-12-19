# Hiiaka - Haumea Engine CLI. Compiles, signs and injects a Luau script into Roblox
# through Namaka, then reports one JSON line on stdout (exit code 0 on success).
import argparse, json, os, sys, time, traceback

ENGINE = os.path.dirname(os.path.abspath(__file__))
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
if os.path.join(ENGINE, "vendor") not in sys.path:
    sys.path.insert(0, os.path.join(ENGINE, "vendor"))

import kuiper as K
import namaka as N


def emit(result):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.stdout.write(json.dumps(result, ensure_ascii=True) + "\n")
    sys.stdout.flush()


def _is_fetch_error(msg):
    if not msg:
        return False
    s = str(msg)
    if s.startswith("LuaProtect loader"):
        return True
    for prefix in ("GET(", "POST(", "request(", "http_request(", "syn.request(", "http.request("):
        if s.startswith(prefix) and ") failed:" in s:
            return True
    return False


def main():
    ap = argparse.ArgumentParser(description="Haumea / Hiiaka engine")
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--script-file", required=True)
    ap.add_argument("--timeout", type=float, default=8.0, help="seconds to wait for the script to finish")
    ap.add_argument("--ready-timeout", type=float, default=15.0, help="seconds to wait for Roblox CoreGui objects")
    args = ap.parse_args()

    t0 = time.time()
    try:
        with open(args.script_file, "r", encoding="utf-8-sig") as f:
            source = f.read()
    except Exception as ex:
        emit(dict(ok=False, status="bad_script_file", error=str(ex)))
        return 1

    if not source.strip():
        emit(dict(ok=False, status="empty_script", error="script is empty"))
        return 1

    try:
        source, cmeta = N.preprocess_source(source)
    except Exception as ex:
        emit(dict(ok=False, status="compat_error", error="compat preprocess failed: %s" % ex,
                  elapsed=round(time.time() - t0, 3)))
        return 1
    ready_deadline = time.time() + max(0.5, args.ready_timeout)
    last_err = None
    objects = None
    while time.time() < ready_deadline:
        K.set_pid(args.pid)
        if not K.h:
            last_err = "cannot open Roblox process %d" % args.pid
            break
        try:
            objects = N.resolve_objects()
            break
        except Exception as ex:
            last_err = str(ex)
            time.sleep(0.4)
    if objects is None:
        emit(dict(ok=False, status="roblox_not_ready", error=last_err or "timeout",
                  elapsed=round(time.time() - t0, 3)))
        return 1

    _dm, _cg, modules, _pm = objects
    try:
        candidates = N.collect_candidates(modules)
    except Exception as ex:
        emit(dict(ok=False, status="executor_error", error="candidate scan failed: %s" % ex,
                  elapsed=round(time.time() - t0, 3)))
        return 1
    if not candidates:
        emit(dict(ok=False, status="no_target",
                  error="no fresh ModuleScript targets left (restart Roblox to refresh the pool)",
                  elapsed=round(time.time() - t0, 3)))
        return 1

    target = candidates[0]
    target_name = target["path"]
    res = None
    try:
        res = N.inject(args.pid, source, target["addr"], target_name=target_name,
                       wait_start=min(4.0, max(1.0, args.timeout)), wait_done=args.timeout,
                       prepared=True, compat_meta=cmeta)
    except Exception as ex:
        msg = str(ex)
        status = "compile_error" if msg.startswith("luau compile failed") else "executor_error"
        emit(dict(ok=False, status=status, error=msg, target=target_name,
                  elapsed=round(time.time() - t0, 3)))
        return 1

    restore_err = res.get("restore_pm_err") or res.get("restore_e_err")
    base = dict(target=target_name, token=res.get("token"),
                started=bool(res.get("started")), done=bool(res.get("done")),
                elapsed=round(res.get("elapsed", time.time() - t0), 3),
                pool_left=len(candidates) - (1 if res.get("started") else 0))
    if cmeta.get("fetches"):
        base["fetches"] = cmeta["fetches"]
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
            err = res.get("err_msg")
            status = "compat_error" if _is_fetch_error(err) else "script_error"
            base.update(ok=False, status=status, error=err)
            emit(base)
            return 1
        base.update(ok=True, status="ok")
        emit(base)
        return 0
    if res.get("started"):
        base.update(ok=True, status="running",
                    note="script started and is still running (yielded past timeout)")
        emit(base)
        return 0
    base.update(ok=False, status="not_started",
                error="script marker was not created (ESC/menu toggle did not execute the module)")
    emit(base)
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
