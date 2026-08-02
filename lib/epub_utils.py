"""
epub_utils.py — 轻量级 EPUB 封面注入与双字体嵌入工具库

仅依赖标准库 + Pillow(可选，用于封面缩放)。
设计目标：
  - set_cover(): 注入/替换封面图，更新 OPF cover 元数据，确保存在封面页(xhtml)。
  - embed_fonts(): 嵌入中/英两个字体，用 @font-face + unicode-range 自动分流，仅作用于正文。
"""

import io
import os
import posixpath
import re
import zipfile
from xml.etree import ElementTree as ET

OPF_NS = "http://www.idpf.org/2007/opf"
DC_NS = "http://purl.org/dc/elements/1.1/"
XHTML_NS = "http://www.w3.org/1999/xhtml"

ET.register_namespace("", OPF_NS)
ET.register_namespace("dc", DC_NS)


def _q(ns, tag):
    return f"{{{ns}}}{tag}"


# unicode-range 分流：中文用中文字体，英文/拉丁用外文字体
CJK_RANGE = (
    "U+3000-303F, U+3040-309F, U+30A0-30FF, U+3400-4DBF, U+4E00-9FFF, "
    "U+F900-FAFF, U+FF00-FFEF, U+2E80-2EFF, U+2F00-2FDF, U+2FF0-2FFF, "
    "U+20000-2A6DF, U+2A700-2B73F, U+2B740-2B81F, U+2B820-2CEAF, U+2F800-2FA1F, U+FE30-FE4F"
)
LATIN_RANGE = (
    "U+0000-00FF, U+0100-017F, U+0180-024F, U+0250-02AF, U+1E00-1EFF, "
    "U+2000-206F, U+2070-209F, U+20A0-20CF, U+2100-214F, U+2150-218F, "
    "U+2190-21FF, U+2200-22FF, U+2300-23FF, U+2400-243F, U+2440-245F, "
    "U+2460-24FF, U+2500-257F, U+2580-259F, U+25A0-25FF, U+2600-26FF, "
    "U+2700-27BF, U+27C0-27EF, U+27F0-27FF, U+2800-28FF, U+2900-297F, "
    "U+2980-29FF, U+2A00-2AFF, U+2B00-2BFF, U+2C00-2C5F, U+2C60-2C7F, "
    "U+2C80-2CFF, U+2D00-2D2F, U+2D30-2D7F, U+2D80-2DFF, U+2E00-2E7F"
)

MEDIA_IMG = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
}
MEDIA_FONT = {
    ".ttf": "font/ttf", ".otf": "font/otf",
    ".woff": "font/woff", ".woff2": "font/woff2",
}
FONT_FORMAT = {
    ".ttf": "truetype", ".otf": "opentype",
    ".woff": "woff", ".woff2": "woff2",
}


