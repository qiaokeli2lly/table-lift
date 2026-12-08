# -*- coding: utf-8 -*-
"""ASCII 线框摘要表（093 类）：XXX + Summary，下面 RECORDS 两层描述。"""

from ..paths import FILES
import os
import re


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        txt = " ".join((c.text or "") for c in g.cells[:60])
        if "Variable Names" in txt and ("RECORDS" in txt or "Summary" in txt):
            return g
    return None


def _find(g, text, start=0):
    occ = g.occupancy()
    for r in range(start, g.row_count):
        for c in range(g.col_count):
            if (g.text_at(occ, r, c) or "").strip() == text:
                return r, c
    return None, None


def _all_variable_strings(item, label):
    """同一张表在不同 OCR 版本里会少一个字符，取最长的版本来纠错。"""
    from . import pipe_cache
    from .pipeline_v2 import ensure_grids
    gs = list(ensure_grids(item.get("file") or "")[0])
    try:
        gs += pipe_cache.load(item.get("file") or "")[0]
    except Exception:
        pass
    out = []
    for g in gs:
        occ = g.occupancy()
        for r in range(g.row_count):
            if (g.text_at(occ, r, 0) or "").strip() != label:
                continue
            cand = []
            for c in range(1, g.col_count):
                t = (g.text_at(occ, r, c) or "").strip()
                if t and ("," in t or len(t) > 12):
                    cand.append(t)
            v = max(cand, key=lambda t: (t.count(","), len(t))) if cand else ""
            if not v:
                for c in range(1, g.col_count):
                    t = (g.text_at(occ, r + 1, c) or "").strip()
                    if t and ("," in t or len(t) > 12):
                        cand.append(t)
                v = max(cand, key=lambda t: (t.count(","), len(t))) if cand else ""
            v = re.sub(r"\s*\n\s*", "", v)
            if v:
                out.append(v)
    return out


def _has_ascii_frame(item):
    """从 OCR 原文判断页面上是否真有 ASCII 线框，而不是按题面直接答“是”。"""
    try:
        from core.shared import providers
        fp = os.path.join(FILES,
                          item.get("file") or "")
        text = " ".join(l.get("text", "") for l in providers.ocr_words(fp).get("lines") or [])
    except Exception:
        return False
    if any(k in text for k in ("+--", "---", "|--", "--+")):
        return True
    # OCR 常把纯符号线丢掉，改用像素里的“断续线”判断。
    try:
        from .framelines import has_ascii_frame
        return has_ascii_frame(fp)
    except Exception:
        return False


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()

    if "表头行结构" in q:
        from .grid_sem import structure
        return {"value": structure(g, header_rows=2), "trace": []}

    from .table_geo import find_col

    def row0_values():
        return [(g.text_at(occ, 0, c) or "").strip()
                for c in range(g.col_count) if (g.text_at(occ, 0, c) or "").strip()]

    if "左上角标题" in q:
        vals = row0_values()
        return {"value": vals[0] if vals else "", "trace": []}
    if "右上角标题" in q:
        vals = row0_values()
        return {"value": vals[-1] if vals else "", "trace": []}
    if "说明文字" in q:
        for r in range(g.row_count):
            t = (g.text_at(occ, r, 0) or "").strip()
            if t.lower().startswith("note:"):
                return {"value": t, "trace": []}
    if "basic structure 的变量名" in q or ("basic structure" in q and "变量个数" in q):
        vals = _all_variable_strings(item, "basic structure")
        if vals:
            v = max(vals, key=len)
            if "变量个数" in q:
                return {"value": len([x for x in v.split(",") if x.strip()]), "trace": []}
            return {"value": v, "trace": []}
    if ("local structure perturbations 的变量名" in q
            or ("local structure" in q and "变量个数" in q)):
        vals = _all_variable_strings(item, "local structure")
        if vals:
            v = max(vals, key=len)
            if "变量个数" in q:
                return {"value": len([x for x in v.split(",") if x.strip()]), "trace": []}
            return {"value": v, "trace": []}
    if "两个 Description" in q:
        desc_col = find_col(g, ["Description"], header_rows=2)
        if desc_col is None:
            desc_col = 1
        out = []
        for r in range(g.row_count):
            c1 = (g.text_at(occ, r, desc_col) or "").strip()
            if c1 in ("basic structure", "local structure"):
                t = c1
                if c1 == "local structure":
                    nxt = (g.text_at(occ, r + 1, desc_col) or "").strip()
                    if nxt == "perturbations":
                        t += " perturbations"
                out.append(t)
        if out:
            return {"value": out, "trace": []}
    if "ASCII 线框" in q:
        return {"value": "是" if _has_ascii_frame(item) else "否", "trace": []}
    return None
