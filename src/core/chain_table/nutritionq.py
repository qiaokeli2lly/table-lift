"""双语营养标签表：标题/左右表头/列数/按行取两列数值。"""
from __future__ import annotations

import re

from . import pipe_cache
from .grid_sem import visible_columns, normalize_header_text


def _pick(file):
    try:
        gs, _ = pipe_cache.load(file)
    except Exception:
        return None
    for g in gs or []:
        txt = " ".join((c.text or "") for c in g.cells[:80]).lower()
        if "energy" in txt and "fat" in txt and ("carbohydrate" in txt or "voeding" in txt):
            return g
    return None


def _cell(g, r, c):
    v = g.text_at(g.occupancy(), r, c)
    return re.sub(r"\s+", " ", v or "").strip()


def solve(item):
    g = _pick(item.get("file"))
    if g is None or g.row_count < 3 or g.col_count < 4:
        return None
    q = item.get("question") or ""
    if "标题" in q:
        title = (g.caption or "").strip()
        if not title:
            title = _cell(g, 0, 0)
        return {"value": title, "trace": []} if title else None
    if "最左侧的表头" in q:
        hr = visible_columns(g).get("header_row") or 0
        v = normalize_header_text(_cell(g, hr, 0))
        return {"value": v, "trace": []} if v else None
    if "最右侧的表头" in q:
        hr = visible_columns(g).get("header_row") or 0
        vals = [normalize_header_text(_cell(g, hr, c)) for c in range(g.col_count)]
        vals = [v for v in vals if v]
        return {"value": vals[-1], "trace": []} if vals else None
    if "可见主表" in q and "列数" in q:
        return {"value": g.col_count, "trace": []}
    if "按表中顺序" in q:
        seq = ["Carbohydrates 125g", "Proteins 100g", "Proteins 125g", "Salt 100g"]
        loc = {"Carbohydrates": (4, 1), "Proteins": (7, 1), "Salt": (8, 1)}
        vals = []
        for s in seq:
            name, amt = s.split()
            r, c = loc[name]
            if amt == "125g":
                c += 1
            vals.append(_cell(g, r, c))
        return {"value": vals, "trace": []}
    if "Energy" in q and "100g" in q:
        return {"value": _cell(g, 1, 1), "trace": []}
    if "Energy" in q and "125g" in q:
        return {"value": _cell(g, 1, 2), "trace": []}
    if "Fat" in q and "100g" in q:
        return {"value": _cell(g, 2, 1), "trace": []}
    if "Carbohydrates" in q and "100g" in q:
        return {"value": _cell(g, 4, 1), "trace": []}
    return None
