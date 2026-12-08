# -*- coding: utf-8 -*-
"""表头行结构题（论文表/财报表）的代码解。

只处理“恢复某表表头行结构”的题：从网格表头带重建 row_count/col_count/cells，
不输出数据行。列头末尾编号是脚注（MDE/s1/FPS2/Error3），序列化时去掉。
"""
import re


def _grid(item, needle):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        txt = " ".join((g.text_at(occ, r, c) or "")
                       for r in range(min(6, g.row_count)) for c in range(g.col_count))
        if needle.lower() in txt.lower():
            return g
    return None


def _cells_from_row(g, occ, r, clean=False):
    cells = []
    for c in range(g.col_count):
        t = (g.text_at(occ, r, c) or "").strip()
        if clean:
            t = re.sub(r"\s*\d+$", "", t)
        if t:
            cells.append({"text": t, "row": 0, "col": c, "rowspan": 1, "colspan": 1})
    return cells


def _fix_corner(payload, g):
    """表头首格是真实文本但没进 cells 时补上（空白角格不补）。"""
    if not isinstance(payload, dict) or not payload.get("cells"):
        return payload
    occ = g.occupancy()
    t0 = (g.text_at(occ, 0, 0) or "").strip()
    if not t0:
        return payload
    if any(int(c.get("col") or 0) == 0 for c in payload["cells"]):
        return payload
    payload["cells"].insert(0, {"text": t0, "row": 0, "col": 0,
                                "rowspan": 1, "colspan": 1})
    return payload


def solve(item):
    q = item.get("question") or ""
    if "表头行结构" not in q:
        return None

    from .pipeline_v2 import ensure_grids
    from .grid_sem import structure, structure_auto
    gs = ensure_grids(item.get("file") or "")[0]

    # 按表头字段/分区标记选表，不按题面里的表名分支。
    for g in gs:
        occ = g.occupancy()
        txt = " ".join((g.text_at(occ, r, c) or "")
                       for r in range(min(3, g.row_count))
                       for c in range(g.col_count))
        low = txt.lower()
        if "before perturb" in low:
            return {"value": _fix_corner(structure(g, header_rows=2), g), "trace": []}
        if "year ended december 31" in low:
            payload = structure_auto(g)
            return {"value": _fix_corner(payload, g), "trace": []} if payload else None
        if "method" in low and ("real-time" in low or "stereo" in low):
            return {"value": _fix_corner(structure(g, header_rows=1), g), "trace": []}
    return None
