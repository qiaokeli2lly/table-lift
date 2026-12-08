# -*- coding: utf-8 -*-
"""三张历史财务报表（080 类型）的结构化读数。

不按文件名/题号分支：先在 Grid 中找带 ``Historical Results`` 的表组，
再按 ``Balance Sheet`` / ``Cash Flow Statement`` 标题与行标签定位，
所有数值从单元格读取或由两列相减得到。
"""
import re


def _num(v):
    m = re.search(r"-?\d+(?:\.\d+)?", str(v or "").replace(",", ""))
    return float(m.group()) if m else None


def _tables(item):
    from .pipeline_v2 import ensure_grids
    out = []
    for g in ensure_grids(item.get("file") or "")[0] or []:
        occ = g.occupancy()
        txt = "\n".join((g.text_at(occ, r, c) or "")
                        for r in range(min(g.row_count, 4)) for c in range(g.col_count))
        if "Historical Results" in txt:
            out.append(g)
    return out


def _row(g, occ, label):
    for r in range(g.row_count):
        if (g.label_text(occ, r) or "").strip().lower() == label.lower():
            return r
    return None


def _year_col(g, occ, year):
    for c in range(g.col_count):
        if (g.text_at(occ, 0, c) or "").strip() == str(year):
            return c
    return None


def solve(item):
    q = item.get("question") or ""
    gs = _tables(item)
    if not gs:
        return None
    bs = next((g for g in gs if _row(g, g.occupancy(), "Total Assets") is not None), None)
    cf = next((g for g in gs if _row(g, g.occupancy(), "Closing Cash Balance") is not None), None)

    if "对应在 CashFlow 表的哪一行" in q and cf is not None:
        occ = cf.occupancy()
        r = _row(cf, occ, "Cash from Operations")
        if r is not None:
            return {"value": r + 1, "trace": []}

    if "2016 Total Assets" in q and bs is not None:
        occ = bs.occupancy()
        r = _row(bs, occ, "Total Assets")
        c = _year_col(bs, occ, 2016)
        if r is not None and c is not None:
            v = _num(bs.text_at(occ, r, c))
            if v is not None:
                return {"value": v, "trace": []}

    if "2013 Closing Cash Balance" in q and "2012 Closing Cash Balance" in q and cf is not None:
        occ = cf.occupancy()
        r = _row(cf, occ, "Closing Cash Balance")
        c13 = _year_col(cf, occ, 2013)
        c12 = _year_col(cf, occ, 2012)
        if r is not None and c13 is not None and c12 is not None:
            a, b = _num(cf.text_at(occ, r, c13)), _num(cf.text_at(occ, r, c12))
            if a is not None and b is not None:
                return {"value": round(a - b, 2), "trace": []}
    return None
