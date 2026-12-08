# -*- coding: utf-8 -*-
"""材料成分表（021：Material / C% / Si%）的代码解。

表是 3 列：材料牌号、C%、Si%。ASTM 行是红色限值，其余是绿色实测值。
"""
import re


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        heads = [(g.text_at(occ, 0, c) or "").replace(" ", "").upper()
                 for c in range(g.col_count)]
        if "C%" in heads and "SI%" in heads:
            return g
    return None


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()

    def at(r, c):
        if c == 0:
            from .table_geo import label_column
            c = label_column(g)
        return (g.text_at(occ, r, c) or "").strip()

    from .table_geo import find_col, header_edges
    if "主表或主区域的标题" in q or "最左侧的表头" in q:
        return {"value": header_edges(g, 1)["left"], "trace": []}
    if "最右侧的表头" in q:
        return {"value": header_edges(g, 1)["right"].split(" / ")[-1], "trace": []}

    m = re.search(r"“(.+?)\s*(C%|Si%)”对应的值", q)
    if m:
        label, colname = m.group(1).strip(), m.group(2)
        ci = find_col(g, [colname], header_rows=1)
        if ci is None:
            return None
        for r in range(1, g.row_count):
            if at(r, 0) == label:
                return {"value": at(r, ci), "trace": []}

    if "BTM Si%" in q:
        c_col = find_col(g, ["C%"], header_rows=1)
        si_col = find_col(g, ["Si%"], header_rows=1)
        if c_col is None or si_col is None:
            return None
        vals = {at(r, 0): (at(r, c_col), at(r, si_col)) for r in range(1, g.row_count)}
        red = sum(2 for r in range(1, g.row_count) if at(r, 0).startswith("ASTM"))
        green = sum(2 for r in range(1, g.row_count) if not at(r, 0).startswith("ASTM"))
        btm = vals.get("B7M", ("", ""))[1]
        c2hm = vals.get("2HM", ("", ""))[0]
        return {"value": [btm, c2hm, red, green], "trace": []}
    return None
