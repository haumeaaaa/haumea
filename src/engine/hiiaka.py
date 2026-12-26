# Hiiaka - Haumea Engine CLI. Compiles, signs and injects a Luau script into Roblox
# through Namaka, then reports one JSON line on stdout (exit code 0 on success).
#
# Three modes:
#   (default)              preprocess + compile + inject in one call (legacy path)
#   --prepare              preprocess + compile + sign only; writes an artifact file
#   --inject-artifact PATH inject an artifact produced by --prepare (no host work)
import argparse, base64, json, os, random, sys, time, traceback

ENGINE = os.path.dirname(os.path.abspath(__file__))
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
if os.path.join(ENGINE, "vendor") not in sys.path:
    sys.path.insert(0, os.path.join(ENGINE, "vendor"))

import kuiper as K
import namaka as N
import roblox_compat as RC


def _gate_payload(gate, elapsed):
    return dict(ok=False, status="roblox_unsupported", error=gate["error"],
                client_version=gate["client_version"], supported_versions=gate["supported"],
                latest_roblox=gate["latest_roblox"], elapsed=round(elapsed, 3))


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


def _write_artifact(path, token, container):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"token": token, "container": base64.b64encode(container).decode("ascii"),
                   "container_len": len(container)}, f)
    os.replace(tmp, path)


def _load_artifact(path):
    with open(path, "r", encoding="utf-8") as f:
        art = json.load(f)
    if not isinstance(art, dict) or not art.get("token") or not art.get("container"):
        raise ValueError("invalid artifact file")
    return str(art["token"]), base64.b64decode(art["container"])


def _prepare(args, source, t0):
    try:
        source, cmeta = N.preprocess_source(source)
    except Exception as ex:
        emit(dict(ok=False, status="compat_error", error="compat preprocess failed: %s" % ex,
                  elapsed=round(time.time() - t0, 3)))
        return 1
    token = "%06d" % random.randint(0, 999999)
    try:
        wrapped = N.wrap_source(source, token, compat_meta=cmeta)
        container, _enc = N.build_container(wrapped)
    except Exception as ex:
        msg = str(ex)
        status = "compile_error" if msg.startswith("luau compile failed") else "executor_error"
        emit(dict(ok=False, status=status, error=msg, elapsed=round(time.time() - t0, 3)))
        return 1
    out_path = args.artifact_out
    if not out_path:
        out_path = os.path.join(os.environ.get("TEMP") or ".", "haumea_artifact_%d_%d.json" % (os.getpid(), int(time.time() * 1000)))
    try:
        _write_artifact(out_path, token, container)
    except Exception as ex:
        emit(dict(ok=False, status="artifact_error", error="cannot write artifact: %s" % ex,
                  elapsed=round(time.time() - t0, 3)))
        return 1
    res = dict(ok=True, status="prepared", artifact=out_path, token=token,
               container_len=len(container), elapsed=round(time.time() - t0, 3))
    if cmeta.get("fetches"):
        res["fetches"] = cmeta["fetches"]
    emit(res)
    return 0


def _prepare_gate(args, t0):
    """Host-side --prepare only runs for a supported Roblox build (no injection here)."""
    if not args.pid:
        return True
    K.set_pid(args.pid)
    if not K.h:
        return True
    gate = RC.check_target(handle=K.h)
    if gate["ok"]:
        return True
    emit(_gate_payload(gate, time.time() - t0))
    return False


def _resolve_target(args, t0, ready_timeout=15.0):
    ready_deadline = time.time() + max(0.5, ready_timeout)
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
                emit(_gate_payload(gate, time.time() - t0))
                return None, None
        try:
            objects = N.resolve_objects()
            break
        except Exception as ex:
            last_err = str(ex)
            time.sleep(0.4)
    if objects is None:
        emit(dict(ok=False, status="roblox_not_ready", error=last_err or "timeout",
                  elapsed=round(time.time() - t0, 3)))
        return None, None
    _dm, _cg, modules, _pm = objects
    try:
        candidates = N.collect_candidates(modules)
    except Exception as ex:
        emit(dict(ok=False, status="executor_error", error="candidate scan failed: %s" % ex,
                  elapsed=round(time.time() - t0, 3)))
        return None, None
    if not candidates:
        emit(dict(ok=False, status="no_target",
                  error="no fresh ModuleScript targets left (restart Roblox to refresh the pool)",
                  elapsed=round(time.time() - t0, 3)))
        return None, None
    return candidates[0], candidates


