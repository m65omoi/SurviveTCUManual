#!/usr/bin/env python3
"""
Build SurviveTCUManual.epub (EPUB 3 + EPUB 2 NCX compatibility) from the Markdown sources.

Reuses build_pdf.parse_book_structure() so every chapter has:
  - Fixed CJK **bold** syntax (zero raw Markdown leakage)
  - Clean offline typographic HTML math blocks
  - Proper cross-chapter internal links (rewritten to target .xhtml files)
  - High-resolution cover extracted from SurviveTCUManual.pdf page 1
  - Nested Part -> Chapter -> Subsection navigation (nav.xhtml + toc.ncx)
  - E-reader friendly CSS (safe for Light, Sepia, and Dark modes)
  - Full XML well-formedness check on every generated XHTML / OPF / NCX file
"""

from __future__ import annotations

import datetime
import html
import sys
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Dict, List

import pymupdf
from bs4 import BeautifulSoup

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import build_pdf  # noqa: E402

ROOT = SCRIPT_DIR.parent
PDF_PATH = ROOT / "SurviveTCUManual.pdf"
OUTPUT_EPUB = ROOT / "SurviveTCUManual.epub"

EPUB_CSS = r"""
@charset "UTF-8";

body {
  font-family: "Noto Serif SC", "Songti SC", "STSong", "SimSun", Georgia, serif;
  line-height: 1.8;
  margin: 0.8em 0.9em;
  text-align: justify;
}

.cover-wrap {
  text-align: center;
  margin: 0;
  padding: 0;
}

.cover-wrap img {
  max-width: 100%;
  max-height: 98vh;
  height: auto;
  display: block;
  margin: 0 auto;
}

.chapter-eyebrow {
  font-family: "Noto Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif;
  font-size: 0.8em;
  letter-spacing: 0.08em;
  opacity: 0.68;
  margin: 0 0 0.4em 0;
}

h1.chapter-title {
  font-size: 1.55em;
  font-weight: 700;
  line-height: 1.35;
  margin: 0 0 0.9em 0;
  padding-bottom: 0.45em;
  border-bottom: 1.5px solid #4d6b58;
  text-align: left;
}

h2 {
  font-size: 1.22em;
  font-weight: 700;
  line-height: 1.45;
  margin: 1.4em 0 0.55em 0;
  text-align: left;
}

h3 {
  font-size: 1.06em;
  font-weight: 700;
  line-height: 1.5;
  margin: 1.1em 0 0.4em 0;
  text-align: left;
}

p {
  margin: 0 0 0.78em 0;
}

ul, ol {
  margin: 0.35em 0 0.85em 0;
  padding-left: 1.45em;
}

li {
  margin-bottom: 0.35em;
}

a {
  color: #2f6f9f;
  text-decoration: none;
}

hr {
  border: none;
  border-top: 1px solid rgba(128, 128, 128, 0.32);
  margin: 1.1em 0;
}

blockquote {
  margin: 0.8em 0 0.95em 0;
  padding: 0.65em 0.9em;
  border-left: 3.5px solid #557a62;
  background-color: rgba(85, 122, 98, 0.08);
  font-size: 0.95em;
  line-height: 1.72;
}

blockquote p:last-child {
  margin-bottom: 0;
}

code {
  font-family: Consolas, "Courier New", monospace;
  font-size: 0.88em;
  padding: 0.1em 0.3em;
  border-radius: 3px;
  background-color: rgba(128, 128, 128, 0.13);
}

pre {
  padding: 0.7em 0.85em;
  border-radius: 4px;
  background-color: rgba(128, 128, 128, 0.1);
  overflow-x: auto;
  font-size: 0.85em;
  line-height: 1.55;
}

pre code {
  background: none;
  padding: 0;
}

table {
  width: 100%;
  border-collapse: collapse;
  margin: 0.85em 0 1em 0;
  font-family: "Noto Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif;
  font-size: 0.86em;
  line-height: 1.55;
}

th {
  font-weight: 700;
  text-align: left;
  padding: 0.45em 0.55em;
  background-color: rgba(85, 122, 98, 0.14);
  border-top: 1.5px solid #4d6b58;
  border-bottom: 1px solid rgba(85, 122, 98, 0.5);
}

td {
  padding: 0.45em 0.55em;
  border-bottom: 1px solid rgba(128, 128, 128, 0.28);
  vertical-align: top;
  text-align: left;
}

.math-block {
  margin: 0.9em 0 1em 0;
  padding: 0.7em 0.8em;
  border: 1px solid rgba(85, 122, 98, 0.35);
  background-color: rgba(85, 122, 98, 0.06);
  border-radius: 4px;
  text-align: center;
  font-size: 0.98em;
}

.math-lhs {
  font-weight: 700;
}

.math-op {
  margin: 0 0.35em;
}

.math-frac {
  display: inline-block;
  vertical-align: middle;
  text-align: center;
  margin-left: 0.25em;
}

.math-num {
  display: block;
  padding: 0 0.4em 0.2em 0.4em;
  border-bottom: 1px solid currentColor;
  line-height: 1.3;
}

.math-den {
  display: block;
  padding: 0.2em 0.4em 0 0.4em;
  line-height: 1.3;
}

/* Navigation / TOC page */
nav.toc-nav h1 {
  text-align: center;
  font-size: 1.5em;
  letter-spacing: 0.15em;
  margin: 0.2em 0 0.9em 0;
  border-bottom: 1.5px solid #4d6b58;
  padding-bottom: 0.4em;
}

nav.toc-nav ol {
  list-style: none;
  padding-left: 0;
}

nav.toc-nav ol ol {
  padding-left: 1.2em;
  margin-top: 0.2em;
  margin-bottom: 0.4em;
}

nav.toc-nav > ol > li {
  margin-bottom: 0.75em;
}

nav.toc-nav .toc-part-label {
  font-weight: 700;
  font-size: 1.08em;
  display: block;
  margin-bottom: 0.25em;
}
"""


