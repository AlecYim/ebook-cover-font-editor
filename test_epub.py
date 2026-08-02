"""test_epub.py — 验证 epub_utils 的封面注入与双字体嵌入，并走一遍 Calibre 导出。"""
import io, os, sys, zipfile, shutil, subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "lib"))
from xml.etree import ElementTree as ET
from epub_utils import EpubEditor

WORK = os.path.join(os.path.dirname(__file__), "work")
os.makedirs(WORK, exist_ok=True)

# ---- 1) 造一个最小 EPUB ----
OPF = '''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bk">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>测试书</dc:title>
    <dc:identifier id="bk">urn:test</dc:identifier>
  </metadata>
  <manifest>
    <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="c1"/></spine>
</package>'''
CHAP = '''<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>一</title></head>
<body><h1>第一章</h1><p>这是中文 English 混排测试。</p></body></html>'''
CONTAINER = '''<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>'''
sample = os.path.join(WORK, "sample.epub")
with zipfile.ZipFile(sample, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
    z.writestr("META-INF/container.xml", CONTAINER)
    z.writestr("OEBPS/content.opub_bak", "")  # placeholder to avoid empty dir issues
    z.writestr("OEBPS/content.opf", OPF)
    z.writestr("OEBPS/chapter1.xhtml", CHAP)

# ---- 2) 生成封面图（PNG）与字体文件 ----
from PIL import Image
img = Image.new("RGB", (800, 1200), (30, 120, 120))
bio = io.BytesIO(); img.save(bio, "PNG"); cover_bytes = bio.getvalue()

def get_font(path_candidates, fallback_name):
    for p in path_candidates:
        if os.path.exists(p):
            with open(p, "rb") as f: return f.read(), os.path.basename(p)
    return b"DUMMYFONT", fallback_name

cjk_bytes, cjk_name = get_font(
    [r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simsun.ttc"],
    "cjk.ttf")
latin_bytes, latin_name = get_font(
    [r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\times.ttf"], "latin.ttf")

# ---- 3) 注入封面部 + 双字体 ----
ed = EpubEditor(sample)
print("原标题:", ed.get_title())
cid = ed.set_cover(cover_bytes, ".png")
print("封面 item id:", cid)
ed.embed_fonts(cjk_bytes, cjk_name, latin_bytes, latin_name)
edited = os.path.join(WORK, "edited.epub")
ed.save(edited)
print("已保存 edited.epub")

# ---- 4) 重新读取校验 ----
ed2 = EpubEditor(edited)
root = ed2.opf_root
ns = "{http://www.idpf.org/2007/opf}"
# 校验 cover meta
cover_meta = [m for m in root.iter(ns+"meta") if m.get("name")=="cover"]
print("OPF cover meta:", cover_meta[0].get("content") if cover_meta else "缺失!")
# 校验 spine 第一项
spine = root.find(ns+"spine")
first = spine.findall(ns+"itemref")[0]
print("spine 首项 idref:", first.get("idref"))
# 校验字体 css 已链接到 chapter1
chap = ed2.files["OEBPS/chapter1.xhtml"].decode("utf-8")
print("chapter1 含 fonts_embed.css 链接:", "fonts_embed.css" in chap)
css = ed2.files.get("OEBPS/fonts_embed.css", b"").decode("utf-8")
print("CSS 含 @font-face EmbedCJK:", "@font-face" in css and "EmbedCJK" in css)
print("CSS 含 EmbedLatin:", "EmbedLatin" in css)
print("CSS 含 unicode-range(中文区间):", "U+4E00-9FFF" in css)
print("CSS 字体作用于正文(p):", "p,li,blockquote" in css)
print("cover 文件存在:", "OEBPS/cover_new.png" in ed2.files)
print("cover 页存在:", "OEBPS/cover_page.xhtml" in ed2.files)
print("中文字体已嵌入:", any(k.endswith("embed_cjk") for k in ed2.files))
print("英文字体已嵌入:", any(k.endswith("embed_latin") for k in ed2.files))

# ---- 5) 走 Calibre 导出 AZW3 ----
ec = shutil.which("ebook-convert") or "/d/Calibre/ebook-convert"
out = os.path.join(WORK, "测试书_edit.azw3")
r = subprocess.run([ec, edited, out], capture_output=True, text=True)
print("\n=== Calibre 转换返回码:", r.returncode, "===")
print("输出文件存在:", os.path.exists(out), "大小:", os.path.getsize(out) if os.path.exists(out) else 0)
if r.returncode != 0:
    print("STDERR:", (r.stderr or "")[-600:])
