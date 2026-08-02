import urllib.request, json, os

UA = {"User-Agent": "Mozilla/5.0"}
os.makedirs("fonts", exist_ok=True)
TTF_MAGIC = (b"\x00\x01\x00\x00", b"true", b"OTTO", b"wOFF", b"wOF2")


def get_text(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def stream(url, path, timeout=600):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r, open(path, "wb") as f:
        total = 0
        while True:
            b = r.read(1 << 16)
            if not b:
                break
            f.write(b)
            total += len(b)
    return total


def find_asset(rel_json, suffixes):
    rel = json.loads(rel_json)
    for a in rel.get("assets", []):
        if any(a["name"].endswith(s) for s in suffixes):
            return a
    return None


def is_font(path):
    with open(path, "rb") as f:
        return f.read(4) in TTF_MAGIC


print("start", flush=True)

# ---- 霞鹜文楷 (LXGW WenKai) ----
targets = [
    ("https://api.github.com/repos/lxgw/LxgwWenKai/releases/latest", ["LXGWWenKai-Regular.ttf"], "fonts/LXGWenKai-Regular.ttf"),
    ("https://api.github.com/repos/lxgw/LxgwWenKai-Lite/releases/latest", ["LXGWenKaiLite-Regular.ttf"], "fonts/LXGWenKaiLite-Regular.ttf"),
]
saved_cjk = None
for api, suffixes, out in targets:
    try:
        a = find_asset(get_text(api), suffixes)
        if not a:
            print("skip (no asset):", api, flush=True)
            continue
        print("downloading", a["name"], "size", a.get("size"), flush=True)
        n = stream(a["browser_download_url"], out)
        if is_font(out):
            print("CJK saved:", out, "bytes:", n, flush=True)
            saved_cjk = out
            break
        else:
            print("CJK: not a valid font, removing", flush=True)
            os.remove(out)
    except Exception as e:
        print("CJK err for", api, "->", repr(e)[:200], flush=True)
if not saved_cjk:
    print("CJK: FAILED to download", flush=True)

# ---- Humor Sans ----
cands = [
    "https://raw.githubusercontent.com/shadowfacts/Humor-Sans/master/Humor-Sans.ttf",
    "https://github.com/shadowfacts/Humor-Sans/raw/master/Humor-Sans.ttf",
    "https://raw.githubusercontent.com/ArdeliaKat/Humor-Sans/main/Humor-Sans.ttf",
]
ok = False
for u in cands:
    try:
        n = stream(u, "fonts/Humor-Sans.ttf")
        if is_font("fonts/Humor-Sans.ttf"):
            print("Humor Sans saved from", u, "bytes:", n, flush=True)
            ok = True
            break
        else:
            print("Humor Sans: not a font @", u, flush=True)
            os.remove("fonts/Humor-Sans.ttf")
    except Exception as e:
        print("Humor Sans candidate failed:", u, repr(e)[:120], flush=True)
if not ok:
    print("Humor Sans: FAILED", flush=True)

print("done", flush=True)