def render_cover_png() -> bytes:
    """Render high-resolution PNG cover directly from page 1 of SurviveTCUManual.pdf."""
    if not PDF_PATH.exists():
        raise FileNotFoundError(f"Missing {PDF_PATH}; run build_pdf.py first.")
    with pymupdf.open(PDF_PATH) as doc:
        # 160 DPI on A4 -> ~1323 x 1871 px, crisp on retina e-readers & lightweight PNG
        pix = doc[0].get_pixmap(dpi=160, alpha=False)
        return pix.tobytes("png")


def html_fragment_to_xhtml(fragment: str, anchor_to_file: Dict[str, str]) -> str:
    """Normalize Pandoc HTML fragment into strictly valid XHTML for EPUB 3."""
    soup = BeautifulSoup(fragment, "html.parser")

    # Rewrite cross-chapter internal anchors (#ch-x-y -> ch-x-y.xhtml)
    for a in soup.find_all("a"):
        href = a.get("href", "")
        if href.startswith("#"):
            target = href[1:]
            if target in anchor_to_file:
                a["href"] = f"{anchor_to_file[target]}#{target}"

    # Convert HTML5 void elements / entities into strict XML via soup.decode() + xml serializer check
    # BeautifulSoup with 'xml' output on each child ensures valid self-closing tags (<br/>, <hr/>, <img/>)
    out_chunks = []
    for node in list(soup.contents):
        out_chunks.append(str(node))
    raw = "".join(out_chunks)

    # Ensure void elements are self-closed for XHTML
    for tag in ("br", "hr", "img", "col", "meta", "link"):
        raw = raw.replace(f"<{tag}>", f"<{tag}/>")
        raw = raw.replace(f"<{tag} >", f"<{tag}/>")

    # Replace non-XML HTML named entities if any (e.g., &times;, &Sigma;, &nbsp;) with numeric/UTF-8 chars
    entity_map = {
        "&times;": "×",
        "&Sigma;": "Σ",
        "&nbsp;": "&#160;",
        "&mdash;": "—",
        "&ndash;": "–",
        "&hellip;": "…",
        "&copy;": "©",
    }
    for ent, rep in entity_map.items():
        raw = raw.replace(ent, rep)

    return raw


