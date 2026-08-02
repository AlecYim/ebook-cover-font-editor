"""
app.py — 轻量级电子书封面/字体编辑器（本地后端）

仅依赖标准库 + Pillow。通过本机 Calibre 的 ebook-convert 完成
EPUB <-> AZW3/MOBI 的转换；封面与字体的实际修改在 EPUB 上完成。

运行：python app.py   然后浏览器打开 http://127.0.0.1:8731
前置：本机需安装 Calibre（提供 ebook-convert）与 Python。
"""

import base64
import binascii
import io
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

APP_DIR = os.path.dirname(os.path.abspath(__file__))
WORK_DIR = os.path.join(APP_DIR, "work")
sys.path.insert(0, os.path.join(APP_DIR, "lib"))

from epub_utils import EpubEditor  # noqa: E402

try:
    from PIL import Image
except ImportError:
    Image = None

PORT = int(os.environ.get("PORT", "8731"))

# 稳定性边界：单本上传上限 200MB（防 OOM），Calibre 转换超时 300s（防挂死）
MAX_UPLOAD = 200 * 1024 * 1024
CONVERT_TIMEOUT = 300

STATE = {"epub": None, "editor": None, "base": "book", "lock": threading.Lock()}


# ---------------- 工具函数 ----------------
def find_ebook_convert():
    cand = ["ebook-convert"]
    for p in [
        r"D:\Calibre\ebook-convert.exe",
        r"C:\Program Files\Calibre\ebook-convert.exe",
        r"C:\Calibre\ebook-convert.exe",
        "/d/Calibre/ebook-convert",
    ]:
        cand.append(p)
    for c in cand:
        path = shutil.which(c) or (c if os.path.exists(c) else None)
        if path:
            return path
    return None


EC = find_ebook_convert()

CONFIG_PATH = os.path.join(APP_DIR, "config.json")


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# 内置字体：id -> (相对 app 的路径, 展示名)
BUILTIN = {
    "lxgw": ("fonts/LXGWenKai-Regular.ttf", "霞鹜文楷.ttf"),
    "lxgw-lite": ("fonts/LXGWenKaiLite-Regular.ttf", "霞鹜文楷Lite.ttf"),
    "humorsans": ("fonts/Humor-Sans.otf", "Humor Sans (xkcd).otf"),
}


def resolve_ec(payload):
    """Calibre 路径优先级：请求携带 > 配置文件 > 自动探测。"""
    p = (payload or {}).get("calibrePath", "").strip()
    if p and os.path.exists(p):
        return p
    cfg = load_config()
    p = (cfg.get("calibrePath") or "").strip()
    if p and os.path.exists(p):
        return p
    return EC


def run_ebook_convert(src, dst, ec=None):
    ec = ec or EC
    if not ec:
        raise RuntimeError("未找到 ebook-convert（Calibre）。请先安装 Calibre，或在界面填写其路径。")
    cmd = [ec, src, dst]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=CONVERT_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Calibre 转换超时（>{CONVERT_TIMEOUT}s），请检查源文件或 Calibre 状态。")
    if r.returncode != 0 or not os.path.exists(dst):
        msg = (r.stderr or r.stdout or "未知错误")[-800:]
        raise RuntimeError("Calibre 转换失败：\n" + msg)
    return dst


def _font_input(slot):
    """返回 (bytes, name) 或 None。支持内置字体或上传字体。"""
    if not slot:
        return None
    if slot.get("builtin") and slot["builtin"] in BUILTIN:
        rel, name = BUILTIN[slot["builtin"]]
        p = os.path.join(APP_DIR, rel)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                return f.read(), name
    data = slot.get("data")
    if data:
        return b64dec(data), safe_name(slot.get("name", "font.ttf"))
    return None


