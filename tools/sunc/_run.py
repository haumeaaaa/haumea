"""Host driver: inject a Luau script into the live Roblox process through the
Haumea engine, then (optionally) wait for a workspace marker file.

usage:
  python _run.py <script.luau> [--pid N] [--timeout S] [--wait FILE] [--wait-timeout S]
"""
import argparse, os, subprocess, sys, time

LA = os.environ["LOCALAPPDATA"]
HAUMEA = os.path.join(LA, "Haumea")
ENGINE = os.path.join(HAUMEA, "app", "engine")
WS = os.path.join(HAUMEA, "workspace")
TMP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ENGINE)
sys.path.insert(0, os.path.join(ENGINE, "vendor"))


def find_pid():
    try:
        import bridge
        pid = bridge._hx_active_pid()
        if pid:
            return int(pid)
    except Exception:
        pass
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-Process RobloxPlayerBeta -ErrorAction SilentlyContinue | "
         "Sort-Object StartTime -Descending | Select-Object -First 1 -ExpandProperty Id"],
        capture_output=True, text=True, timeout=30)
    s = out.stdout.strip()
    return int(s) if s.isdigit() else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--timeout", type=float, default=20.0)
    ap.add_argument("--ready-timeout", type=float, default=90.0)
    ap.add_argument("--wait")
    ap.add_argument("--wait-timeout", type=float, default=240.0)
    ap.add_argument("--rm", action="store_true", help="delete the wait marker before injecting")
    args = ap.parse_args()

    import bridge
    ok = bridge.ensure_running()
    print("bridge:", ok, "token-file:", os.path.exists(os.path.join(HAUMEA, "bridge.token")))

    pid = args.pid or find_pid()
    if not pid:
        print("no Roblox process")
        return 2
    print("pid:", pid)

    wait_path = None
    if args.wait:
        wait_path = args.wait if os.path.isabs(args.wait) else os.path.join(WS, args.wait)
        if args.rm and os.path.exists(wait_path):
            os.remove(wait_path)

    script = args.script if os.path.isabs(args.script) else os.path.join(TMP, args.script)
    r = subprocess.run(
        [sys.executable, "hiiaka.py", "--pid", str(pid), "--script-file", script,
         "--timeout", str(args.timeout), "--ready-timeout", str(args.ready_timeout)],
        cwd=ENGINE, capture_output=True, text=True, timeout=600)
    print("rc", r.returncode)
    print(r.stdout.strip()[:2000])
    if r.stderr.strip():
        print("ERR", r.stderr.strip()[:800])

    if wait_path:
        deadline = time.time() + args.wait_timeout
        while time.time() < deadline:
            if os.path.exists(wait_path):
                break
            time.sleep(1.0)
        if os.path.exists(wait_path):
            with open(wait_path, encoding="utf-8", errors="replace") as f:
                print("marker:", f.read().strip()[:400])
        else:
            print("marker timeout:", wait_path)
            return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