def wrap_xhtml(title: str, body_inner: str, body_attrs: str = "") -> str:
    attr_str = f" {body_attrs}" if body_attrs else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh-CN" lang="zh-CN">\n'
        "<head>\n"
        '  <meta charset="utf-8"/>\n'
        f"  <title>{html.escape(title)}</title>\n"
        '  <link rel="stylesheet" type="text/css" href="../styles/epub.css"/>\n'
        "</head>\n"
        f"<body{attr_str}>\n"
        f"{body_inner}\n"
        "</body>\n"
        "</html>\n"
    )


def validate_xml(name: str, content: str) -> None:
    try:
        ET.fromstring(content.encode("utf-8"))
    except ET.ParseError as exc:
        raise RuntimeError(f"XML validation failed in {name}: {exc}") from exc


def build_epub() -> None:
    parts = build_pdf.parse_book_structure()
    cover_png = render_cover_png()

    # Map each chapter & subsection anchor to its XHTML filename
    anchor_to_file: Dict[str, str] = {}
    flat_chapters: List[Dict] = []
    for part in parts:
        for ch in part["chapters"]:
            fname = f"{ch['anchor']}.xhtml"
            ch["xhtml_file"] = fname
            anchor_to_file[ch["anchor"]] = fname
            for sub in ch["subsections"]:
                anchor_to_file[sub["anchor"]] = fname
            flat_chapters.append(ch)

    book_uuid = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'https://github.com/m65omoi/SurviveTCUManual')}"
    modified_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    files_to_write: Dict[str, bytes] = {}

    # 1. META-INF/container.xml
    container_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "  <rootfiles>\n"
        '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
        "  </rootfiles>\n"
        "</container>\n"
    )
    validate_xml("META-INF/container.xml", container_xml)
    files_to_write["META-INF/container.xml"] = container_xml.encode("utf-8")

    # 2. Styles & Cover image
    files_to_write["OEBPS/styles/epub.css"] = EPUB_CSS.encode("utf-8")
    files_to_write["OEBPS/images/cover.png"] = cover_png

    # 3. Cover XHTML
    cover_xhtml = wrap_xhtml(
        "封面",
        '<div class="cover-wrap"><img src="../images/cover.png" alt="天津城建大学生存手册封面"/></div>',
    )
    validate_xml("OEBPS/text/cover.xhtml", cover_xhtml)
    files_to_write["OEBPS/text/cover.xhtml"] = cover_xhtml.encode("utf-8")

    # 4. Chapter XHTMLs
    for ch in flat_chapters:
        eyebrow = f"{ch['part_title']} · {ch['code']}"
        cleaned_body = html_fragment_to_xhtml(ch["html"], anchor_to_file)
        inner = (
            f'<section epub:type="chapter" id="{ch["anchor"]}">\n'
            f'  <p class="chapter-eyebrow">{html.escape(eyebrow)}</p>\n'
            f'  <h1 class="chapter-title">{html.escape(ch["display_title"])}</h1>\n'
            f"{cleaned_body}\n"
            "</section>"
        )
        ch_xhtml = wrap_xhtml(ch["display_title"], inner)
        validate_xml(f"OEBPS/text/{ch['xhtml_file']}", ch_xhtml)
        files_to_write[f"OEBPS/text/{ch['xhtml_file']}"] = ch_xhtml.encode("utf-8")

    # 5. EPUB 3 Navigation Document (OEBPS/text/nav.xhtml)
    nav_part_items = []
    for part in parts:
        if not part["chapters"]:
            continue
        part_first_file = part["chapters"][0]["xhtml_file"]
        ch_lis = []
        for ch in part["chapters"]:
            sub_ol = ""
            if part["part_num"] > 0 and ch["subsections"]:
                sub_lis = "".join(
                    f'<li><a href="{ch["xhtml_file"]}#{sub["anchor"]}">{html.escape(sub["title"])}</a></li>'
                    for sub in ch["subsections"]
                )
                sub_ol = f"<ol>{sub_lis}</ol>"
            ch_lis.append(
                f'<li><a href="{ch["xhtml_file"]}#{ch["anchor"]}">'
                f'{html.escape(ch["code"])} {html.escape(ch["display_title"])}</a>{sub_ol}</li>'
            )
        nav_part_items.append(
            f'<li><a class="toc-part-label" href="{part_first_file}">{html.escape(part["part_title"])}</a>'
            f'<ol>{"".join(ch_lis)}</ol></li>'
        )

    nav_body = (
        '<nav epub:type="toc" id="toc" class="toc-nav">\n'
        "  <h1>目 录</h1>\n"
        f"  <ol>{''.join(nav_part_items)}</ol>\n"
        "</nav>\n"
        '<nav epub:type="landmarks" hidden="hidden">\n'
        "  <ol>\n"
        '    <li><a epub:type="cover" href="cover.xhtml">封面</a></li>\n'
        '    <li><a epub:type="toc" href="nav.xhtml">目录</a></li>\n'
        f'    <li><a epub:type="bodymatter" href="{parts[1]["chapters"][0]["xhtml_file"]}">正文</a></li>\n'
        "  </ol>\n"
        "</nav>"
    )
    nav_xhtml = wrap_xhtml("目录", nav_body)
    validate_xml("OEBPS/text/nav.xhtml", nav_xhtml)
    files_to_write["OEBPS/text/nav.xhtml"] = nav_xhtml.encode("utf-8")

    # 6. Legacy EPUB 2 NCX (OEBPS/toc.ncx) for maximum compatibility with older Kindle/e-readers
    play_order = 1
    ncx_points = []
    ncx_points.append(
        f'<navPoint id="np-cover" playOrder="{play_order}">'
        '<navLabel><text>封面</text></navLabel>'
        '<content src="text/cover.xhtml"/>'
        "</navPoint>"
    )
    play_order += 1
    ncx_points.append(
        f'<navPoint id="np-toc" playOrder="{play_order}">'
        '<navLabel><text>目录</text></navLabel>'
        '<content src="text/nav.xhtml"/>'
        "</navPoint>"
    )
    play_order += 1

    for p_idx, part in enumerate(parts):
        if not part["chapters"]:
            continue
        p_first = part["chapters"][0]["xhtml_file"]
        p_order = play_order
        play_order += 1
        ch_nps = []
        for ch in part["chapters"]:
            c_order = play_order
            play_order += 1
            sub_nps = []
            if part["part_num"] > 0:
                for sub in ch["subsections"]:
                    s_order = play_order
                    play_order += 1
                    sub_nps.append(
                        f'<navPoint id="np-{sub["anchor"]}" playOrder="{s_order}">'
                        f'<navLabel><text>{html.escape(sub["title"])}</text></navLabel>'
                        f'<content src="text/{ch["xhtml_file"]}#{sub["anchor"]}"/>'
                        "</navPoint>"
                    )
            ch_nps.append(
                f'<navPoint id="np-{ch["anchor"]}" playOrder="{c_order}">'
                f'<navLabel><text>{html.escape(ch["code"] + " " + ch["display_title"])}</text></navLabel>'
                f'<content src="text/{ch["xhtml_file"]}#{ch["anchor"]}"/>'
                f'{"".join(sub_nps)}'
                "</navPoint>"
            )
        ncx_points.append(
            f'<navPoint id="np-part-{p_idx}" playOrder="{p_order}">'
            f'<navLabel><text>{html.escape(part["part_title"])}</text></navLabel>'
            f'<content src="text/{p_first}"/>'
            f'{"".join(ch_nps)}'
            "</navPoint>"
        )

    toc_ncx = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        "  <head>\n"
        f'    <meta name="dtb:uid" content="{book_uuid}"/>\n'
        '    <meta name="dtb:depth" content="3"/>\n'
        '    <meta name="dtb:totalPageCount" content="0"/>\n'
        '    <meta name="dtb:maxPageNumber" content="0"/>\n'
        "  </head>\n"
        "  <docTitle><text>天津城建大学生存手册（国内就业版）</text></docTitle>\n"
        f"  <navMap>{''.join(ncx_points)}</navMap>\n"
        "</ncx>\n"
    )
    validate_xml("OEBPS/toc.ncx", toc_ncx)
    files_to_write["OEBPS/toc.ncx"] = toc_ncx.encode("utf-8")

    # 7. Package Document (OEBPS/content.opf)
    manifest_items = [
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="nav" href="text/nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="css" href="styles/epub.css" media-type="text/css"/>',
        '<item id="cover-image" href="images/cover.png" media-type="image/png" properties="cover-image"/>',
        '<item id="cover" href="text/cover.xhtml" media-type="application/xhtml+xml"/>',
    ]
    spine_items = [
        '<itemref idref="cover" linear="yes"/>',
        '<itemref idref="nav" linear="yes"/>',
    ]
    for ch in flat_chapters:
        item_id = ch["anchor"]
        manifest_items.append(
            f'<item id="{item_id}" href="text/{ch["xhtml_file"]}" media-type="application/xhtml+xml"/>'
        )
        spine_items.append(f'<itemref idref="{item_id}"/>')

    content_opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="zh-CN">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="bookid">{book_uuid}</dc:identifier>\n'
        "    <dc:title>天津城建大学生存手册（国内就业版）</dc:title>\n"
        "    <dc:creator>SurviveTCUManual 开源共建社区</dc:creator>\n"
        "    <dc:language>zh-CN</dc:language>\n"
        "    <dc:publisher>SurviveTCUManual (GitHub)</dc:publisher>\n"
        "    <dc:subject>天津城建大学; 生存手册; 国内就业; 京津冀; 海河英才</dc:subject>\n"
        "    <dc:description>仿照《上海交通大学生存手册》编写的天津城建大学（TCU）非官方生存指南，聚焦国内高质量就业、15个学院出路画像与津静路26号校园生存攻略。</dc:description>\n"
        "    <dc:rights>CC BY-SA 4.0</dc:rights>\n"
        f'    <meta property="dcterms:modified">{modified_iso}</meta>\n'
        '    <meta name="cover" content="cover-image"/>\n'
        "  </metadata>\n"
        f"  <manifest>\n    {chr(10) + '    '.join(manifest_items)}\n  </manifest>\n"
        f'  <spine toc="ncx">\n    {chr(10) + "    ".join(spine_items)}\n  </spine>\n'
        "  <guide>\n"
        '    <reference type="cover" title="封面" href="text/cover.xhtml"/>\n'
        '    <reference type="toc" title="目录" href="text/nav.xhtml"/>\n'
        f'    <reference type="text" title="正文" href="text/{parts[1]["chapters"][0]["xhtml_file"]}"/>\n'
        "  </guide>\n"
        "</package>\n"
    )
    validate_xml("OEBPS/content.opf", content_opf)
    files_to_write["OEBPS/content.opf"] = content_opf.encode("utf-8")

    # 8. Assemble ZIP container per EPUB spec: mimetype MUST be first & stored uncompressed
    with zipfile.ZipFile(OUTPUT_EPUB, "w") as zf:
        zf.writestr(
            "mimetype",
            b"application/epub+zip",
            compress_type=zipfile.ZIP_STORED,
        )
        for path_in_zip, data in files_to_write.items():
            zf.writestr(path_in_zip, data, compress_type=zipfile.ZIP_DEFLATED)

    # 9. Quick sanity scan of all XHTML chapters for any leaked Markdown
    leaked = []
    with zipfile.ZipFile(OUTPUT_EPUB, "r") as zf:
        for name in zf.namelist():
            if name.endswith(".xhtml"):
                txt = zf.read(name).decode("utf-8")
                for marker in ("**", "$$", "\\text{"):
                    if marker in txt:
                        leaked.append((name, marker))

    print(f"Built EPUB: {OUTPUT_EPUB}")
    print(f"Chapters: {len(flat_chapters)} (+ cover + nav)")
    print(f"File size: {OUTPUT_EPUB.stat().st_size / 1024:.1f} KB")
    print(f"XML validated: OK | Leaked markdown markers: {len(leaked)}")
    if leaked:
        raise RuntimeError(f"Leaked markers found: {leaked}")


if __name__ == "__main__":
    build_epub()
