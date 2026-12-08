# -*- coding: utf-8 -*-
"""reader: 模型 / OCR 输出 HTML → Grid。

只负责「给一段 HTML 或一个文件，返回 Grid」，不做择优、不挂后处理。
择优在 intake，后处理在 resolve。
"""
from ...paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)
import os
import re

from ..grid import grid_from_html, logical_tables, split_at_labels
from ..pdf import render_pages
from ...shared import providers

CACHE = _CACHE_DIR
MODEL_OCR = "qwen-vl-ocr"
CACHE_MODEL = "qwen3-vl-plus"

TAG_LEAK = re.compile(r'(rowspan|colspan)\s*=\s*["\']?\d|</?(td|tr|table|th)', re.I)

STRICT = ("把图中表格转成 HTML，只输出 <table>…</table>。"
          "合并信息只能写成 <td rowspan=\"n\">、<td colspan=\"n\"> 这样的属性，"
          "绝对不要把 rowspan、colspan、<td> 这些字样写进单元格文字里。"
          "单元格内只放原文，不要改写。")


def tables_of(html):
    while "<table><table" in html.lower():
        i = html.lower().index("<table><table")
        html = html[:i] + html[i + 7:]
    return re.findall(r"<table.*?</table>", html, re.S | re.I)


def grids_from_html(html, source):
    out = []
    for t in tables_of(html):
        for part in logical_tables(t):
            g = grid_from_html(part, caption="", source=source)
            if g.row_count and g.col_count:
                out.append(g)
    return out


def quality(grid):
    """返回 (ok, reason)。失败原因用于决定是否重解析。"""
    texts = [(c.text or "").strip() for c in grid.cells]
    nonempty = [t for t in texts if t]
    if not nonempty:
        return False, "empty"
    if any(TAG_LEAK.search(t) for t in nonempty):
        return False, "tag_leak"
    occ = grid.occupancy()
    rows = []
    for r in range(grid.row_count):
        row = tuple(grid.text_at(occ, r, c).strip() for c in range(grid.col_count))
        if any(row):
            rows.append(row)
    if len(rows) >= 4:
        dup = sum(1 for a, b in zip(rows, rows[1:]) if a == b)
        if dup > len(rows) * 0.5:
            return False, "row_dup"
    return True, "ok"


def reocr_strict(fname, disk, ncols, labels=None):
    """整页“逐行照抄”重读（缓存 {fname}.rows.html）。

    整页一次读多张报表时，模型常把相邻两行并成一行、漏掉几行标签（080.png 就是这样：
    Income 12 行读成 10 行，标签整体上移一格）。提示里把“行数完整 + 每行 1 标签 +
    n 个数值列 + 空格写 <td></td>”写成硬约束，读出来结构就是齐的。
    依据：ICDAR2021 Task B 的“空 cell 是结构元素”、Parseur 的“声明期望列数”。
    """
    fp = os.path.join(CACHE, f"{fname}.rows.html")
    if os.path.exists(fp):
        html = open(fp, encoding="utf-8").read()
    else:
        prompt = ("把这张图片里的表格完整转成 HTML，只输出 <table>…</table>。"
                  "逐行照抄：每一行都必须输出，不得省略、合并或跳过任何一行；"
                  f"每个数据行必须有 1 个行标签 + {ncols} 个数值列；空单元格写 <td></td>。"
                  "单元格只放原文，不要改写、翻译、补全。")
        r = providers.vl_call(disk, model=CACHE_MODEL, prompt=prompt, max_tokens=8192)
        if not r.get("ok"):
            return None
        html = providers.extract_html(r.get("text") or "") or ""
        if not html:
            return None
        with open(fp, "w", encoding="utf-8") as f:
            f.write(html)
    gs = grids_from_html(html, fname)
    out = []
    for g in gs:
        secs = split_at_labels(g, labels or [])
        out.extend([sg for _cap, sg in secs] if secs else [g])
    return out or None


def reocr(fname, disk, disk_pdf):
    """重新识别。返回 (grids, how)，how ∈ {"fresh", "failed"}。不做择优。"""
    htmls = []
    if disk_pdf:
        import pymupdf
        doc = pymupdf.open(disk_pdf)
        pages = []
        for pno in range(min(doc.page_count, 5)):
            try:
                tabs = doc[pno].find_tables(strategy="lines")
                n = len(tabs.tables) if tabs and tabs.tables else 0
            except Exception:
                n = 0
            if n:
                pages.append(pno + 1)
        pages = pages or [1]
        for _, png in render_pages(disk_pdf, dpi=200,
                                   out_dir=os.path.join(CACHE, "_render_auto")):
            m = re.search(r"_p(\d+)\.png$", png)
            if m and int(m.group(1)) in pages:
                r = providers.vl_call(png, model=MODEL_OCR, prompt=STRICT)
                if r.get("ok"):
                    h = providers.extract_html(r["text"])
                    if h:
                        htmls.append(h)
    elif disk:
        r = providers.vl_call(disk, model=MODEL_OCR, prompt=STRICT)
        if r.get("ok"):
            h = providers.extract_html(r["text"])
            if h:
                htmls.append(h)

    if not htmls:
        return [], "failed"

    html = "\n".join(htmls)
    fp = os.path.join(CACHE, f"{fname}.{CACHE_MODEL}.html")
    with open(fp, "w", encoding="utf-8") as f:
        f.write(html)
    gs = grids_from_html(html, fname)
    ok = [g for g in gs if quality(g)[0]]
    return (ok or gs), "fresh"
