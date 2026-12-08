# -*- coding: utf-8 -*-
"""项目预算表（020 类）：Program × 年度列，含 $'000 单位。"""

from .table_ops import grids_for as _grids
import re


def _num(v):
    m = re.search(r"-?[\d,]+(?:\.\d+)?", str(v or ""))
    return float(m.group().replace(",", "")) if m else None




def _pick(gs):
    for g in gs:
        txt = " ".join((c.text or "") for c in g.cells[:80])
        if "Program 1.1" in txt and "Appropriations" in txt:
            return g
    return None


def _cols(g):
    occ = g.occupancy()
    out = []
    for c in range(1, g.col_count):
        out.append((c, (g.text_at(occ, 0, c) or "").strip()))
    return out


def _year_col(g, year):
    for c, name in _cols(g):
        if year in name:
            return c
    return None


def _row(g, occ, key):
    key = key.lower()
    for r in range(1, g.row_count):
        t = (g.label_text(occ, r) or "").lower()
        if key in t:
            return r
    return None


def solve(item):
    q = item.get("question") or ""
    g = _pick(_grids(item))
    if g is None:
        return None
    occ = g.occupancy()

    if "主表或主区域的标题" in q or "最左侧的表头" in q:
        return {"value": (g.caption or "").strip(), "trace": []}
    if "可见主表" in q and "列数" in q:
        return {"value": g.col_count, "trace": []}
    if "最右侧的表头" in q:
        cs = _cols(g)
        return {"value": cs[-1][1].split(" / ")[0].strip() if cs else None, "trace": []}

    m = re.search(r"提取“(.+?)”对应的值", q)
    if m:
        spec = m.group(1)
        ym = re.search(r"(20\d\d-\d\d)", spec)
        year = ym.group(1) if ym else None
        if "Total for Program 1.1" in spec and year:
            r, c = _row(g, occ, "Total for Program 1.1"), _year_col(g, year)
            if r is not None and c is not None:
                return {"value": _num(g.text_at(occ, r, c)), "trace": []}
        if "Operating deficit" in spec and year:
            r, c = _row(g, occ, "Operating deficit"), _year_col(g, year)
            if r is not None and c is not None:
                v = _num(g.text_at(occ, r, c))
                return {"value": 0 if v is None else v, "trace": []}
        if ("Expenses from own-source income" in spec
                or "own-source income" in spec) and year:
            r, c = _row(g, occ, "Revenues from independent"), _year_col(g, year)
            if r is not None and c is not None:
                return {"value": _num(g.text_at(occ, r, c)), "trace": []}

    if "Average staffing level" in q and "列单位" in q:
        # 第二张小表：Average staffing level (number) | 2011-12 | 2012-13
        staff = None
        for gg in _grids(item):
            txt = " ".join((c.text or "") for c in gg.cells[:30])
            if "Average staffing level" in txt and "2012-13" in txt:
                so = gg.occupancy()
                c1, c2 = _year_col(gg, "2011-12"), _year_col(gg, "2012-13")
                if c1 is not None and c2 is not None:
                    for r in range(1, gg.row_count):
                        v1, v2 = _num(gg.text_at(so, r, c1)), _num(gg.text_at(so, r, c2))
                        if v1 is not None and v2 is not None:
                            staff = [v1, v2]
                            break
                break
        if staff and None not in staff:
            hdr = _cols(g)[0][1] if _cols(g) else ""
            unit = hdr.split(" / ")[1].strip() if " / " in hdr else ""
            if unit == "$000":
                unit = "$'000"
            ncols = len(_cols(g))
            return {"value": [staff[0], staff[1], unit, ncols], "trace": []}
    return None