def _finish(args, t0, res, cmeta):
    restore_err = res.get("restore_pm_err") or res.get("restore_e_err")
    base = dict(target=res.get("target"), token=res.get("token"),
                started=bool(res.get("started")), done=bool(res.get("done")),
                elapsed=round(res.get("elapsed", time.time() - t0), 3),
                pool_left=res.get("_pool_left"))
    if cmeta and cmeta.get("fetches"):
        base["fetches"] = cmeta["fetches"]
    for key in ("window_was_hidden", "window_hidden", "window_restored", "retried", "menu_ok", "menu_closed",
                "menu_trace", "start_latency", "done_latency", "close_err", "window_err", "loadmodule"):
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


def _inject(args, t0, cmeta, token=None, prewrapped=False, container=None, source=None):
    target, candidates = _resolve_target(args, t0, args.ready_timeout)
    if target is None:
        return 1
    target_name = target["path"]
    try:
        res = N.inject(args.pid, source, target["addr"], target_name=target_name, token=token,
                       wait_start=min(4.0, max(1.0, args.timeout)), wait_done=args.timeout,
                       prepared=(source is not None and not prewrapped), compat_meta=cmeta,
                       prewrapped=prewrapped, container=container)
    except Exception as ex:
        msg = str(ex)
        status = "compile_error" if msg.startswith("luau compile failed") else "executor_error"
        emit(dict(ok=False, status=status, error=msg, target=target_name, token=token,
                  elapsed=round(time.time() - t0, 3)))
        return 1
    res["target"] = target_name
    res["_pool_left"] = len(candidates) - (1 if res.get("started") else 0)
    if token:
        res["token"] = token
    return _finish(args, t0, res, cmeta)


def main():
    ap = argparse.ArgumentParser(description="Haumea / Hiiaka engine")
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--script-file")
    ap.add_argument("--timeout", type=float, default=8.0, help="seconds to wait for the script to finish")
    ap.add_argument("--ready-timeout", type=float, default=15.0, help="seconds to wait for Roblox CoreGui objects")
    ap.add_argument("--prepare", action="store_true", help="preprocess + compile only, write an artifact file")
    ap.add_argument("--artifact-out", help="path for the artifact written by --prepare")
    ap.add_argument("--inject-artifact", help="inject an artifact produced by --prepare")
    args = ap.parse_args()

    t0 = time.time()

    if args.inject_artifact:
        if not args.pid:
            emit(dict(ok=False, status="bad_args", error="--inject-artifact requires --pid"))
            return 1
        try:
            token, container = _load_artifact(args.inject_artifact)
        except Exception as ex:
            emit(dict(ok=False, status="bad_artifact", error=str(ex)))
            return 1
        return _inject(args, t0, None, token=token, container=container)

    if not args.script_file:
        emit(dict(ok=False, status="bad_args", error="--script-file is required"))
        return 1
    try:
        with open(args.script_file, "r", encoding="utf-8-sig") as f:
            source = f.read()
    except Exception as ex:
        emit(dict(ok=False, status="bad_script_file", error=str(ex)))
        return 1

    if not source.strip():
        emit(dict(ok=False, status="empty_script", error="script is empty"))
        return 1

    if args.prepare:
        if not _prepare_gate(args, t0):
            return 1
        return _prepare(args, source, t0)

    try:
        source, cmeta = N.preprocess_source(source)
    except Exception as ex:
        emit(dict(ok=False, status="compat_error", error="compat preprocess failed: %s" % ex,
                  elapsed=round(time.time() - t0, 3)))
        return 1
    if not args.pid:
        emit(dict(ok=False, status="bad_args", error="--pid is required"))
        return 1
    return _inject(args, t0, cmeta, source=source)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
