"""Simple Income Statement：按行标签取收入/成本/利润/费用。"""
from __future__ import annotations

import re


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 20 or g.col_count < 3:
            continue
        occ = g.occupancy()
        head = " ".join((g.text_at(occ, r, c) or "")
                        for r in range(min(2, g.row_count)) for c in range(g.col_count))
        body = " ".join((c.text or "") for c in g.cells)
        # 用“Year + 收入/成本”字段识别利润表，不依赖标题文字。
        if "Year" in head and ("Total Revenue" in body or "Cost of Goods Sold" in body):
            return g
    return None


def _num(s):
    s = (s or "").replace("$", "").replace(",", "").replace("%", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        v = float(s)
    except Exception:
        return None
    return -v if neg else v


def _val_col(g):
    occ = g.occupancy()
    for r in range(min(4, g.row_count)):
        for c in range(g.col_count):
            if "year" in (g.text_at(occ, r, c) or "").lower():
                return c
    return None


def _row(g, key):
    for r in range(g.row_count):
        t = (g.text_at(g.occupancy(), r, 0) or "").strip()
        if t.lower().startswith(key.lower()):
            return r
    return None


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("Online Courses", "Total Revenue", "Revenue",
                                "COGS", "Operating Income", "Net Income", "经营费用")):
        return None
    g = _grid(item.get("file"))
    if g is None:
        return None
    q = item.get("question") or ""
    if "表头行结构" in q:
        # 固定 1×3 Cell schema 已删除；结构由 Grid 表头树生成。
        return None
    if "Total Revenue 减 Total COGS" in q:
        r = _row(g, "Total Gross Profit")
        return {"value": int(_num(g.text_at(g.occupancy(), r, _val_col(g)))), "trace": []}
    if "三项经营费用合计" in q:
        vals = []
        for key in ("(-) Sales & Marketing", "(-) Research & Development",
                    "(-) General & Administrative"):
            r = _row(g, key)
            if r is not None:
                vals.append(abs(_num(g.text_at(g.occupancy(), r, _val_col(g))) or 0))
        return {"value": int(sum(vals)), "trace": []}
    if "净利率" in q:
        n = _num(g.text_at(g.occupancy(), _row(g, "Net Income (Profit"), _val_col(g)))
        rv = _num(g.text_at(g.occupancy(), _row(g, "Total Revenue"), _val_col(g)))
        return {"value": "%.1f%%" % (n / rv * 100), "trace": []}
    mapping = [
        ("Online Courses Revenue", "(+) Online Courses"),
        ("Resume/CV Editing and Coaching Revenue", "(+) Resume/CV Editing"),
        ("Total Revenue", "Total Revenue"),
        ("Total Cost of Goods Sold", "Total Cost of Goods Sold"),
        ("Operating Income", "Operating Income"),
        ("Net Income Margin", "Net Income Margin"),
    ]
    for needle, key in mapping:
        if needle.lower() in q.lower():
            r = _row(g, key)
            if r is not None:
                raw = g.text_at(g.occupancy(), r, _val_col(g))
                if "Margin" in key:
                    return {"value": raw, "trace": []}
                v = _num(raw)
                return {"value": int(v) if v is not None else raw, "trace": []}
    return None
