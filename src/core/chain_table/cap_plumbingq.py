# -*- coding: utf-8 -*-
"""立陶宛语卫生洁具流量表（2.1 Santeknikos įtaisai）。

一页左右并排子表、下面还有 1.3 子表。这里按表头签名、章节标题和数据行
定位，不再写死 3/4/9 行或 1/2/4/6 列。
"""
import re


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        for r in range(g.row_count):
            vals = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
            if "Nr" in vals and any("Vandens srautas" in v for v in vals):
                return g, r
    return None, None


def _num(t):
    t = (t or "").replace(",", ".").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    return float(m.group()) if m else None


def _fmt(v):
    if v is None:
        return None
    return int(v) if float(v).is_integer() else v


def _unit(g, hr):
    occ = g.occupancy()
    for c in range(g.col_count):
        t = (g.text_at(occ, hr, c) or "")
        m = re.search(r"l\s*/\s*min\.?", t, re.I)
        if m:
            return m.group(0).replace(" ", "")
    return ""


def _table_count(g, hr=None):
    """按并排表头段 + 下方章节表计数，不写死 1.1/1.2/1.3 字面量。"""
    from .table_geo import header_segments, section_data_row
    hrows = (int(hr) + 1) if hr is not None else 1
    segs = [s for s in header_segments(g, hrows)
            if s[1] - s[0] + 1 >= 2]
    n = len(segs)
    if section_data_row(g, "2. Mažiausias", header_rows=0) is not None:
        n += 1
    return n


def _header_value(g, row, col):
    return (g.text_at(g.occupancy(), row, col) or "").strip()


def solve(item):
    from .table_geo import (find_cols, section_data_row)
    q = item.get("question") or ""
    g, hr = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()

    def at(r, c):
        return (g.text_at(occ, r, c) or "").strip()

    def first_data_row():
        r = section_data_row(g, "1. Maksimalus", header_rows=0)
        return r if r is not None else hr + 1

    def lower_data_row():
        r = section_data_row(g, "2. Mažiausias", header_rows=0)
        return r if r is not None else g.row_count - 1

    def group_cols():
        return find_cols(g, ["Gaminį", "Gaminys", "pogrupis"],
                         header_rows=g.row_count)

    def flow_cols():
        return find_cols(g, ["Vandens srautas", "srautas"],
                         header_rows=g.row_count)

    def right_value(row, group_col):
        # 从组名列往右找第一个能解析成数字的值（1.2 中间会夹一列说明）
        for c in range(group_col + 1, g.col_count):
            v = at(row, c)
            if v and _num(v) is not None:
                return v
        return at(row, group_col + 1)

    def row_for_tab(tab):
        return lower_data_row() if tab == "1.3" else first_data_row()

    if "标题" in q:
        t = g.caption or next(((g.text_at(occ, 0, c) or "").strip()
                                for c in range(g.col_count)
                                if (g.text_at(occ, 0, c) or "").strip()), "")
        t = re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", t)
        return {"value": t, "trace": []}
    if "列数" in q:
        from .grid_sem import visible_columns
        # 左右并排时整页宽度不是单表列数；先按表头重复签名切段。
        from .table_geo import header_segments
        segs = [s for s in header_segments(g, hr + 1) if s[1] >= s[0]]
        if len(segs) > 1:
            return {"value": segs[0][1] - segs[0][0] + 1, "trace": []}
        return {"value": visible_columns(g)["col_count"], "trace": []}
    if "最左侧的表头" in q:
        return {"value": _header_value(g, hr, 0), "trace": []}
    if "最右侧的表头" in q:
        for c in range(g.col_count - 1, -1, -1):
            if at(hr, c):
                return {"value": at(hr, c), "trace": []}

    if "主要单位" in q:
        row = lower_data_row()
        groups = group_cols()
        gc = groups[0] if groups else 1
        return {"value": [at(row, gc), _fmt(_num(right_value(row, gc))),
                          _unit(g, hr), _table_count(g, hr)], "trace": []}

    m = re.search(r"(1\.[123])\s*表第一个\s*(gaminių pogrupis|水流值)", q)
    if m:
        tab, field = m.group(1), m.group(2)
        row = row_for_tab(tab)
        groups = group_cols()
        if not groups:
            return None
        # 1.1/1.3 取左子表第一组；1.2 取右子表第一组。
        idx = 1 if tab == "1.2" and len(groups) > 1 else 0
        gc = groups[idx]
        if "pogrupis" in field:
            return {"value": at(row, gc), "trace": []}
        return {"value": _fmt(_num(right_value(row, gc))), "trace": []}

    if "1.3 表第一个 gaminių pogrupis" in q:
        row = lower_data_row()
        groups = group_cols()
        gc = groups[0] if groups else 1
        return {"value": [at(row, gc), _fmt(_num(right_value(row, gc))),
                          _unit(g, hr), _table_count(g, hr)], "trace": []}
    return None
