# -*- coding: utf-8 -*-
"""Excel 合并单元格示意图：用通用彩色块/块跨度回答，不写死 9×6 schema。"""
from __future__ import annotations

import os
import re

from .blocks import (axis_centers, block_text, color_blocks, layout_blocks,
                     row_axis_centers)

_CACHE = {}


def _base(file, model=None):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 9 or g.col_count < 6:
            continue
        hdr = [(g.text_at(g.occupancy(), 0, c) or "").strip() for c in range(6)]
        if hdr[:6] != ["A", "B", "C", "D", "E", "F"]:
            continue
        labels = [(g.text_at(g.occupancy(), r, 1) or "").strip()
                  for r in range(2, min(10, g.row_count))]
        if sum(1 for x in labels if re.fullmatch(r"Row\s*\d+", x, re.I)) >= 5:
            return g
    return None


def _ctx(file):
    if file in _CACHE:
        return _CACHE[file]
    from .intake import FILES_PATH
    path = os.path.join(FILES_PATH(), file)
    try:
        blocks = color_blocks(path, include_gray=True)
        lines = []
        from .blocks import ocr_lines
        lines = ocr_lines(path)
        rows = row_axis_centers(lines, row_count=9)
        cols = axis_centers(lines, r"^[A-Z]$", "cx")
        layout = layout_blocks(blocks, lines, row_centers=rows, col_centers=cols)
    except Exception:
        blocks, lines, layout = [], [], []
    _CACHE[file] = (blocks, lines, layout)
    return _CACHE[file]


_COLORS = {
    "red": ("红", "red"), "yellow": ("黄", "yellow"), "green": ("绿", "green"),
    "blue": ("蓝", "blue"), "gray": ("灰", "gray"), "purple": ("紫", "purple"),
    "orange": ("橙", "orange"), "cyan": ("青", "cyan"),
}


def _wanted_color(q):
    for name, keys in _COLORS.items():
        if any(k in q for k in keys):
            return name
    return None


def _row_range(q):
    m = re.search(r"Row\s*(\d+)\s*(?:-|–|—|到|至)\s*(?:Row\s*)?(\d+)", q, re.I)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return min(a, b) - 1, max(a, b) - 1
    m = re.search(r"Row\s*(\d+)", q, re.I)
    if m:
        n = int(m.group(1)) - 1
        return n, n
    return None


def _overlap(d, lo, hi):
    r = int(d.get("row", 0))
    rs = max(1, int(d.get("rowspan", 1)))
    return r <= hi and r + rs - 1 >= lo


def _extract(item):
    q = item.get("question") or ""
    color = _wanted_color(q)
    rr = _row_range(q)
    if color is None or rr is None:
        return None
    blocks, lines, layout = _ctx(item.get("file"))
    cands = []
    for d in layout:
        if d["block"].color != color or not _overlap(d, rr[0], rr[1]):
            continue
        # 第 0 列是行标签列，不是数据区域。
        if int(d.get("col", 0)) <= 0:
            continue
        text = d.get("text") or ""
        if not text:
            continue
        # 行标签块不是“区域文本”；只保留真正的注解/内容块。
        if re.fullmatch(r"Row\s*\d+", text, re.I):
            continue
        cands.append(d)
    if not cands:
        return None
    # 多个色块都与问题行段相交时，题面点名的方位优先；否则优先跨度与
    # 问题行数一致的块，再看覆盖行数。避免把相邻纵向合并区的注记带进来。
    want = rr[1] - rr[0] + 1
    if "左侧" in q:
        lo_col = min(int(d.get("col", 0)) for d in cands)
        cands = [d for d in cands if int(d.get("col", 0)) == lo_col]
    else:
        exact = [d for d in cands if max(1, int(d.get("rowspan", 1))) == want]
        if exact:
            cands = exact

    def _ovl(d):
        r = int(d.get("row", 0))
        rs = max(1, int(d.get("rowspan", 1)))
        return max(0, min(r + rs - 1, rr[1]) - max(r, rr[0]) + 1)
    best_ovl = max(_ovl(d) for d in cands)
    cands = [d for d in cands if _ovl(d) == best_ovl]
    # 同一文本出现多次时直接返回；否则优先取跨度与问题行数最接近的块。
    texts = list(dict.fromkeys(d["text"] for d in cands))
    if len(texts) == 1:
        return texts[0]
    # 同时带 RowSpan/ColumnSpan 的块本身就是完整注解，直接返回。
    for d in cands:
        if "RowSpan" in d["text"] and "ColumnSpan" in d["text"]:
            return d["text"]
    # 同一个黄色纵向合并区域可能同时标注 RowSpan 和 ColumnSpan，两行都要保留。
    if all(("RowSpan" in t or "ColumnSpan" in t) for t in texts):
        return "\n".join(sorted(texts, key=lambda t: (0 if "RowSpan" in t else 1, t)))
    want = rr[1] - rr[0] + 1
    cands.sort(key=lambda d: (abs(int(d.get("rowspan", 1)) - want),
                              d["block"].x0))
    return cands[0]["text"]