def resize_cover(img_bytes):
    """用 Pillow 把封面缩放到 Kindle 推荐尺寸(≤1600x2560)，返回 (bytes, ext)。"""
    if Image is None:
        # 没装 Pillow 就原样返回
        return img_bytes, ".jpg"
    img = Image.open(io.BytesIO(img_bytes))
    img = img.convert("RGBA") if img.mode in ("RGBA", "LA") else img.convert("RGB")
    max_w, max_h = 1600, 2560
    w, h = img.size
    scale = min(max_w / w, max_h / h, 1.0)
    if scale < 1.0:
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    bio = io.BytesIO()
    has_alpha = img.mode == "RGBA"
    if has_alpha:
        img.save(bio, "PNG")
        ext = ".png"
    else:
        img.convert("RGB").save(bio, "JPEG", quality=90)
        ext = ".jpg"
    return bio.getvalue(), ext


def b64dec(s):
    try:
        return base64.b64decode(s)
    except (binascii.Error, ValueError):
        raise ValueError("文件解码失败（不是合法的 base64）")


def safe_name(name):
    name = os.path.basename(name or "book")
    name = name.replace("\\", "/").split("/")[-1]
    return name or "book"


def clean_work():
    """清理上一轮残留的工作文件，避免跨次污染与磁盘堆积（轻量化）。"""
    for fn in os.listdir(WORK_DIR):
        if fn in ("source.epub", "source.mobi", "source.azw3", "source.bin",
                  "current.epub", "edited.epub") or fn.startswith("source."):
            try:
                os.remove(os.path.join(WORK_DIR, fn))
            except OSError:
                pass


