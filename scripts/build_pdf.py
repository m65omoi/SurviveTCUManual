#!/usr/bin/env python3
"""
Build SurviveTCUManual.pdf in classic GitBook / SurviveSJTUManual A4 e-book style.

Pipeline:
  1. Parse SUMMARY.md + README.md + CONTRIBUTING.md in exact book order.
  2. Convert each chapter Markdown -> HTML via Pandoc, clean badges/cross-links,
     render display math formulas cleanly in HTML/CSS, and assign stable anchor IDs.
  3. Pass 1: Render HTML -> temp PDF via headless Chrome (--no-pdf-header-footer),
     inspect exact 1-based page numbers for every TOC link destination via PyMuPDF.
  4. Pass 2: Inject exact real page numbers into the dotted-leader Table of Contents,
     re-render PDF via headless Chrome (iterating if TOC page count changes).
  5. Post-process with PyMuPDF: stamp clean running headers & page numbers,
     inject full nested PDF sidebar outline (bookmarks), and set PDF metadata.
"""

from __future__ import annotations

import html
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Tuple

import pymupdf
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PDF = ROOT / "SurviveTCUManual.pdf"
CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
FONT_PATH_SERIF = r"C:\Windows\Fonts\STSONG.TTF"
FONT_PATH_SANS = r"C:\Windows\Fonts\msyh.ttc"


def find_browser() -> str:
    for path in CHROME_CANDIDATES:
        if os.path.exists(path):
            return path
    raise FileNotFoundError("No Chromium/Edge browser found for PDF printing.")


def preprocess_markdown(md_text: str, rel_path: str) -> str:
    """Clean GitHub-only elements, fix CJK bold parsing, and convert LaTeX math to HTML."""
    # Remove shields.io badge lines from README
    lines = []
    for line in md_text.splitlines():
        if "img.shields.io" in line:
            continue
        lines.append(line)
    text = "\n".join(lines)

    # Convert display math equations to crisp offline typographic HTML
    text = re.sub(
        r"\$\$[^$]*你的初始筹码[^$]*\$\$",
        (
            '<div class="math-block">'
            '<span class="math-lhs">你的初始筹码</span>'
            '<span class="math-op">=</span>'
            '<span>学校牌子</span><span class="math-op">&times;</span>'
            '<span>专业周期</span><span class="math-op">&times;</span>'
            '<span>可验证的硬技能</span><span class="math-op">&times;</span>'
            '<span>地域与信息差</span>'
            '</div>'
        ),
        text,
    )

    text = re.sub(
        r"\$\$[^$]*GPA[^$]*\\frac[^$]*\$\$",
        (
            '<div class="math-block">'
            '<span class="math-lhs">平均学分绩点（GPA）</span>'
            '<span class="math-op">=</span>'
            '<span class="math-frac">'
            '<span class="math-num">&Sigma;（课程学分 &times; 课程绩点）</span>'
            '<span class="math-den">&Sigma; 课程学分</span>'
            '</span>'
            '</div>'
        ),
        text,
    )

    # Fix CommonMark/GFM CJK punctuation flanking bug where **“...”** or **...！** fails to bold
    # Process line-by-line outside fenced code blocks, skipping inline `code` spans.
    fixed_lines = []
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            fixed_lines.append(line)
            continue
        if in_fence:
            fixed_lines.append(line)
            continue
        # Convert **...** outside inline code spans (allowing `code` inside **...**)
        fixed_line = re.sub(
            r"`[^`]+`|\*\*([^\n*]+?)\*\*",
            lambda m: m.group(0)
            if m.group(0).startswith("`")
            else f"<strong>{m.group(1)}</strong>",
            line,
        )
        fixed_lines.append(fixed_line)
    text = "\n".join(fixed_lines)

    # For README, remove redundant links to SUMMARY.md / COMPLETE_MANUAL.md in the navigation paragraph
    if rel_path == "README.md":
        text = text.replace(
            "完整目录见 [SUMMARY.md](SUMMARY.md)，也可以直接阅读单文件合订本 [COMPLETE_MANUAL.md](COMPLETE_MANUAL.md)。",
            "本书完整目录见前文目录页，点击任意章节标题均可快速跳转阅读。",
        )

    return text


