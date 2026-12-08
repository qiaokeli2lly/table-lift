# -*- coding: utf-8 -*-
"""住户服务统计表（024 类）：Services Performed × Residential / Small Commercial × Inland/Mild/Total。"""
from __future__ import annotations


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        occ = g.occupancy()
        txt = " ".join((g.text_at(occ, r, c) or "")
                       for r in range(min(g.row_count, 4)) for c in range(g.col_count))
        if "Services Performed" in txt and "Sample Size" in txt:
            return g
    return None


def _row(g, q):
    occ = g.occupancy()
    keys = []
    if "sample size" in q:
        keys = ["sample size"]
    elif "routine tune" in q:
        keys = ["routine tune"]
    elif "never" in q and ("serviced" in q or "had equipment" in q):
        keys = ["never"]
    elif "don" in q and ("know" in q or "recall" in q):
        keys = ["don"]
    elif "frequency once every two years" in q or "installed central ac" in q:
        keys = ["installed central ac", "frequency"]
    for r in range(2, g.row_count):
        t = (g.label_text(occ, r) or "").lower()
        for k in keys:
            if k in t:
                return r
    return None


def _col(g, q):
    ql = q.lower()
    base = 4 if "small commercial" in ql else 1
    if "mild" in ql:
        return base + 1
    if "total" in ql:
        return base + 2
    return base


def _n_sections(g):
    occ = g.occupancy()
    vals = []
    for c in range(1, g.col_count):
        v = (g.text_at(occ, 0, c) or "").strip()
        if v and v not in vals:
            vals.append(v)
    return len(vals)


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("Sample Size", "Routine tune", "Never serviced",
                                "Don’t know/refused", "Don't know/refused",
                                "Frequency once every two years", "主分区数量")):
        return None
    g = _grid(item.get("file") or "")
    if g is None:
        return None
    if "按表中顺序列出" in q:
        fields = []
        for k in ("Never serviced residential inland",
                  "Don’t know/refused residential total",
                  "Don't know/refused residential total",
                  "Frequency once every two years residential inland"):
            if k in q:
                fields.append(k)
        vals = []
        occ = g.occupancy()
        for f in fields:
            r = _row(g, f.lower())
            vals.append((g.text_at(occ, r, _col(g, f)) or "").strip() if r is not None else "")
        if "主分区数量" in q:
            vals.append(_n_sections(g))
        return {"value": vals, "trace": []}
    if "主分区数量" in q:
        return {"value": _n_sections(g), "trace": []}
    r = _row(g, q.lower())
    if r is None:
        return None
    return {"value": (g.text_at(g.occupancy(), r, _col(g, q)) or "").strip(), "trace": []}
