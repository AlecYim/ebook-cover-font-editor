"""download_lite.py — 下载霞鹜文楷 Lite（轻量版，约 3.7MB）作为内置中文默认字体。"""
import json, os, urllib.request

UA = {"User-Agent": "Mozilla/5.0"}
TTF = (b"\x00\x01\x00\x00", b"true", b"OTTO", b"wOFF", b"wOF2")
BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
os.makedirs(BASE, exist_ok=True)
out = os.path.join(BASE, "LXGWenKaiLite-Regular.ttf")

api = "https://api.github.com/repos/lxgw/LxgwWenKai-Lite/releases/latest"
req = urllib.request.Request(api, headers=UA)
rel = json.loads(urllib.request.urlopen(req, timeout=60).read())
asset = None
for a in rel.get("assets", []):
    if a["name"].endswith("Regular.ttf"):
        asset = a
        break
if not asset:
    print("NO_ASSET")
else:
    print("asset:", asset["name"], "size:", asset.get("size"))
    with urllib.request.urlopen(urllib.request.Request(asset["browser_download_url"], headers=UA), timeout=120) as r:
        data = r.read()
    if data[:4] in TTF:
        with open(out, "wb") as f:
            f.write(data)
        print("OK bytes", len(data), "magic", data[:4])
    else:
        print("NOT_FONT", data[:20])