# ---------------- 请求处理 ----------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, filename):
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            self._serve(os.path.join(APP_DIR, "index.html"), "text/html; charset=utf-8")
        elif u.path == "/api/status":
            self._send_json({"calibre": bool(EC)})
        elif u.path == "/api/config":
            self._send_json({"calibrePath": load_config().get("calibrePath", "")})
        elif u.path == "/api/builtin":
            self._builtin_list()
        elif u.path == "/api/builtin-font":
            self._builtin_font(u.query)
        elif u.path == "/download":
            self._download(u.query)
        else:
            self._send_json({"error": "not found"}, 404)

    def _serve(self, path, ctype):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            self._send_json({"error": "资源缺失"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _download(self, query):
        qs = parse_qs(query)
        name = safe_name(qs.get("name", [""])[0])
        path = os.path.abspath(os.path.join(WORK_DIR, name))
        # 防目录穿越：必须仍在 WORK_DIR 内
        if not path.startswith(os.path.abspath(WORK_DIR) + os.sep):
            self._send_json({"error": "非法路径"}, 400)
            return
        if not os.path.isfile(path):
            self._send_json({"error": "文件不存在"}, 404)
            return
        self._send_file(path, name)

    def _builtin_list(self):
        items = []
        for fid, (rel, disp) in BUILTIN.items():
            if os.path.isfile(os.path.join(APP_DIR, rel)):
                slot = "latin" if "Humor" in rel else "cjk"
                items.append({"id": fid, "name": disp, "slot": slot})
        self._send_json({"fonts": items})

    def _builtin_font(self, query):
        qs = parse_qs(query)
        fid = safe_name(qs.get("id", [""])[0])
        if fid not in BUILTIN:
            self._send_json({"error": "非法字体 id"}, 400)
            return
        rel, name = BUILTIN[fid]
        path = os.path.join(APP_DIR, rel)
        if not os.path.isfile(path):
            self._send_json({"error": "字体文件缺失"}, 404)
            return
        self._send_file(path, name)

    def do_POST(self):
        u = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_UPLOAD:
            self._send_json({"error": f"上传过大（>{MAX_UPLOAD//1024//1024}MB），请减小文件后再试"}, 413)
            return
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json({"error": "JSON 解析失败"}, 400)
            return
        if u.path == "/api/upload":
            self._api_upload(payload)
        elif u.path == "/api/process":
            self._api_process(payload)
        else:
            self._send_json({"error": "not found"}, 404)

    def _api_upload(self, payload):
        ec = resolve_ec(payload)
        if not ec:
            self._send_json({"error": "未找到 Calibre（ebook-convert）。请安装 Calibre，或在界面填写其路径。"}, 400)
            return
        cp = (payload.get("calibrePath") or "").strip()
        if cp:
            cfg = load_config()
            cfg["calibrePath"] = cp
            save_config(cfg)
        try:
            name = safe_name(payload.get("name", "book"))
            data = b64dec(payload.get("data", ""))
        except ValueError as e:
            self._send_json({"error": str(e)}, 400)
            return
        if not data:
            self._send_json({"error": "未收到文件数据"}, 400)
            return

        clean_work()  # 先清上一轮残留，避免交叉污染
        base, ext = os.path.splitext(name)
        base = base or "book"
        # 保留原始扩展名：Calibre 靠扩展名判定输入格式，写成 .bin 会丢失格式信息
        src = os.path.join(WORK_DIR, "source" + ext)
        with open(src, "wb") as f:
            f.write(data)
        epub_path = os.path.join(WORK_DIR, "current.epub")

        try:
            if ext.lower() == ".epub":
                shutil.copyfile(src, epub_path)
            else:
                run_ebook_convert(src, epub_path, ec)
        except Exception as e:
            self._send_json({"error": f"源文件转 EPUB 失败：{e}"}, 400)
            return

        try:
            ed = EpubEditor(epub_path)
            title = ed.get_title()
            cover_bytes, cover_mime = ed.get_current_cover()
        except Exception as e:
            self._send_json({"error": f"读取 EPUB 失败：{e}"}, 400)
            return

        with STATE["lock"]:
            STATE["epub"] = epub_path
            STATE["editor"] = ed  # 缓存已解析对象，处理阶段免重复读盘+解析（更轻更快）
            STATE["base"] = base

        cover_dataurl = None
        if cover_bytes:
            cover_dataurl = "data:%s;base64,%s" % (
                cover_mime, base64.b64encode(cover_bytes).decode("ascii"))
        self._send_json({"title": title, "cover": cover_dataurl, "base": base})

    def _api_process(self, payload):
        with STATE["lock"]:
            epub_path = STATE["epub"]
            editor = STATE.get("editor")
            STATE["editor"] = None  # 用后即弃：保证每次处理都从干净原书开始，避免重复嵌入/注入
            base = STATE["base"]
        if not epub_path or not os.path.isfile(epub_path):
            self._send_json({"error": "请先上传电子书"}, 400)
            return
        output = payload.get("output", "azw3")
        if output not in ("azw3", "mobi"):
            self._send_json({"error": "output 必须是 azw3 或 mobi"}, 400)
            return

        ec = resolve_ec(payload)
        if not ec:
            self._send_json({"error": "未找到 Calibre（ebook-convert）。请安装或填写路径。"}, 400)
            return
        try:
            # 优先复用上传时已解析的对象；若已失效（如服务重启）则回退重新读盘
            ed = editor if (editor is not None) else EpubEditor(epub_path)
            if payload.get("cover"):
                cdata = b64dec(payload["cover"].get("data", ""))
                cdata, cext = resize_cover(cdata)
                ed.set_cover(cdata, cext)
            cjk = _font_input(payload.get("cjk"))
            latin = _font_input(payload.get("latin"))
            if cjk and latin:
                ed.embed_fonts(cjk[0], cjk[1], latin[0], latin[1])
            elif cjk or latin:
                self._send_json({"error": "中文字体与英文字体需同时提供（可都选内置）"}, 400)
                return
        except Exception as e:
            self._send_json({"error": f"修改 EPUB 失败：{e}"}, 400)
            return

        edited = os.path.join(WORK_DIR, "edited.epub")
        ed.save(edited)

        out_name = f"{base}_edit.{output}"
        out_path = os.path.join(WORK_DIR, out_name)
        try:
            run_ebook_convert(edited, out_path, ec)
        except Exception as e:
            self._send_json({"error": f"导出 {output} 失败：{e}"}, 400)
            return

        self._send_json({
            "ok": True,
            "download": f"/download?name={out_name}",
            "filename": out_name,
            "size": os.path.getsize(out_path),
        })


def main():
    os.makedirs(WORK_DIR, exist_ok=True)
    if not EC:
        print("[警告] 未检测到 Calibre(ebook-convert)，导出 AZW3/MOBI 将不可用。")
        print("        请安装 Calibre: https://calibre-ebook.com/")
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"电子书封面/字体编辑器已启动: http://127.0.0.1:{PORT}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    main()
