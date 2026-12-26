"""Direct bridge /hx client for Python probes (reads token + hub state from disk)."""
import json
import os
import urllib.parse
import urllib.request

LA = os.environ["LOCALAPPDATA"]
ROOT = os.path.join(LA, "Haumea")
PORT = int(os.environ.get("HAUMEA_BRIDGE_PORT", "47821"))


def token():
    with open(os.path.join(ROOT, "bridge.token"), "r", encoding="utf-8") as f:
        return f.read().strip()


def state():
    with open(os.path.join(ROOT, "hub_state.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def post_hx(text, timeout=40):
    url = "http://127.0.0.1:%d/hx?t=%s" % (PORT, urllib.parse.quote(token()))
    req = urllib.request.Request(
        url, data=text.encode("utf-8"), method="POST",
        headers={"Content-Type": "text/plain; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def hx(cmd, rest="", timeout=40):
    st = state()
    body = cmd + " " + st["gen"] + ((" " + rest) if rest else "")
    return post_hx(body, timeout=timeout)
