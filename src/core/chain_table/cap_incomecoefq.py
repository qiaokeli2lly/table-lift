# -*- coding: utf-8 -*-
"""健康效用回归系数表（039 类）：变量/类别 × Coefficient / Bootstrap SE。"""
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
        txt = " ".join((g.text_at(occ, r, _label_col(g)) or "") for r in range(g.row_count))
        txt += " " + " ".join((g.text_at(occ, r, c) or "")
                              for r in range(min(2, g.row_count)) for c in range(g.col_count))
        if "EQ-5D" in txt and "Coefficient" in txt:
            return g
    return None


def _col(g, name):
    occ = g.occupancy()
    for r in range(min(5, g.row_count)):
        for c in range(g.col_count):
            if name.lower() in (g.text_at(occ, r, c) or "").lower():
                return c
    return None


def _label_col(g):
    from .table_geo import label_column
    return _col(g, "variable") or label_column(g) or 0


def _coef(g, r):
    c = _col(g, "Coefficient")
    return (g.text_at(g.occupancy(), r, c) or "").strip() if c is not None else ""


def _row(g, token, col=None):
    occ = g.occupancy()
    col = _label_col(g) if col is None else col
    for r in range(g.row_count):
        if token.lower() in (g.text_at(occ, r, col) or "").lower():
            return r
    return None


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("持续下降", "Gender female coefficient",
                                "Age utility coefficient",
                                "Income $60K to $80K coefficient",
                                "正面系数最高的收入群体")):
        return None
    g = _grid(item.get("file") or "")
    if g is None:
        return None
    if "持续下降" in q:
        occ = g.occupancy()
        vals = []
        for r in range(g.row_count):
            lab = (g.text_at(occ, r, _label_col(g)) or "").strip()
            if not lab.lower().startswith("income"):
                continue
            raw = (_coef(g, r) or "").replace("−", "-").strip()
            try:
                vals.append(float(raw))
            except ValueError:
                continue
        if len(vals) >= 2:
            down = all(vals[i] > vals[i + 1] for i in range(len(vals) - 1))
            return {"value": "正确" if down else "不正确", "trace": []}
        return None
    if "Age utility" in q:
        r = _row(g, "Age")
        return {"value": _coef(g, r), "trace": []} if r is not None else None
    if "Gender female" in q:
        r = _row(g, "Gender")
        return {"value": (_coef(g, r) or "").strip() if r is not None else None,
                "trace": []}
    if "Income $60K to $80K" in q:
        occ = g.occupancy()
        for r in range(g.row_count):
            lab = (g.text_at(occ, r, _label_col(g)) or "")
            if "60" in lab and "80" in lab:
                return {"value": (_coef(g, r) or "").strip(), "trace": []}
    if "正面系数最高的收入群体" in q:
        occ = g.occupancy()
        best, lab = None, None
        for r in range(g.row_count):
            name = (g.text_at(occ, r, _label_col(g)) or "").strip()
            if not name.lower().startswith("income"):
                continue
            try:
                v = float((_coef(g, r) or "").replace("−", "-"))
            except Exception:
                continue
            if best is None or v > best:
                best, lab = v, name
        if lab:
            return {"value": lab, "trace": []}
    return None
