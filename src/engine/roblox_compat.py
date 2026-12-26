# Roblox build compatibility gate.
#
# The engine offsets are tied to one Roblox Player build. This module reads
# engine/roblox_compat.json (the single source of truth for supported client
# uploads) and blocks injection when the target process - or the current
# Roblox release - is not covered by this Haumea build.
import ctypes, ctypes.wintypes as wt, json, os, re, time
import urllib.request

ENGINE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MANIFEST = os.path.join(ENGINE, "roblox_compat.json")
LATEST_URL = "https://clientsettingscdn.roblox.com/v2/client-version/WindowsPlayer"
LATEST_TTL = 600.0
_UPLOAD_RX = re.compile(r"version-([0-9a-fA-F]{16})")
_HEX_RX = re.compile(r"^[0-9a-fA-F]{16}$")

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_k32.OpenProcess.restype = wt.HANDLE
_k32.CloseHandle.argtypes = [wt.HANDLE]
_k32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, ctypes.c_wchar_p, ctypes.POINTER(wt.DWORD)]
_k32.QueryFullProcessImageNameW.restype = wt.BOOL


def manifest_path():
    return os.environ.get("HAUMEA_ROBLOX_COMPAT") or DEFAULT_MANIFEST


def normalize_upload(value):
    """Return 'version-<16 hex>' (lowercase) for an upload string or bare hex."""
    if not value:
        return ""
    s = str(value).strip()
    m = _UPLOAD_RX.search(s)
    if m:
        return "version-" + m.group(1).lower()
    if _HEX_RX.match(s):
        return "version-" + s.lower()
    return ""


def load_manifest(path=None):
    """Read the compat manifest: {'path', 'supported', 'builds', 'updated', 'error'}."""
    p = path or manifest_path()
    out = {"path": p, "supported": [], "builds": {}, "updated": "", "error": None}
    try:
        with open(p, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as ex:
        out["error"] = "cannot read %s: %s" % (p, ex)
        return out
    items = raw.get("supported") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        out["error"] = "manifest has no 'supported' list"
        return out
    for item in items:
        if isinstance(item, str):
            item = {"client_version_upload": item}
        if not isinstance(item, dict):
            continue
        up = normalize_upload(item.get("client_version_upload") or item.get("version") or "")
        if not up or up in out["builds"]:
            continue
        out["supported"].append(up)
        out["builds"][up] = {
            "player_version": str(item.get("player_version") or ""),
            "verified": str(item.get("verified") or ""),
            "sunc": str(item.get("sunc") or ""),
        }
    if isinstance(raw, dict):
        out["updated"] = str(raw.get("updated") or "")
    if not out["supported"]:
        out["error"] = "manifest has no supported Roblox versions"
    return out


def supported_uploads(path=None):
    return load_manifest(path)["supported"]


def process_image_path(handle=None, pid=None):
    h = handle
    close = False
    if not h and pid:
        h = _k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        close = True
    if not h:
        return ""
    try:
        size = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if not _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return ""
        return buf.value
    finally:
        if close:
            _k32.CloseHandle(h)


def detect_client(handle=None, pid=None):
    """Return the 'version-<hex>' upload folder of the process image, or ''."""
    path = process_image_path(handle=handle, pid=pid)
    if not path:
        return ""
    m = _UPLOAD_RX.search(path)
    return ("version-" + m.group(1).lower()) if m else ""


def _cache_file():
    home = os.environ.get("HAUMEA_HOME")
    if home:
        root = home
    else:
        root = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Haumea")
    return os.path.join(root, "roblox_latest.json")


def latest_roblox(force=False, timeout=3.0):
    """Latest WindowsPlayer upload reported by Roblox (cached; None when offline)."""
    if os.environ.get("HAUMEA_ROBLOX_ONLINE", "1").strip().lower() in ("0", "off", "false", "no"):
        return None
    path = _cache_file()
    cached = None
    try:
        with open(path, "r", encoding="utf-8") as f:
            cached = json.load(f)
    except Exception:
        cached = None
    now = time.time()
    if not force and isinstance(cached, dict):
        try:
            if now - float(cached.get("fetched_at") or 0) < LATEST_TTL:
                up = normalize_upload(cached.get("client_version_upload"))
                if up:
                    return up
        except Exception:
            pass
    try:
        req = urllib.request.Request(LATEST_URL, headers={"User-Agent": "Haumea/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8", "replace"))
        up = normalize_upload(doc.get("clientVersionUpload"))
        if up:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"fetched_at": now, "client_version_upload": up,
                               "player_version": str(doc.get("version") or "")}, f)
                os.replace(tmp, path)
            except OSError:
                pass
            return up
    except Exception:
        pass
    if isinstance(cached, dict):
        up = normalize_upload(cached.get("client_version_upload"))
        if up:
            return up
    return None


def check_target(handle=None, pid=None, online=True):
    """Gate result for a Roblox process.

    ok is True only when the process build is listed in roblox_compat.json and,
    when the Roblox release feed is reachable, the current Roblox release is
    listed too. Fails closed when the client version cannot be detected or the
    manifest is missing.
    """
    res = {"ok": False, "status": "", "error": None, "client_version": "",
           "supported": [], "latest_roblox": None}
    man = load_manifest()
    res["supported"] = list(man["supported"])
    if not man["supported"]:
        res["status"] = "manifest_missing"
        res["error"] = ("Roblox compatibility manifest missing or invalid (%s). "
                        "Reinstall or update Haumea through the loader." % (man.get("error") or "empty"))
        return res
    cv = detect_client(handle=handle, pid=pid)
    res["client_version"] = cv
    if not cv:
        res["status"] = "version_unknown"
        res["error"] = ("cannot detect the Roblox client version of this process; injection blocked "
                        "(supported: %s)." % ", ".join(man["supported"]))
        return res
    if cv not in man["supported"]:
        res["status"] = "unsupported_client"
        res["error"] = ("Roblox %s is not supported by this Haumea build (supported: %s). "
                        "Open the Haumea Loader to update." % (cv, ", ".join(man["supported"])))
        return res
    if online:
        latest = latest_roblox()
        res["latest_roblox"] = latest
        if latest and latest not in man["supported"]:
            res["status"] = "outdated"
            res["error"] = ("Haumea is outdated: current Roblox is %s and this build supports only %s. "
                            "Open the Haumea Loader to update." % (latest, ", ".join(man["supported"])))
            return res
    res["ok"] = True
    res["status"] = "ok"
    return res