class EpubEditor:
    def __init__(self, epub_path):
        self.files = {}
        with zipfile.ZipFile(epub_path) as z:
            for n in z.namelist():
                if n.endswith("/"):
                    continue
                self.files[n] = z.read(n)
        self.opf_path = self._find_opf()
        self.opf_root = ET.fromstring(self.files[self.opf_path])
        self.opf_dir = posixpath.dirname(self.opf_path)
        if self.opf_dir == "":
            self.opf_dir = "."

    # ---------- low level ----------
    def _find_opf(self):
        data = self.files.get("META-INF/container.xml")
        if data is None:
            raise ValueError("不是合法的 EPUB：缺少 META-INF/container.xml")
        root = ET.fromstring(data)
        for el in root.iter():
            if el.tag.split("}")[-1] == "rootfile":
                fp = el.get("full-path")
                if fp:
                    return fp
        raise ValueError("container.xml 未指向 OPF 文件")

    def _manifest(self):
        return self.opf_root.find(_q(OPF_NS, "manifest"))

    def _metadata(self):
        return self.opf_root.find(_q(OPF_NS, "metadata"))

    def _spine(self):
        return self.opf_root.find(_q(OPF_NS, "spine"))

    def _unique_id(self, base):
        i = 1
        cand = base
        existing = {it.get("id") for it in self._manifest().findall(_q(OPF_NS, "item"))}
        while cand in existing:
            i += 1
            cand = f"{base}{i}"
        return cand

    def _add_manifest_item(self, id_base, href, media, props=None):
        mid = self._unique_id(id_base)
        item = ET.SubElement(self._manifest(), _q(OPF_NS, "item"))
        item.set("id", mid)
        item.set("href", href)
        item.set("media-type", media)
        if props:
            item.set("properties", props)
        return mid

    def _rel(self, from_file, to_file):
        return posixpath.relpath(to_file, posixpath.dirname(from_file)).replace("\\", "/")

    # ---------- cover ----------
    def get_current_cover(self):
        """返回当前封面图字节(或 None) 与 mime"""
        meta = self._metadata()
        cover_id = None
        for m in meta.findall(_q(OPF_NS, "meta")):
            if m.get("name") == "cover":
                cover_id = m.get("content")
                break
        # 也支持 properties="cover-image"（允许附带其它 properties，如 page-spread-left）
        if not cover_id:
            for it in self._manifest().findall(_q(OPF_NS, "item")):
                props = (it.get("properties") or "").split()
                if props and "cover-image" in props:
                    cover_id = it.get("id")
                    break
        if not cover_id:
            return None, None
        href = None
        for it in self._manifest().findall(_q(OPF_NS, "item")):
            if it.get("id") == cover_id:
                href = it.get("href")
                break
        if not href:
            return None, None
        path = posixpath.normpath(posixpath.join(self.opf_dir, href))
        data = self.files.get(path)
        mime = MEDIA_IMG.get(os.path.splitext(href)[1].lower(), "image/jpeg")
        return data, mime

    def get_title(self):
        for el in self._metadata().iter(_q(DC_NS, "title")):
            if el.text:
                return el.text.strip()
        return "未命名电子书"

    def set_cover(self, img_bytes, ext=".jpg"):
        """注入/替换封面图，更新 OPF cover 元数据，确保存在封面页。"""
        ext = ext.lower()
        media = MEDIA_IMG.get(ext, "image/jpeg")
        cover_path = posixpath.join(self.opf_dir, "cover_new" + ext)
        self.files[cover_path] = img_bytes

        # 1) manifest 中的封面图项（优先复用 cover-image，否则新建；允许附带其它 properties）
        cover_item = None
        for it in self._manifest().findall(_q(OPF_NS, "item")):
            props = (it.get("properties") or "").split()
            if props and "cover-image" in props:
                cover_item = it
                break
        if cover_item is not None:
            cover_item.set("href", "cover_new" + ext)
            cover_item.set("media-type", media)
            cover_id = cover_item.get("id")
        else:
            cover_id = self._add_manifest_item("coverimg", "cover_new" + ext, media, props="cover-image")

        # 2) metadata <meta name="cover">
        meta = self._metadata()
        cover_meta = None
        for m in meta.findall(_q(OPF_NS, "meta")):
            if m.get("name") == "cover":
                cover_meta = m
                break
        if cover_meta is None:
            cover_meta = ET.SubElement(meta, _q(OPF_NS, "meta"))
        cover_meta.set("name", "cover")
        cover_meta.set("content", cover_id)

        # 3) 封面页 xhtml（放在 spine 最前），让“打开书”即显示封面
        #    幂等：复用已存在的 cover_page.xhtml，避免重复 set_cover 导致 spine 重复条目
        page_path = posixpath.join(self.opf_dir, "cover_page.xhtml")
        self.files[page_path] = self._cover_page_html("cover_new" + ext).encode("utf-8")
        page_id = None
        for it in self._manifest().findall(_q(OPF_NS, "item")):
            if it.get("href", "").split("/")[-1] == "cover_page.xhtml":
                page_id = it.get("id")
                break
        if page_id is None:
            page_id = self._add_manifest_item("coverpage", "cover_page.xhtml", "application/xhtml+xml")
        spine = self._spine()
        already = any(r.get("idref") == page_id for r in spine.findall(_q(OPF_NS, "itemref")))
        if not already:
            ref = ET.Element(_q(OPF_NS, "itemref"))
            ref.set("idref", page_id)
            spine.insert(0, ref)
        return cover_id

    @staticmethod
    def _cover_page_html(img_href):
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:epub="http://www.idpf.org/2007/ops">\n'
            '<head><meta charset="utf-8"/>\n'
            '<title>Cover</title>\n'
            '<style>body{margin:0;padding:0;background:#fff;}'
            'img{display:block;width:100%;height:auto;}</style>\n'
            '</head>\n<body>\n'
            f'<img src="{img_href}" alt="cover"/>\n'
            '</body>\n</html>\n'
        )

    # ---------- fonts ----------
    def embed_fonts(self, cjk_bytes, cjk_name, latin_bytes, latin_name):
        """嵌入中/英两个字体，unicode-range 自动分流，仅作用于正文(p/li/...)。"""
        font_dir = posixpath.join(self.opf_dir, "fonts")
        cjk_ext = os.path.splitext(cjk_name)[1].lower() or ".ttf"
        latin_ext = os.path.splitext(latin_name)[1].lower() or ".ttf"
        cjk_media = MEDIA_FONT.get(cjk_ext, "font/ttf")
        latin_media = MEDIA_FONT.get(latin_ext, "font/ttf")
        cjk_fmt = FONT_FORMAT.get(cjk_ext, "truetype")
        latin_fmt = FONT_FORMAT.get(latin_ext, "truetype")

        cjk_path = posixpath.join(font_dir, "embed_cjk" + cjk_ext)
        latin_path = posixpath.join(font_dir, "embed_latin" + latin_ext)
        self.files[cjk_path] = cjk_bytes
        self.files[latin_path] = latin_bytes
        self._add_manifest_item("embedcjk", self._rel(self.opf_path, cjk_path), cjk_media)
        self._add_manifest_item("embedlatin", self._rel(self.opf_path, latin_path), latin_media)

        css_path = posixpath.join(self.opf_dir, "fonts_embed.css")
        css = self._fonts_css(
            "fonts/embed_cjk" + cjk_ext, cjk_fmt,
            "fonts/embed_latin" + latin_ext, latin_fmt,
        )
        self.files[css_path] = css.encode("utf-8")
        self._add_manifest_item("fontscss", self._rel(self.opf_path, css_path), "text/css")

        # 把样式表链接注入每个 XHTML 的 <head>
        for it in self._manifest().findall(_q(OPF_NS, "item")):
            if it.get("media-type") == "application/xhtml+xml":
                href = it.get("href")
                xhtml_path = posixpath.normpath(posixpath.join(self.opf_dir, href))
                if xhtml_path not in self.files:
                    continue
                css_href = self._rel(xhtml_path, css_path)
                self._inject_link(xhtml_path, css_href)
        return True

    @staticmethod
    def _fonts_css(cjk_url, cjk_fmt, latin_url, latin_fmt):
        return (
            "@font-face{font-family:\"EmbedCJK\";"
            f"src:url({cjk_url}) format(\"{cjk_fmt}\");"
            "font-weight:normal;font-style:normal;"
            f"unicode-range:{CJK_RANGE};}}\n"
            "@font-face{font-family:\"EmbedLatin\";"
            f"src:url({latin_url}) format(\"{latin_fmt}\");"
            "font-weight:normal;font-style:normal;"
            f"unicode-range:{LATIN_RANGE};}}\n"
            "p,li,blockquote,td,dd,dt,pre,code,em,strong,a,q,cite,abbr,b,i,"
            "small,sub,sup{font-family:\"EmbedCJK\",\"EmbedLatin\",serif!important;}\n"
        )

    def _inject_link(self, xhtml_path, css_href):
        data = self.files[xhtml_path]
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return
        link = f'<link rel="stylesheet" type="text/css" href="{css_href}"/>'
        low = text.lower()
        if "</head>" in low:
            idx = low.rfind("</head>")
            text = text[:idx] + link + text[idx:]
        elif "<head" in low:
            text = re.sub(r"(<head[^>]*>)", r"\1" + link, text, count=1, flags=re.I)
        else:
            text = link + text
        self.files[xhtml_path] = text.encode("utf-8")

    # ---------- save ----------
    def save(self, out_path):
        self.files[self.opf_path] = ET.tostring(
            self.opf_root, encoding="utf-8", xml_declaration=True
        )
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
            mt = self.files.get("mimetype")
            if mt is not None:
                z.writestr("mimetype", mt, compress_type=zipfile.ZIP_STORED)
            for name, data in self.files.items():
                if name == "mimetype":
                    continue
                z.writestr(name, data)
