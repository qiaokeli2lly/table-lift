# -*- coding: utf-8 -*-
"""混淆矩阵/百分比表（091 类）：Actual × Predicted，四组百分比。

表头是两层：Count / Overall Percent / Row Percent / Column Percent，
每层下再分 Fail/Pass。sections 的列路径保留了这棵树。
"""

from .table_ops import grids_for as _grids
import re

from .value import first_number as _num




def _pick(gs):
    for g in gs:
        txt = (g.caption or "") + " " + " ".join((c.text or "") for c in g.cells[:80])
        if "Predicted" in txt and "Actual" in txt and ("Count" in txt or "Row Percent" in txt):
            if g.col_count >= 9:
                return g
    return None


def _map(g):
    """返回 {(组, 叶): 列号}, 组/叶都小写去空格。"""
    from .model import TableModel
    m = TableModel(g)
    out = {}
    for c, name in m.cols.items():
        parts = [p.strip() for p in re.split(r"\s*/\s*", name or "") if p.strip()]
        if len(parts) >= 2:
            out[(parts[-2].lower(), parts[-1].lower())] = c
    return m, out


def _row(g, occ, name):
    t = name.strip().lower()
    for r in range(1, g.row_count):
        if (g.label_text(occ, r) or "").strip().lower() == t:
            return r
    return None


def _cell(g, m, colmap, row, group, leaf):
    c = colmap.get((group.lower(), leaf.lower()))
    if c is None:
        return None
    return _num(g.text_at(g.occupancy(), row, c))


def solve(item):
    q = item.get("question") or ""
    g = _pick(_grids(item))
    if g is None:
        return None
    m, colmap = _map(g)
    occ = g.occupancy()

    m1 = re.search(r"Actual (Fail|Pass) 且 Predicted (Fail|Pass) 的 (Count|Overall Percent|Row Percent|Column Percent)", q)
    if m1:
        r = _row(g, occ, "Actual " + m1.group(1)) or _row(g, occ, m1.group(1))
        v = _cell(g, m, colmap, r, m1.group(3), m1.group(2))
        if v is not None:
            return {"value": int(v) if v.is_integer() else v, "trace": []}

    m2 = re.search(r"Actual (Fail|Pass) 行的 (Row|Column) (Fail|Pass)", q)
    if m2:
        r = _row(g, occ, "Actual " + m2.group(1)) or _row(g, occ, m2.group(1))
        v = _cell(g, m, colmap, r, m2.group(2) + " Percent", m2.group(3))
        if v is not None:
            return {"value": v, "trace": []}

    if "Count 四个单元格总和" in q:
        vals = [_cell(g, m, colmap, _row(g, occ, x), "Count", y)
                for x in ("Fail", "Pass") for y in ("Fail", "Pass")]
        vals = [v for v in vals if v is not None]
        if len(vals) == 4:
            return {"value": int(sum(vals)), "trace": []}

    if "预测正确的 Count 合计" in q:
        vals = [_cell(g, m, colmap, _row(g, occ, x), "Count", x)
                for x in ("Fail", "Pass")]
        vals = [v for v in vals if v is not None]
        if len(vals) == 2:
            return {"value": int(sum(vals)), "trace": []}

    m3 = re.search(r"Actual (Fail|Pass) 行 Count 的 (Fail|Pass) 占该行总数的百分比", q)
    if m3:
        r = _row(g, occ, "Actual " + m3.group(1)) or _row(g, occ, m3.group(1))
        a = _cell(g, m, colmap, r, "Count", m3.group(2))
        b = _cell(g, m, colmap, r, "Count", "Fail")
        c = _cell(g, m, colmap, r, "Count", "Pass")
        if None not in (a, b, c) and (b + c):
            return {"value": "%.1f%%" % (a / (b + c) * 100), "trace": []}
    return None
