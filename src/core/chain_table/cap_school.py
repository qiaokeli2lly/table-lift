# -*- coding: utf-8 -*-
"""通用“学校/班级”两级表能力：学校列空白继承、班级行、Strength/Sports。

从 `schoolq` 抽出的解题方法，触发只依赖表头 SCHOOL/BOARD/CLASSES 和两级行结构，
不依赖 ABC/XYZ 前缀或文件名。`schoolq` 保留为薄包装。
"""
from __future__ import annotations

import re

from .table_geo import find_col


def _grid(item, grids=None):
    if grids is None:
        from .pipeline_v2 import ensure_grids
        grids = ensure_grids(item.get("file") or "")[0]
    for g in grids:
        if find_col(g, ["SCHOOL"], header_rows=1) is not None and \
                find_col(g, ["BOARD"], header_rows=1) is not None:
            return g
    return None


def _rows(g):
    occ = g.occupancy()
    school = ""
    out = []
    for r in range(g.row_count):
        vals = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
        if vals[0]:
            school = vals[0]
        cls = vals[2] if len(vals) > 2 else ""
        if re.fullmatch(r"(XII|XI|IX|X|VIII|VII|VI|V|IV|III|II|I)", cls or ""):
            out.append({"school": school, "board": vals[1], "cls": cls,
                        "strength": vals[3] if len(vals) > 3 else "",
                        "sports": vals[4] if len(vals) > 4 else ""})
    return out


def _same_school(a, b):
    return re.sub(r"\s+", " ", (a or "").strip()).lower() == \
        re.sub(r"\s+", " ", (b or "").strip()).lower()


def solve(item, grids=None):
    q = item.get("question") or ""
    g = _grid(item, grids)
    if g is None:
        return None
    rows = _rows(g)

    def num(x):
        m = re.search(r"\d+", str(x or ""))
        return int(m.group()) if m else None

    ask = q.split("：")[-1] if "：" in q else q

    if "表头行结构" in q:
        from .grid_sem import detect_header_rows, structure_rows
        return {"value": structure_rows(g, detect_header_rows(g)), "trace": []}

    if "的 Board" in ask:
        m = re.search(r"(.+?)\s*的 Board", ask)
        if m:
            for r in rows:
                if _same_school(r["school"], m.group(1)):
                    return {"value": r["board"], "trace": []}

    m = re.search(r"(.+?)\s+(XII|XI|IX|X|VIII|VII|VI|V|IV|III|II|I)\s*的\s*(Strength|Sports)", ask)
    if m:
        school, cls, field = m.group(1).strip(), m.group(2), m.group(3)
        for r in rows:
            if _same_school(r["school"], school) and r["cls"] == cls:
                v = r["strength"] if field == "Strength" else r["sports"]
                return {"value": num(v) if field == "Strength" else v, "trace": []}

    m = re.search(r"计算\s*(.+?)\s*(两个|三个)班级的\s*Strength\s*合计", q)
    if m:
        school = m.group(1).strip()
        vals = [num(r["strength"]) for r in rows if _same_school(r["school"], school)]
        return {"value": sum(v for v in vals if v is not None), "trace": []}

    if "Strength 最大的学校和班级" in q:
        best = max(rows, key=lambda r: num(r["strength"]) or -1)
        return {"value": f"{best['school']} {best['cls']}", "trace": []}
    return None
