# 轻量级电子书编辑器（封面 & 字体）

一个只做两件事的 Kindle 电子书小工具：**换封面** 和 **嵌字体**。
不做排版、不折腾样式，打开就能用。

> 封面 = Kindle 休眠时显示的图 + 打开书时第一页的图（同一张图，两种用途都照顾到）。
> 字体 = 给正文嵌入你自己喜欢的中文字体 + 英文字体（通过 CSS `unicode-range` 拆分，只改正文、不动标题）。

支持格式：**EPUB / MOBI / AZW3**。
EPUB 直接内部改写；MOBI / AZW3 借助本机已装的 **Calibre**（`ebook-convert`）转换。

---

## 功能特性

- 🖼️ **智能封面**：自动缩放到 Kindle 推荐尺寸（约 1600×2560），并自动注入封面页。
- 🔤 **双字体嵌入**：分别选中文、英文字体，按字符区间嵌入正文，标题保持原样。
- 👀 **实时预览**：封面缩略图 + 字体效果即时预览，所见即所得。
- 🎁 **内置字体**：一键使用内置「霞鹜文楷（中文）/ Humor Sans（英文）」，也可手动上传自己的字体。
- 💾 **另存为新文件**：不会破坏原书，导出为 `原名_edit.***`。
- 🔧 **Calibre 自动探测**：装了 Calibre 一般无需配置；也支持手动填写路径。

## 环境要求

- **Python 3.10+**
- 本机已安装 **Calibre**（用于 MOBI / AZW3 转换；只处理 EPUB 时可不装）
- 依赖仅一个：`Pillow`（用于封面缩放）

## 快速开始

```bash
# 1. 安装依赖（只需一次）
python -m pip install pillow

# 2. 获取内置字体（下载到 fonts/ 目录，约 16MB）
python download_fonts.py

# 3. 启动工具
python app.py
```

启动后浏览器打开 **http://127.0.0.1:8731** 即可使用。

> 不想跑下载脚本？手动把 `LXGWenKai-Regular.ttf` 和 `Humor-Sans.otf`
> 放进 `fonts/` 目录也行（内置字体按钮会自动识别）。

## 使用步骤

1. **上传** 一本书（EPUB / MOBI / AZW3）。
2. **选封面**：拖入一张图片，右侧即时预览休眠图与开场图效果。
3. **选字体**：中文、英文可分别「上传字体」或「用内置字体」。
4. 点 **开始处理**，选导出 **AZW3** 或 **MOBI**，下载即可。

## 目录结构

```
ebook-editor/
├── app.py              # 后端（Python 标准库 http.server，无需 Flask）
├── index.html          # 前端界面（原生 HTML/CSS/JS）
├── lib/
│   └── epub_utils.py   # EPUB 内部改写：封面、字体嵌入
├── download_fonts.py   # 获取内置字体到 fonts/
├── download_lite.py    # 获取霞鹜文楷 Lite（轻量版，可选）
├── self_test.py        # 回归自测（上传 / 嵌入 / 导出）
└── fonts/              # 内置字体（由 download_fonts.py 生成，不入库）
```

## 技术说明

- EPUB 本质是 ZIP，工具直接读写其内 OPF / HTML / CSS，不依赖第三方 EPUB 库。
- 字体通过 `@font-face` + `unicode-range` 拆分中英文，仅作用于正文 `<body>`，避免影响标题与系统排版。
- MOBI / AZW3 为私有格式，由 Calibre 完成封装；Calibre 会自动做字体子集化，最终文件体积可控。

## 自测

```bash
python self_test.py
```

覆盖：封面属性写入、spine 不重复、EPUB/MOBI 上传、内置字体嵌入、导出下载、重复处理不串味。

---

License: MIT