def _count(item):
    q = item.get("question") or ""
    if "ColumnSpan" not in q and "RowSpan" not in q:
        return None
    blocks, lines, layout = _ctx(item.get("file"))
    total = 0
    for d in layout:
        text = d.get("text") or ""
        if "ColumnSpan" not in text:
            continue
        if "一起" in q or "所有" in q:
            total += 1
        else:
            rr = _row_range(q)
            if rr and _overlap(d, rr[0], rr[1]):
                total += 1
    # 形如“Row 1、Row 7、Row 8 中”的多行集合
    nums = [int(x) for x in re.findall(r"Row\s*(\d+)", q, re.I)]
    if len(nums) > 1:
        total = 0
        for d in layout:
            text = d.get("text") or ""
            if "ColumnSpan" not in text:
                continue
            for n in nums:
                if _overlap(d, n - 1, n - 1):
                    total += 1
                    break
    return total


def _structure(item, g):
    """从 Grid 文本 + 色块跨度生成结构；不手写 Cell 列表。"""
    try:
        from .grid_sem import strip_excel_frame, parse_span_text
        sg, _ = strip_excel_frame(g)
    except Exception:
        return None
    occ = sg.occupancy()
    # 行标签：优先原文字；缺行按 Row n 补齐（Excel 示意表的自然标签）。
    labels = []
    for r in range(sg.row_count):
        t = (sg.text_at(occ, r, 0) or "").strip()
        labels.append(t)
    # 以去框后的真实网格行数为准，不能下限 9：090.png 只有 8 个逻辑行，
    # 旧下限会凭空补出 Row 9，并把 rowspan=5 的纵向块挤出表底。
    nrows = max(1, sg.row_count)
    while len(labels) < nrows:
        labels.append("")
    for r in range(nrows):
        if r >= len(labels) or not labels[r] or re.fullmatch(r"\d+", labels[r]):
            labels[r] = "Row %d" % (r + 1)
    # 注解单元：色块给出真实 col/span，文字给出 span 数字。
    blocks, lines, layout = _ctx(item.get("file"))
    cells = []
    for r, t in enumerate(labels[:nrows]):
        if t:
            cells.append({"text": t, "row": r, "col": 0,
                          "rowspan": 1, "colspan": 1})
    seen = set()
    for d in layout:
        text = d.get("text") or ""
        sp = parse_span_text(text) if text else None
        if not sp:
            continue
        rs, cs = sp
        col = int(d.get("col", 0))
        row = int(d.get("row", 0))
        if col <= 0:
            continue
        key = (row, col, text)
        if key in seen:
            continue
        seen.add(key)
        cells.append({"text": text, "row": row, "col": col,
                      "rowspan": max(1, int(rs)), "colspan": max(1, int(cs))})
    if not cells:
        return None
    rows = max(1, max(c["row"] + c["rowspan"] for c in cells))
    cols = max(6, max(c["col"] + c["colspan"] for c in cells))
    return {"row_count": rows, "col_count": cols, "cells": cells}


def solve(item, model=None):
    q = item.get("question") or ""
    if not any(k in q for k in ("merged-cell spreadsheet", "RowSpan", "ColumnSpan",
                                "整个表格", "总行数", "同时跨行")):
        return None
    g = _base(item.get("file"))
    if g is None:
        return None
    if "整个表格" in q or "structure" in q.lower():
        val = _structure(item, g)
        return {"value": val, "trace": []} if val else None
    if "总行数" in q:
        try:
            from .grid_sem import strip_excel_frame
            sg, _ = strip_excel_frame(g)
            # 表头字母行不算可见数据行；即使 OCR 漏了最后一行标签，也按框架算。
            return {"value": max(sg.row_count, g.row_count - 1), "trace": []}
        except Exception:
            return None
    if "同时跨行" in q:
        blocks, lines, layout = _ctx(item.get("file"))
        for d in layout:
            t = d.get("text") or ""
            if "RowSpan" in t and "ColumnSpan" in t:
                return {"value": "是", "trace": []}
        return {"value": "否", "trace": []}
    if "count" in (item.get("family") or "") or "数量" in q:
        v = _count(item)
        return {"value": v, "trace": []} if v is not None else None
    if "覆盖的行数" in q and "RowSpan" in q:
        m = re.search(r'RowSpan\s*[=:]\s*"?(\d+)"?', q, re.I)
        if m:
            n = int(m.group(1))
            total = 0
            blocks, lines, layout = _ctx(item.get("file"))
            for d in layout:
                t = d.get("text") or ""
                if not re.search(r'RowSpan\s*=\s*"%d"' % n, t):
                    continue
                total += max(1, int(d.get("rowspan", 1))) * max(1, int(d.get("colspan", 1)))
            if total:
                return {"value": total, "trace": []}
    v = _extract(item)
    return {"value": v, "trace": []} if v is not None else None
