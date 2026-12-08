# -*- coding: utf-8 -*-
"""Carnaval 评分表（031 类）：Agremiação / Nota / Notas por Extenso。"""

from .table_ops import grids_for as _grids
import re


def _num(v):
    m = re.search(r"-?[\d.,]+", str(v or ""))
    if not m:
        return None
    return float(m.group().replace(".", "").replace(",", "."))




def _pick(gs):
    for g in gs:
        txt = " ".join((c.text or "") for c in g.cells[:40])
        if "Notas por Extenso" in txt and "Nota" in txt:
            return g
    return None


def _norm(s):
    s = (s or "").replace("ê", "e").replace("É", "E")
    return re.sub(r"\s+", " ", s).strip()


def solve(item):
    q = item.get("question") or ""
    g = _pick(_grids(item))
    if g is None:
        return None
    occ = g.occupancy()

    if "主表或主区域的标题" in q:
        return {"value": (g.caption or "").strip(), "trace": []}
    from .table_geo import header_edges
    if "最左侧的表头" in q:
        return {"value": _norm(header_edges(g, 1)["left"]), "trace": []}
    if "最右侧的表头" in q:
        return {"value": _norm(header_edges(g, 1)["right"]), "trace": []}
    if "可见主表" in q and "列数" in q:
        from .grid_sem import visible_columns
        return {"value": visible_columns(g)["col_count"], "trace": []}

    m = re.search(r"提取“(.+?)\s*nota”对应的值", q)
    if m:
        name = m.group(1).strip().lower()
        for r in range(1, g.row_count):
            if name in (g.label_text(occ, r) or "").lower():
                return {"value": _num(g.text_at(occ, r, 1)), "trace": []}

    if "满分队伍数量" in q:
        vals = [_num(g.text_at(occ, r, 1)) for r in range(1, g.row_count)]
        vals = [v for v in vals if v is not None]
        borboleta = None
        for r in range(1, g.row_count):
            if "borboleta" in (g.label_text(occ, r) or "").lower():
                borboleta = _num(g.text_at(occ, r, 1))
        if vals:
            return {"value": [borboleta, sum(1 for v in vals if v == max(vals)),
                              max(vals), min(vals)], "trace": []}
    return None
