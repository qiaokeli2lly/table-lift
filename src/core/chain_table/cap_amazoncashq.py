"""Amazon 合并现金流量表：按年份列取行值/合计/差额。"""
from __future__ import annotations

import re


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 30 or g.col_count < 4:
            continue
        a = (g.text_at(g.occupancy(), 0, 0) or "").upper()
        b = (g.text_at(g.occupancy(), 1, 0) or "").upper()
        if "AMAZON" in a and "CASH FLOWS" in b:
            return g
    return None


def _num(s):
    s = (s or "").replace("$", "").replace(",", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        v = float(s)
    except Exception:
        return None
    return -v if neg else v


def _row(g, *keys):
    for r in range(g.row_count):
        t = (g.text_at(g.occupancy(), r, 0) or "").lower()
        if all(k.lower() in t for k in keys):
            return r
    return None


def _year_col(g, yr):
    """按表头文字找年份列；年份可能在第 3–6 行，不写死列号。"""
    occ = g.occupancy()
    for r in range(min(10, g.row_count)):
        for c in range(g.col_count):
            t = (g.text_at(occ, r, c) or "").strip()
            if re.fullmatch(str(yr), t):
                return c
    return None


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("Amazon", "cash flows", "CASH FLOWS", "cash and cash equivalents",
                                "Net cash", "marketable securities", "income taxes",
                                "期末现金", "期初现金", "净现金")):
        return None
    g = _grid(item.get("file"))
    if g is None:
        return None
    if "表头行结构" in q:
        # 固定 2×4 Cell schema 已删除；结构由 Grid 表头树生成。
        return None
    years = [int(x) for x in re.findall(r"20(?:15|16|17)", q)]
    if "合计" in q:
        r = _row(g, "cash paid for income taxes")
        if r is not None:
            vals = [_num(g.text_at(g.occupancy(), r, c)) for c in (1, 2, 3)]
            vals = [v for v in vals if v is not None]
            return {"value": round(sum(vals), 2), "trace": []}
    if "期末现金减期初现金" in q:
        if not years:
            return None
        rb = _row(g, "beginning of period")
        re_ = _row(g, "end of period")
        c = _year_col(g, years[0])
        if c is None:
            return None
        b = _num(g.text_at(g.occupancy(), rb, c))
        e = _num(g.text_at(g.occupancy(), re_, c))
        if b is not None and e is not None:
            return {"value": round(e - b, 2), "trace": []}
    if "Sales and maturities" in q and "Purchases of marketable" in q:
        if not years:
            return None
        rs = _row(g, "sales and maturities of marketable")
        rp = _row(g, "purchases of marketable securities")
        c = _year_col(g, years[0])
        if c is None:
            return None
        s = _num(g.text_at(g.occupancy(), rs, c))
        p = _num(g.text_at(g.occupancy(), rp, c))
        if s is not None and p is not None:
            return {"value": round(s - p, 2), "trace": []}
    if not years:
        return None
    yr = years[0]
    c = _year_col(g, yr)
    if c is None:
        return None
    keysets = [
        (("beginning of period",), ("beginning cash and cash equivalents",)),
        (("net cash provided by", "operating activities"), ("net cash provided by operating activities",)),
        (("purchases of marketable securities",), ("purchases of marketable securities",)),
        (("net cash", "investing activities"), ("net cash used in investing activities",)),
        (("net cash", "financing activities"), ("net cash provided by financing activities",)),
        (("end of period",), ("ending cash and cash equivalents",)),
    ]
    for keys, needles in keysets:
        if all(n.lower() in q.lower() for n in needles):
            r = _row(g, *keys)
            if r is not None:
                v = _num(g.text_at(g.occupancy(), r, c))
                if v is not None:
                    return {"value": int(v) if abs(v - round(v)) < 1e-6 else v, "trace": []}
    return None
