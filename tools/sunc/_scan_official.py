import re
p = r"D:\HaumeaDev\haumea-repo\tools\sunc\_official_sunc_src.lua"
b = open(p, 'r', encoding='utf-8', errors='replace').read()
print("len", len(b))
for pat in [r"link_textbox", r"sunc\.io", r"https?://[^\"'\s)]+", r"result", r"Result", r"webhook", r"request\("]:
    ms = list(re.finditer(pat, b))
    print("PAT", pat, len(ms))
    for m in ms[:12]:
        s = max(0, m.start() - 100)
        print("   ", repr(b[s:m.end() + 200]))
