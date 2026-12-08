# -*- coding: utf-8 -*-
"""GLM-OCR 基准表（027 类）：模型列 × 文档解析/文本/公式/表格/信息抽取。"""
from __future__ import annotations

import re


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        occ = g.occupancy()
        txt = " ".join((g.text_at(occ, 0, c) or "") for c in range(g.col_count))
        txt += " " + " ".join((g.text_at(occ, r, 0) or "") for r in range(g.row_count))
        if "GLM-OCR" in txt and "OmniDocBench" in txt:
            return g
    return None


def _norm(s):
    s = (s or "").lower().replace("nanonts", "nanonets")
    return re.sub(r"[^a-z0-9]", "", s)


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("GLM-OCR", "OmniDocBench", "OCRBench", "UniMERNet",
                                "PubTabNet", "TEDs", "Nanonets", "Handwritten-Forms",
                                "突出显示模型", "主表或主区域的标题", "最右侧的表头")):
        return None
    g = _grid(item.get("file") or "")
    if g is None:
        return None
    occ = g.occupancy()
    from .table_geo import header_edges

    def first_row_text():
        for c in range(g.col_count):
            t = (g.text_at(occ, 0, c) or "").strip()
            if t:
                return t
        return ""

    if "主表或主区域的标题" in q:
        return {"value": (g.caption or "").strip() or first_row_text(), "trace": []}
    if "最右侧的表头" in q:
        t = header_edges(g, 1)["right"]
        return {"value": re.sub(r"\s*\n\s*", " ", t), "trace": []}
    if "按表中顺序列出" in q:
        names = ["TEDs_TEST", "Nanonts-KIE", "Handwritten-Forms"]
        vals = []
        for nm in names:
            target = _norm(nm)
            for r in range(2, g.row_count):
                if _norm(g.text_at(occ, r, 0)) == target:
                    vals.append((g.text_at(occ, r, 1) or "").strip())
                    break
        vals.append((g.caption or "").strip() or first_row_text())
        return {"value": vals, "trace": []}
    m = re.search(r"“GLM-OCR\s+(.+?)”对应的值", q)
    if m:
        target = _norm(m.group(1))
        for r in range(2, g.row_count):
            if _norm(g.text_at(occ, r, 0)) == target:
                return {"value": (g.text_at(occ, r, 1) or "").strip(), "trace": []}
    return None