def md_to_html(md_text: str) -> str:
    proc = subprocess.run(
        ["pandoc", "-f", "gfm", "-t", "html5", "--wrap=none"],
        input=md_text.encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return proc.stdout.decode("utf-8")


def parse_book_structure() -> List[Dict]:
    """
    Build ordered list of Parts, each containing Chapters:
      [
        {
          "part_num": 0,
          "part_title": "前言与说明",
          "chapters": [
             {"code": "0.1", "title": "简介", "path": "README.md", ...},
             ...
          ]
        }, ...
      ]
    """
    summary_text = (ROOT / "SUMMARY.md").read_text(encoding="utf-8")

    parts: List[Dict] = []
    current_part = {
        "part_num": 0,
        "part_title": "前言与序言",
        "chapters": [],
    }
    parts.append(current_part)

    part_idx = 0
    for raw_line in summary_text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            part_idx += 1
            current_part = {
                "part_num": part_idx,
                "part_title": line[3:].strip(),
                "chapters": [],
            }
            parts.append(current_part)
        else:
            m = re.match(r"^\*\s+\[(.+?)\]\((.+?\.md)\)$", line)
            if m:
                title, rel_path = m.group(1).strip(), m.group(2).strip()
                current_part["chapters"].append(
                    {"title": title, "path": rel_path}
                )

    # Insert CONTRIBUTING.md right after README.md if not already listed in SUMMARY.md
    front_chapters = parts[0]["chapters"]
    has_contributing = any(c["path"] == "CONTRIBUTING.md" for c in front_chapters)
    if front_chapters and front_chapters[0]["path"] == "README.md" and not has_contributing:
        front_chapters.insert(
            1, {"title": "参与贡献与说明", "path": "CONTRIBUTING.md"}
        )

    # Assign section codes & parse HTML + extract H2 subsections
    file_to_anchor: Dict[str, str] = {}
    for p_idx, part in enumerate(parts):
        for c_idx, ch in enumerate(part["chapters"], start=1):
            code = f"{p_idx}.{c_idx}" if p_idx > 0 else f"0.{c_idx}"
            anchor = f"ch-{p_idx}-{c_idx}"
            ch["code"] = code
            ch["anchor"] = anchor
            ch["part_title"] = part["part_title"]
            file_to_anchor[ch["path"]] = anchor

    for p_idx, part in enumerate(parts):
        for c_idx, ch in enumerate(part["chapters"], start=1):
            raw_md = (ROOT / ch["path"]).read_text(encoding="utf-8")
            clean_md = preprocess_markdown(raw_md, ch["path"])
            body_html = md_to_html(clean_md)
            soup = BeautifulSoup(body_html, "html.parser")

            # Use H1 inside markdown as chapter title if present, then remove it so we render unified header
            first_h1 = soup.find("h1")
            if first_h1:
                ch["display_title"] = first_h1.get_text(strip=True)
                first_h1.decompose()
            else:
                ch["display_title"] = ch["title"]

            # Clean internal markdown links so none break inside PDF
            for a in soup.find_all("a"):
                href = a.get("href", "")
                if href.endswith(".md"):
                    norm = href.lstrip("./")
                    if norm in file_to_anchor:
                        a["href"] = "#" + file_to_anchor[norm]
                    else:
                        # Unwrap dead local .md link into plain code/text
                        a.replace_with(a.get_text())
                elif href.startswith("#") and href not in ("#",):
                    # Remove broken README internal anchor links
                    a.replace_with(a.get_text())

            # Extract H2 headings for TOC & bookmarks, inject deterministic IDs
            sub_items = []
            for s_idx, h2 in enumerate(soup.find_all("h2"), start=1):
                sub_id = f"{ch['anchor']}-s{s_idx}"
                h2["id"] = sub_id
                sub_items.append(
                    {
                        "code": f"{ch['code']}.{s_idx}",
                        "title": h2.get_text(strip=True),
                        "anchor": sub_id,
                    }
                )
            ch["subsections"] = sub_items
            ch["html"] = str(soup)

    return parts


CSS = r"""
@page {
  size: A4 portrait;
  margin: 24mm 25mm 24mm 25mm;
}

@page cover {
  size: A4 portrait;
  margin: 0;
}

* {
  box-sizing: border-box;
}

html, body {
  margin: 0;
  padding: 0;
  color: #1c1e1d;
  font-family: "Noto Serif SC", "STSong", "SimSun", Georgia, serif;
  font-size: 11.8pt;
  line-height: 1.82;
  -webkit-font-smoothing: antialiased;
}

/* ==================== COVER PAGE ==================== */
.cover-page {
  page: cover;
  width: 210mm;
  height: 297mm;
  background: linear-gradient(168deg, #eaf1e1 0%, #dce7cf 55%, #d1dfc2 100%);
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 24mm 24mm 22mm 24mm;
  page-break-after: always;
  overflow: hidden;
}

.cover-frame {
  position: absolute;
  inset: 12mm;
  border: 1.2pt solid rgba(36, 58, 46, 0.28);
  pointer-events: none;
}

.cover-frame-inner {
  position: absolute;
  inset: 14.5mm;
  border: 0.5pt solid rgba(36, 58, 46, 0.16);
  pointer-events: none;
}

.cover-top {
  position: relative;
  z-index: 2;
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-family: "Noto Sans SC", "Microsoft YaHei", sans-serif;
  font-size: 9.5pt;
  letter-spacing: 0.14em;
  color: #355040;
  border-bottom: 0.75pt solid rgba(36, 58, 46, 0.22);
  padding-bottom: 4mm;
}

.cover-ribbon-wrap {
  position: relative;
  z-index: 2;
  text-align: center;
  margin-top: 12mm;
}

.cover-ribbon-svg {
  width: 142mm;
  max-width: 100%;
  height: auto;
  display: block;
  margin: 0 auto 14mm auto;
}

.cover-title {
  font-family: "Noto Serif SC", "STSong", serif;
  font-size: 31pt;
  font-weight: 700;
  color: #17271f;
  letter-spacing: 0.08em;
  line-height: 1.3;
  margin: 0 0 6mm 0;
}

.cover-en {
  font-family: "Noto Serif SC", Georgia, serif;
  font-size: 14pt;
  font-weight: 500;
  color: #314b3c;
  letter-spacing: 0.08em;
  margin: 0 0 10mm 0;
}

.cover-badge {
  display: inline-block;
  padding: 2.2mm 8mm;
  border: 1pt solid #355040;
  border-radius: 2pt;
  font-family: "Noto Sans SC", "Microsoft YaHei", sans-serif;
  font-size: 11pt;
  font-weight: 600;
  letter-spacing: 0.16em;
  color: #21372b;
  background: rgba(255, 255, 255, 0.42);
}

.cover-quote {
  max-width: 150mm;
  margin: 18mm auto 0 auto;
  text-align: center;
  font-size: 11pt;
  line-height: 1.9;
  color: #2d4236;
}

.cover-bottom {
  position: relative;
  z-index: 2;
  border-top: 0.75pt solid rgba(36, 58, 46, 0.22);
  padding-top: 5mm;
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  font-family: "Noto Sans SC", "Microsoft YaHei", sans-serif;
  font-size: 8.8pt;
  line-height: 1.7;
  color: #3e5749;
}

.cover-bottom-right {
  text-align: right;
}

/* ==================== TABLE OF CONTENTS ==================== */
.toc-section {
  page-break-after: always;
}

.toc-main-title {
  text-align: center;
  font-size: 21pt;
  font-weight: 700;
  letter-spacing: 0.18em;
  color: #111;
  margin: 0 0 2mm 0;
}

.toc-sub-title {
  text-align: center;
  font-family: Georgia, serif;
  font-size: 10pt;
  letter-spacing: 0.12em;
  color: #6b7670;
  margin: 0 0 6mm 0;
}

.toc-part {
  margin-bottom: 4mm;
  break-inside: avoid-page;
}

.toc-part-title {
  font-size: 13.5pt;
  font-weight: 700;
  color: #141a17;
  margin: 3.5mm 0 1.8mm 0;
  padding-bottom: 1mm;
  border-bottom: 0.75pt solid #d8dfd6;
  break-after: avoid;
}

.toc-row {
  display: flex;
  align-items: baseline;
  margin: 1mm 0;
  text-decoration: none;
  break-inside: avoid;
}

.toc-row.level-1 {
  font-size: 10.6pt;
  font-weight: 500;
}

.toc-row.level-2 {
  font-size: 9.2pt;
  padding-left: 7mm;
  margin: 0.45mm 0;
}

.toc-link {
  color: #3370a3;
  text-decoration: none;
  flex-shrink: 1;
}

.toc-row.level-2 .toc-link {
  color: #4f7fa6;
}

.toc-code {
  color: #6f7c75;
  font-family: "Noto Sans SC", Georgia, sans-serif;
  font-size: 0.88em;
  margin-right: 2.2mm;
}

.toc-dots {
  flex: 1 1 auto;
  border-bottom: 0.8pt dotted #c5cec8;
  margin: 0 2.5mm;
  min-width: 8mm;
  transform: translateY(-2pt);
}

.toc-page {
  flex-shrink: 0;
  font-family: Georgia, "Noto Serif SC", serif;
  font-size: 10pt;
  color: #2c3530;
  min-width: 7mm;
  text-align: right;
}

/* ==================== CHAPTERS ==================== */
.chapter {
  page-break-before: always;
}

.chapter-eyebrow {
  font-family: "Noto Sans SC", "Microsoft YaHei", sans-serif;
  font-size: 8.8pt;
  letter-spacing: 0.1em;
  color: #55705f;
  margin: 0 0 2mm 0;
  text-transform: uppercase;
}

.chapter-title {
  font-family: "Noto Serif SC", "STSong", serif;
  font-size: 20.5pt;
  font-weight: 700;
  line-height: 1.35;
  color: #111513;
  margin: 0 0 6mm 0;
  padding-bottom: 3.5mm;
  border-bottom: 1.2pt solid #2a4235;
  break-after: avoid;
}

h2 {
  font-family: "Noto Serif SC", "STSong", serif;
  font-size: 14.5pt;
  font-weight: 700;
  line-height: 1.45;
  color: #192b22;
  margin: 7.5mm 0 3mm 0;
  break-after: avoid;
}

h3 {
  font-family: "Noto Serif SC", "STSong", serif;
  font-size: 12.2pt;
  font-weight: 700;
  line-height: 1.5;
  color: #274033;
  margin: 5.5mm 0 2mm 0;
  break-after: avoid;
}

p {
  margin: 0 0 3.6mm 0;
  text-align: justify;
  orphans: 3;
  widows: 3;
}

ul, ol {
  margin: 1.5mm 0 4mm 0;
  padding-left: 6.5mm;
}

li {
  margin-bottom: 1.6mm;
  text-align: justify;
}

li > p {
  margin-bottom: 1.5mm;
}

strong {
  color: #111;
  font-weight: 700;
}

em {
  color: #36443d;
}

a {
  color: #2f6c9e;
  text-decoration: none;
}

hr {
  border: none;
  border-top: 0.6pt solid #d8dfd9;
  margin: 6mm 0;
}

blockquote {
  margin: 4mm 0 4.5mm 0;
  padding: 3.2mm 4.5mm;
  background: #f5f8f2;
  border-left: 3pt solid #557a62;
  color: #27362e;
  font-size: 11pt;
  line-height: 1.75;
  break-inside: avoid;
}

blockquote p:last-child {
  margin-bottom: 0;
}

code {
  font-family: "Consolas", "Cascadia Mono", "Courier New", monospace;
  font-size: 9.6pt;
  background: #f0f3ee;
  color: #213d2e;
  padding: 0.3mm 1.4mm;
  border-radius: 2pt;
}

pre {
  background: #f4f6f2;
  border: 0.6pt solid #dce3dc;
  border-radius: 2.5pt;
  padding: 3.5mm 4mm;
  overflow-x: auto;
  font-size: 9.2pt;
  line-height: 1.55;
  break-inside: avoid;
}

pre code {
  background: none;
  padding: 0;
}

/* ==================== TABLES ==================== */
table {
  width: 100%;
  border-collapse: collapse;
  margin: 4.5mm 0 5.5mm 0;
  font-family: "Noto Sans SC", "Microsoft YaHei", sans-serif;
  font-size: 9.6pt;
  line-height: 1.62;
}

thead {
  display: table-header-group;
}

tr {
  break-inside: avoid;
}

th {
  background: #edf2e8;
  color: #182920;
  font-weight: 700;
  text-align: left;
  padding: 2.4mm 2.8mm;
  border-top: 1.1pt solid #2a4235;
  border-bottom: 0.8pt solid #8ca394;
}

td {
  padding: 2.3mm 2.8mm;
  border-bottom: 0.5pt solid #d9e0da;
  vertical-align: top;
  text-align: left;
}

tbody tr:last-child td {
  border-bottom: 1.1pt solid #2a4235;
}

/* ==================== DISPLAY MATH ==================== */
.math-block {
  margin: 4.5mm 0 5mm 0;
  padding: 3.5mm 4mm;
  background: #f8faf6;
  border: 0.6pt solid #dbe3d8;
  border-radius: 2pt;
  text-align: center;
  font-family: "Noto Serif SC", Georgia, serif;
  font-size: 11.5pt;
  color: #1a2921;
  break-inside: avoid;
}

.math-lhs {
  font-weight: 700;
}

.math-op {
  margin: 0 2mm;
  color: #466050;
}

.math-frac {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  vertical-align: middle;
  margin-left: 1mm;
}

.math-num {
  padding: 0 2.5mm 1mm 2.5mm;
  border-bottom: 0.9pt solid #1a2921;
  line-height: 1.3;
}

.math-den {
  padding: 1mm 2.5mm 0 2.5mm;
  line-height: 1.3;
}
"""


COVER_RIBBON_SVG = """
<svg class="cover-ribbon-svg" viewBox="0 0 520 118" xmlns="http://www.w3.org/2000/svg">
  <!-- Subtle architectural horizon & banner inspired by classic handbook ribbon -->
  <path d="M 30 32 L 76 32 L 76 92 L 24 92 L 38 62 Z" fill="#b4cba3" stroke="#284032" stroke-width="1.6"/>
  <path d="M 490 32 L 444 32 L 444 92 L 496 92 L 482 62 Z" fill="#b4cba3" stroke="#284032" stroke-width="1.6"/>
  <path d="M 76 92 L 92 78 L 76 78 Z" fill="#6b856a" stroke="#284032" stroke-width="1.2"/>
  <path d="M 444 92 L 428 78 L 444 78 Z" fill="#6b856a" stroke="#284032" stroke-width="1.2"/>
  <path d="M 72 22 Q 260 6 448 22 L 448 80 Q 260 66 72 80 Z" fill="#c3d7b4" stroke="#284032" stroke-width="1.8"/>
  <text x="260" y="57" text-anchor="middle" font-family="Georgia, 'Noto Serif SC', serif" font-size="22" font-weight="700" fill="#182a20" letter-spacing="3">SURVIVE TCU MANUAL</text>
</svg>
"""


def render_html(parts: List[Dict], page_map: Dict[str, int]) -> str:
    # Build TOC
    toc_blocks = []
    for part in parts:
        rows = []
        for ch in part["chapters"]:
            pg = page_map.get(ch["anchor"], 0)
            pg_str = str(pg) if pg else "—"
            rows.append(
                f'<div class="toc-row level-1">'
                f'<a class="toc-link" href="#{ch["anchor"]}">'
                f'<span class="toc-code">{html.escape(ch["code"])}</span>'
                f'{html.escape(ch["display_title"])}'
                f'</a>'
                f'<span class="toc-dots"></span>'
                f'<a class="toc-page" href="#{ch["anchor"]}">{pg_str}</a>'
                f'</div>'
            )
            # Include H2 sub-entries for main parts (keep front-matter concise)
            if part["part_num"] > 0:
                for sub in ch["subsections"]:
                    spg = page_map.get(sub["anchor"], 0)
                    spg_str = str(spg) if spg else "—"
                    rows.append(
                        f'<div class="toc-row level-2">'
                        f'<a class="toc-link" href="#{sub["anchor"]}">'
                        f'<span class="toc-code">{html.escape(sub["code"])}</span>'
                        f'{html.escape(sub["title"])}'
                        f'</a>'
                        f'<span class="toc-dots"></span>'
                        f'<a class="toc-page" href="#{sub["anchor"]}">{spg_str}</a>'
                        f'</div>'
                    )
        toc_blocks.append(
            f'<div class="toc-part">'
            f'<div class="toc-part-title">{html.escape(part["part_title"])}</div>'
            f'{"".join(rows)}'
            f'</div>'
        )

    # Build chapters
    chapter_blocks = []
    for part in parts:
        for ch in part["chapters"]:
            eyebrow = f'{part["part_title"]}  ·  {ch["code"]}'
            chapter_blocks.append(
                f'<section class="chapter" id="{ch["anchor"]}">'
                f'<div class="chapter-eyebrow">{html.escape(eyebrow)}</div>'
                f'<h1 class="chapter-title">{html.escape(ch["display_title"])}</h1>'
                f'{ch["html"]}'
                f'</section>'
            )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>天津城建大学生存手册（国内就业版）</title>
<style>{CSS}</style>
</head>
<body>

<section class="cover-page">
  <div class="cover-frame"></div>
  <div class="cover-frame-inner"></div>

  <div class="cover-top">
    <span>TIANJIN CHENGJIAN UNIVERSITY</span>
    <span>西青区 · 津静路 26 号</span>
  </div>

  <div class="cover-ribbon-wrap">
    {COVER_RIBBON_SVG}
    <h1 class="cover-title">天津城建大学生存手册</h1>
    <div class="cover-en">津静路 26 号本科生民间清醒指南</div>
    <div class="cover-badge">国内就业实战版</div>
    <div class="cover-quote">
      致敬 GitHub 开源项目《上海交通大学生存手册》<br/>
      不讲招生简章里的漂亮套话，不发廉价心灵鸡汤。<br/>
      把绩点、转专业、实习、秋招、行业周期与京津冀版图摆上桌面算清时间账。
    </div>
  </div>

  <div class="cover-bottom">
    <div>
      <div>开源共建版 · CC BY-SA 4.0</div>
      <div>部分内容由 AI 辅助生成，欢迎历届天城大校友修订指正</div>
    </div>
    <div class="cover-bottom-right">
      <div>校训：重德重能 · 善学善建</div>
      <div>2026 Edition</div>
    </div>
  </div>
</section>

<section class="toc-section" id="toc-top">
  <div class="toc-main-title">目 录</div>
  <div class="toc-sub-title">Table of Contents</div>
  {"".join(toc_blocks)}
</section>

{"".join(chapter_blocks)}

</body>
</html>
"""


def chrome_print_pdf(browser_path: str, html_path: Path, pdf_path: Path) -> None:
    cmd = [
        browser_path,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--disable-extensions",
        "--no-pdf-header-footer",
        f"--print-to-pdf={pdf_path}",
        html_path.as_uri(),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def extract_anchor_pages(pdf_path: Path, parts: List[Dict]) -> Tuple[Dict[str, int], int]:
    """Read exact 1-based destination page for every anchor directly from PDF named destinations."""
    expected_anchors: List[str] = []
    for part in parts:
        for ch in part["chapters"]:
            expected_anchors.append(ch["anchor"])
            if part["part_num"] > 0:
                for sub in ch["subsections"]:
                    expected_anchors.append(sub["anchor"])

    with pymupdf.open(pdf_path) as doc:
        names = doc.resolve_names()

    page_map: Dict[str, int] = {}
    missing: List[str] = []
    for anc in expected_anchors:
        info = names.get(anc)
        if not info or "page" not in info:
            missing.append(anc)
        else:
            page_map[anc] = int(info["page"]) + 1  # convert 0-based -> 1-based

    if missing:
        raise RuntimeError(f"Missing PDF named destinations: {missing[:10]}")

    first_anchor = parts[0]["chapters"][0]["anchor"]
    first_body_page = page_map[first_anchor]
    return page_map, first_body_page


def stamp_headers_footers_and_outline(
    pdf_in: Path,
    pdf_out: Path,
    parts: List[Dict],
    page_map: Dict[str, int],
    first_body_page: int,
) -> None:
    with pymupdf.open(pdf_in) as doc:
        # Map each body page (1-based) to its active chapter title & part title
        chapter_spans: List[Tuple[int, str, str]] = []
        for part in parts:
            for ch in part["chapters"]:
                pg = page_map[ch["anchor"]]
                chapter_spans.append((pg, part["part_title"], ch["display_title"]))
        chapter_spans.sort(key=lambda x: x[0])

        def lookup_header(page_1based: int) -> Tuple[str, str]:
            active = chapter_spans[0]
            for span in chapter_spans:
                if span[0] <= page_1based:
                    active = span
                else:
                    break
            return active[1], active[2]

        font_serif = pymupdf.Font(fontfile=FONT_PATH_SERIF)
        font_sans = pymupdf.Font(fontfile=FONT_PATH_SANS)

        for idx in range(len(doc)):
            page_num = idx + 1
            if page_num == 1:
                # Skip cover page
                continue
            page = doc[idx]
            w, h = page.rect.width, page.rect.height
            margin_x = 25 / 25.4 * 72.0  # 25mm in pt

            # Embed fonts on page once
            page.insert_font(fontname="FSerif", fontbuffer=font_serif.buffer)
            page.insert_font(fontname="FSans", fontbuffer=font_sans.buffer)

            # Running header on body pages only (not TOC pages)
            if page_num >= first_body_page:
                part_title, ch_title = lookup_header(page_num)
                y_hdr = 13.5 / 25.4 * 72.0
                y_line = 16.0 / 25.4 * 72.0

                left_txt = "天津城建大学生存手册 · 国内就业版"
                right_txt = f"{part_title}｜{ch_title}"
                # Truncate overly long right header cleanly
                if len(right_txt) > 30:
                    right_txt = right_txt[:29] + "…"

                page.insert_text(
                    (margin_x, y_hdr),
                    left_txt,
                    fontname="FSans",
                    fontsize=8.0,
                    color=(0.46, 0.51, 0.48),
                )
                rw = font_sans.text_length(right_txt, fontsize=8.0)
                page.insert_text(
                    (w - margin_x - rw, y_hdr),
                    right_txt,
                    fontname="FSans",
                    fontsize=8.0,
                    color=(0.46, 0.51, 0.48),
                )
                page.draw_line(
                    (margin_x, y_line),
                    (w - margin_x, y_line),
                    color=(0.82, 0.86, 0.83),
                    width=0.5,
                )

            # Footer page number on TOC + body pages
            y_ftr = h - (13.0 / 25.4 * 72.0)
            pg_label = f"—  {page_num}  —"
            pw = font_serif.text_length(pg_label, fontsize=9.0)
            page.insert_text(
                ((w - pw) / 2.0, y_ftr),
                pg_label,
                fontname="FSerif",
                fontsize=9.0,
                color=(0.38, 0.42, 0.40),
            )

        # Build hierarchical PDF sidebar outline (bookmarks)
        outline: List[List] = [
            [1, "封面", 1],
            [1, "目录", 2],
        ]
        for part in parts:
            if not part["chapters"]:
                continue
            part_first_page = page_map[part["chapters"][0]["anchor"]]
            outline.append([1, part["part_title"], part_first_page])
            for ch in part["chapters"]:
                ch_pg = page_map[ch["anchor"]]
                outline.append([2, f"{ch['code']} {ch['display_title']}", ch_pg])
                if part["part_num"] > 0:
                    for sub in ch["subsections"]:
                        outline.append([3, sub["title"], page_map[sub["anchor"]]])

        doc.set_toc(outline)
        doc.set_metadata(
            {
                "title": "天津城建大学生存手册（国内就业版）",
                "author": "SurviveTCUManual 开源共建社区",
                "subject": "天津城建大学本科生国内就业与校园生存指南",
                "keywords": "天津城建大学,生存手册,国内就业,海河英才,京津冀,TCU",
                "creator": "SurviveTCUManual Build Pipeline (Pandoc + Chrome + PyMuPDF)",
            }
        )

        doc.subset_fonts()
        doc.save(pdf_out, garbage=4, deflate=True)


def main() -> None:
    browser = find_browser()
    parts = parse_book_structure()

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        html_path = tmp / "manual.html"
        raw_pdf = tmp / "manual_raw.pdf"

        # Pass 1: placeholder page numbers
        html_path.write_text(render_html(parts, {}), encoding="utf-8")
        chrome_print_pdf(browser, html_path, raw_pdf)
        page_map, first_body_page = extract_anchor_pages(raw_pdf, parts)

        # Pass 2 (and stabilize if TOC pagination changes)
        for _ in range(3):
            html_path.write_text(render_html(parts, page_map), encoding="utf-8")
            chrome_print_pdf(browser, html_path, raw_pdf)
            new_map, new_first = extract_anchor_pages(raw_pdf, parts)
            if new_map == page_map:
                first_body_page = new_first
                break
            page_map, first_body_page = new_map, new_first

        stamp_headers_footers_and_outline(
            raw_pdf, OUTPUT_PDF, parts, page_map, first_body_page
        )

    final_doc = pymupdf.open(OUTPUT_PDF)
    print(f"Built PDF: {OUTPUT_PDF}")
    print(f"Total pages: {len(final_doc)}")
    print(f"TOC starts on page 2; body starts on page {first_body_page}")
    print(f"Outline entries: {len(final_doc.get_toc())}")
    print(f"File size: {OUTPUT_PDF.stat().st_size / 1024:.1f} KB")
    final_doc.close()


if __name__ == "__main__":
    main()
