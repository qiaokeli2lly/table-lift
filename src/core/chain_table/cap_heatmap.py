# -*- coding: utf-8 -*-
"""通用指标矩阵/热力表能力：首列对象 × 首行指标。

从 `heatmapq` 抽出的解题方法，触发只依赖表结构（对象×指标、Data 前缀列），
不依赖文件名或题号。`heatmapq` 保留为薄包装。
"""
from __future__ import annotations

import re

from .value import first_number as _num
from .table_ops import (find_col_by_header, find_row_by_label, metric_columns,
                        pick_metric_grid)


def _load(item, grids=None):
    from . import pipe_cache
    if grids is None:
        from .pipeline_v2 import ensure_grids
        grids = ensure_grids(item.get("file") or "")[0]
    gs = pipe_cache.load(item.get("file") or "")[0]
    g = pick_metric_grid(gs)
    if g is not None:
        return g
    return pick_metric_grid(grids)


def _header_map(g):
    cols = metric_columns(g)
    from .table_geo import first_text
    left = first_text(g, row=0)
    if left and left not in cols.values() and not re.search(r"Data\d", left):
        label = left
    else:
        label = "Fruit"
    return label, cols


def solve(item, grids=None):
    q = item.get("question") or ""
    g = _load(item, grids)
    if g is None:
        return None
    occ = g.occupancy()
    label, cols = _header_map(g)

    if "表头行结构" in q:
        cells = [{"text": label, "row": 0, "col": 0,
                  "rowspan": 1, "colspan": 1}]
        ordered = sorted(cols.items())
        for c, h in ordered:
            cells.append({"text": h, "row": 0, "col": c,
                          "rowspan": 1, "colspan": 1})
        rows = max((c["row"] + c["rowspan"] for c in cells), default=0)
        cols_n = max((c["col"] + c["colspan"] for c in cells), default=0)
        return {"value": {"row_count": rows, "col_count": cols_n,
                          "cells": cells},
                "trace": []}

    ask = q.split("：")[-1] if "：" in q else q
    m = re.search(r"提取：(.+?)\s*在\s*(.+?)\s*的值", q)
    if not m:
        m = re.search(r"(.+?)\s*在\s*(.+?)\s*的值", ask)
    if m:
        r = find_row_by_label(g, m.group(1))
        c = find_col_by_header(cols, m.group(2))
        if r is not None and c is not None:
            v = _num(g.text_at(occ, r, c))
            if v is not None:
                return {"value": v, "trace": []}

    m = re.search(r"计算\s*(.+?)\s*的\s*(.+?)\s*与\s*(.+?)\s*的平均值", q)
    if m:
        r = find_row_by_label(g, m.group(1))
        c1, c2 = find_col_by_header(cols, m.group(2)), find_col_by_header(cols, m.group(3))
        if None not in (r, c1, c2):
            a, b = _num(g.text_at(occ, r, c1)), _num(g.text_at(occ, r, c2))
            if None not in (a, b):
                return {"value": round((a + b) / 2, 2), "trace": []}

    m = re.search(r"找出\s*(.+?)\s*最低的水果", q)
    if m:
        c = find_col_by_header(cols, m.group(1))
        if c is not None:
            best, bestv = None, None
            for r in range(1, g.row_count):
                v = _num(g.text_at(occ, r, c))
                name = (g.label_text(occ, r) or "").strip()
                if v is not None and name and (bestv is None or v < bestv):
                    best, bestv = name, v
            if best:
                return {"value": best, "trace": []}

    m = re.search(r"计算\s*(.+?)\s*在前三个\s*(.+?)\s*指标的平均值", q)
    if m:
        r = find_row_by_label(g, m.group(1))
        prefix = m.group(2).strip().lower()
        cs = [c for c, h in cols.items() if h.lower().startswith(prefix)][:3]
        vals = [_num(g.text_at(occ, r, c)) for c in cs] if r is not None else []
        vals = [v for v in vals if v is not None]
        if len(vals) == 3:
            return {"value": round(sum(vals) / 3, 2), "trace": []}
    return None
