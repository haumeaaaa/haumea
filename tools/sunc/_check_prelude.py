import os, sys
LA = os.environ["LOCALAPPDATA"]
ENGINE = os.path.join(LA, "Haumea", "app", "engine")
sys.path.insert(0, ENGINE)
sys.path.insert(0, os.path.join(ENGINE, "vendor"))
import namaka as N

src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "haumea_daemon.luau"), encoding="utf-8").read()
source, cmeta = N.preprocess_source(src)
wrapped = N.wrap_source(source, "tok", compat_meta=cmeta)
container, _enc = N.build_container(wrapped)
print("wrap ok", len(wrapped), "container", len(container))
