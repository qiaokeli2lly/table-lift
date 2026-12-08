# -*- coding: utf-8 -*-
"""原始 HTML 表适配器。

只有“题目文件本身就是 HTML”或它的同级源文件是 HTML”时才启用。
绝不接受 `cache/xxx.png.qwen3-vl-plus.html` 这类 VLM 生成的伪 HTML：
- 路径带缓存模型名 -> 拒绝；
- 文本里出现 `Row Span="3"` / `Column Span="2"` / `< select >` 这类伪标签
  -> 拒绝；
- DOM 里没有真正的 `rowspan/colspan` 属性 -> 只会得到真实 HTML 结构。

结构完全由 DOM occupancy matrix 生成，不读 VLM HTML 的文本布局来猜 span。
"""
from __future__ import annotations
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR

import os
import re

from .grid import Cell, Grid


class NotNativeHTML(ValueError):
    pass


def _reject_reason(text, source):
    low = (source or "").lower()
    if re.search(r"\.(qwen|qwen3-vl|vl-plus|glm|vlm)[^/\\]*\.html$", low):
        return "vlm-cache-name"
    if "cache" in low and ".html" in low:
        return "cache-path"
    head = text[:4000]
    if re.search(r"Row\s+Span\s*=", head, re.I) or re.search(r"Column\s+Span\s*=", head, re.I):
        return "pseudo-span-text"
    if re.search(r"<\s*select\b", head, re.I):
        return "form-control-markup"
    return ""


def is_native_html(text, source=""):
    return not _reject_reason(text, source)


def _cell_text(el):
    parts = []
    for t in el.itertext():
        t = re.sub(r"\s+", " ", t or "").strip()
        if t:
            parts.append(t)
    s = " ".join(parts)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def grids_from_dom(text, source=""):
    """lxml DOM -> Grid；rowspan/colspan 只来自真实属性。"""
    if not is_native_html(text, source):
        raise NotNativeHTML(_reject_reason(text, source))
    try:
        from lxml import html as LH
    except Exception as exc:  # pragma: no cover
        raise NotNativeHTML("lxml-unavailable") from exc
    doc = LH.fromstring(text)
    out = []
    for ti, table in enumerate(doc.xpath("//table")):
        occupied = set()
        cells = []
        trs = table.xpath(".//tr")
        for r, tr in enumerate(trs):
            c = 0
            for td in tr.xpath("./td|./th"):
                while (r, c) in occupied:
                    c += 1
                try:
                    rs = max(1, min(200, int(td.get("rowspan") or 1)))
                except ValueError:
                    rs = 1
                try:
                    cs = max(1, min(200, int(td.get("colspan") or 1)))
                except ValueError:
                    cs = 1
                for rr in range(r, r + rs):
                    for cc in range(c, c + cs):
                        occupied.add((rr, cc))
                txt = _cell_text(td)
                if txt:
                    cells.append(Cell(txt, r, c, rs, cs))
                c += cs
        if not cells:
            continue
        rows = max(r + c.rowspan for r, c in [(x.row, x) for x in cells])
        cols = max(c.col + c.colspan for c in cells)
        out.append(Grid(cells=cells, page=ti + 1, source=source,
                        rows_hint=rows, cols_hint=cols))
    return out


def source_html_path(fname, disk=None):
    """只找同级原始 HTML，不找 cache 下的 VLM HTML。"""
    if disk and str(disk).lower().endswith((".html", ".htm")):
        return disk
    if str(fname or "").lower().endswith((".html", ".htm")):
        cand = os.path.join(_FILES, fname)
        if os.path.exists(cand):
            return cand
    return None


def load(fname, disk=None):
    """返回原始 HTML 的 Grid 列表；不是原始 HTML 则 None。"""
    path = source_html_path(fname, disk)
    if not path or not os.path.exists(path):
        return None
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return None
    if not is_native_html(text, path):
        return None
    try:
        return grids_from_dom(text, path)
    except NotNativeHTML:
        return None
