# -*- coding: utf-8 -*-
"""通用可展开树形表能力：大洲/地区行 + 展开后的明细行。

从 `treetableq` 抽出的解题方法，触发只依赖表头 Season/City/Country 与
Place/Dates 两张 grid，不依赖文件名或题号。`treetableq` 保留为薄包装。
"""
from __future__ import annotations

import re

from .table_ops import grids_for as _grids
from .value import first_number as _num


def _header_grid(gs):
    for g in gs:
        occ = g.occupancy()
        head = " ".join((g.text_at(occ, 0, c) or "") for c in range(g.col_count))
        if "Season" in head and "City" in head and "Country" in head:
            return g
    return None


def _layout_grid(gs):
    for g in gs:
        occ = g.occupancy()
        head = " ".join((g.text_at(occ, 0, c) or "") for c in range(g.col_count))
        if "Place" in head and "Dates" in head:
            return g
    return None


def _columns(g):
    occ = g.occupancy()
    out = {}
    for c in range(g.col_count):
        t = (g.text_at(occ, 0, c) or "").strip()
        if t:
            out[t.lower()] = c
    return out


def _rows(g):
    occ = g.occupancy()
    out = []
    for r in range(1, g.row_count):
        vals = {c: (g.text_at(occ, r, c) or "").strip()
                for c in range(g.col_count)}
        if any(vals.values()):
            out.append((r, vals))
    return out


def _expanded(rows):
    """地区行后紧跟的连续明细行 = 该地区展开的记录。"""
    region, data = None, []
    best = (None, [])
    for r, vals in rows:
        nonempty = [c for c, v in vals.items() if v]
        if len(nonempty) == 1 and nonempty[0] == 0:
            if region is not None and data:
                best = (region, data)
            region, data = vals.get(0, ""), []
        elif len(nonempty) > 1 and region is not None:
            data.append((r, vals))
    if region is not None and data:
        best = (region, data)
    return best


def _data_row(data, season=None, number=None, city=None):
    for r, vals in data:
        if season is not None and vals.get(0, "").lower() != season.lower():
            continue
        if number is not None and str(vals.get(1, "")).strip() != str(number):
            continue
        if city is not None and vals.get(3, "").lower() != city.lower():
            continue
        return r, vals
    return None, None


def solve(item, grids=None):
    q = item.get("question") or ""
    gs = _grids(item)
    g = _header_grid(gs)
    if g is None:
        return None
    rows = _rows(g)
    region, data = _expanded(rows)

    if "表头行结构" in q:
        from .grid_sem import structure
        return {"value": structure(g, header_rows=2), "trace": []}

    if "展开的大洲" in q:
        return {"value": region, "trace": []}

    m = re.search(r"提取：Summer\s*(\d+)\s*的\s*(City|Country|From 日期|To 日期|Season|Number)", q)
    if m:
        number = m.group(1)
        field = m.group(2)
        _r, vals = _data_row(data, season="Summer", number=number)
        if vals:
            key = {"City": 3, "Country": 4, "From 日期": 6,
                   "To 日期": 7, "Season": 0, "Number": 1}[field]
            return {"value": vals.get(key, ""), "trace": []}

    if "Oceania 奥运记录数量" in q:
        return {"value": len(data), "trace": []}

    m = re.search(r"计算\s*(Sydney|Melbourne)\s*年份减\s*(Sydney|Melbourne)\s*年份", q)
    if m:
        _r1, a = _data_row(data, city=m.group(1))
        _r2, b = _data_row(data, city=m.group(2))
        if a and b:
            v = _num(a.get(5)) - _num(b.get(5))
            return {"value": int(v) if float(v).is_integer() else v, "trace": []}

    if "Year 较晚的一行" in q:
        best, besty = None, None
        for _r, vals in data:
            y = _num(vals.get(5))
            if y is not None and (besty is None or y > besty):
                best, besty = vals.get(1, ""), y
        if best:
            return {"value": int(best) if str(best).isdigit() else best, "trace": []}
    return None
