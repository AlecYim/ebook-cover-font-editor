"""self_test.py — 铁面技术评审委员会 自测脚本
覆盖：单元(两个已修 bug) + HTTP 集成(EPUB/MOBI 双路径 + 内置字体)。
"""
import base64, io, json, os, sys, urllib.request, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "lib"))
from epub_utils import EpubEditor

APP = "http://127.0.0.1:8731"
W = os.path.join(os.path.dirname(__file__), "work")
os.makedirs(W, exist_ok=True)
results = []

def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" :: {detail}" if detail else ""))

def make_sample(path, cover_props=None):
    """构造最小 EPUB（含真实 JPEG 封面，保证 Calibre 双向转换可通过）。"""
    from xml.etree import ElementTree as ET
    from PIL import Image
    c = ET.Element("container", attrib={"version": "1.0",
        "xmlns": "urn:oasis:names:tc:opendocument:xmlns:container"})
    r = ET.SubElement(c, "rootfiles")
    rf = ET.SubElement(r, "rootfile", attrib={"full-path": "OEBPS/content.opf",
        "media-type": "application/octet-stream"})
    container = ET.tostring(c, encoding="utf-8", xml_declaration=True)
    opf = ('<?xml version="1.0"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bk">\n'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        '<dc:title>测试书</dc:title><dc:identifier id="bk">id1</dc:identifier>\n'
        '<meta name="cover" content="cv"/>\n'
        '</metadata>\n<manifest>\n'
        '<item id="cv" href="cover.jpg" media-type="image/jpeg"'
        + (f' properties="{cover_props}"' if cover_props else ' properties="cover-image"') + '/>\n'
        '<item id="t1" href="chap1.xhtml" media-type="application/xhtml+xml"/>\n'
        '</manifest>\n<spine><itemref idref="t1"/></spine>\n</package>\n')
    chap = ('<?xml version="1.0"?>\n<html xmlns="http://www.w3.org/1999/xhtml"><head>'
            '<title>C1</title></head><body><p>正文测试 text</p></body></html>')
    buf = io.BytesIO()
    Image.new("RGB", (120, 180), (180, 40, 40)).save(buf, "JPEG")
    cov = buf.getvalue()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/chap1.xhtml", chap)
        z.writestr("OEBPS/cover.jpg", cov)

# ---------- 单测 1: set_cover 幂等（不重复插入 spine）----------
make_sample(os.path.join(W, "s1.epub"))
ed = EpubEditor(os.path.join(W, "s1.epub"))
ed.set_cover(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, ".png")
ed.set_cover(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, ".png")  # 第二次调用
ed.save(os.path.join(W, "s1_out.epub"))
ed2 = EpubEditor(os.path.join(W, "s1_out.epub"))
page_refs = [r.get("idref") for r in ed2._spine().findall("{http://www.idpf.org/2007/opf}itemref")
             if r.get("idref", "").startswith("coverpage")]
check("set_cover 重复调用不产生重复 spine 条目", len(page_refs) == 1, f"coverpage引用数={len(page_refs)}")

# ---------- 单测 2: cover-image 带额外 properties 仍能被识别 ----------
make_sample(os.path.join(W, "s2.epub"), cover_props="cover-image page-spread-left")
ed3 = EpubEditor(os.path.join(W, "s2.epub"))
data, mime = ed3.get_current_cover()
check("cover-image 带 page-spread-left 等附加属性时仍能取到封面", data is not None,
      f"mime={mime}")

# ---------- 集成: EPUB 上传 -> 处理 -> 下载 ----------
def post(p, obj):
    req = urllib.request.Request(APP + p, data=json.dumps(obj).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req).read())

def b64f(p):
    with open(p, "rb") as f:
        return base64.b64encode(f.read()).decode()

make_sample(os.path.join(W, "web.epub"))
r = post("/api/upload", {"name": "web.epub", "data": b64f(os.path.join(W, "web.epub"))})
check("HTTP 上传 EPUB 成功并返回书名", r.get("title") == "测试书", str(r)[:80])
r2 = post("/api/process", {"output": "azw3", "cjk": {"builtin": "lxgw"}, "latin": {"builtin": "humorsans"}})
ok_dl = False
if r2.get("ok"):
    data = urllib.request.urlopen(APP + r2["download"]).read()
    ok_dl = len(data) > 1000 and r2.get("filename", "").endswith(".azw3")
check("EPUB->AZW3 导出且可下载", ok_dl, f"filename={r2.get('filename')} size={r2.get('size')}")

# ---------- 回归: 同一本书连续处理两次不应产生重复字体/封面条目 ----------
import zipfile as _zf
r2b = post("/api/process", {"output": "azw3", "cjk": {"builtin": "lxgw"}, "latin": {"builtin": "humorsans"}})
dup_ok = False
if r2b.get("ok"):
    with _zf.ZipFile(os.path.join(W, "edited.epub")) as z:
        names = z.namelist()
    cjk_items = [n for n in names if "embed_cjk" in n]
    cover_pages = [n for n in names if n.endswith("cover_page.xhtml")]
    # 本次仅嵌字体未设封面：embed_cjk 必须恰好 1 个（不重复）；封面页本就不应出现
    dup_ok = (len(cjk_items) == 1) and (len(cover_pages) == 0)
check("连续处理两次不重复嵌入字体（缓存用后即弃）", dup_ok,
      f"embed_cjk={len(cjk_items)} cover_page={len(cover_pages)}")

# ---------- 集成: MOBI 上传路径（校验 Calibre 输入转换）----------
# 先用 Calibre 把样例转成 MOBI，作为上传源，验证 upload 阶段的转换链路
ec = None
for c in [r"D:\Calibre\ebook-convert.exe", r"C:\Program Files\Calibre\ebook-convert.exe", "/d/Calibre/ebook-convert"]:
    if os.path.exists(c):
        ec = c; break
if not ec:
    import shutil; ec = shutil.which("ebook-convert")
mobipath = os.path.join(W, "web.mobi")
if ec:
    import subprocess
    subprocess.run([ec, os.path.join(W, "web.epub"), mobipath], capture_output=True, text=True)
r3 = post("/api/upload", {"name": "web.mobi", "data": b64f(mobipath)})
check("HTTP 上传 MOBI(经 Calibre 转 EPUB)成功", r3.get("title") == "测试书", str(r3)[:80])
r4 = post("/api/process", {"output": "mobi", "cjk": {"builtin": "lxgw"}, "latin": {"builtin": "humorsans"}})
ok_mobi = bool(r4.get("ok")) and r4.get("filename", "").endswith(".mobi")
check("MOBI->MOBI 导出成功", ok_mobi, f"{r4.get('filename')} size={r4.get('size')}")

# ---------- 汇总 ----------
print("\n==== 自测汇总 ====")
passed = sum(1 for _, c, _ in results if c)
print(f"PASS {passed}/{len(results)}")
sys.exit(0 if passed == len(results) else 1)
