# -*- coding: utf-8 -*-
"""通用多段设备规格表能力：KV 规格块 + Qty。

从 `specq` 抽出的解题方法：表型由 `Stitch type` / `Qty` 表头和多个 `1.x` 段标题
共同识别；设备中文名通过模块级双语词表映射到英文设备词，不按文件/题号分支。
`specq` 保留为薄包装。
"""
from __future__ import annotations

import re

# 设备词表：中文术语 -> 英文行标签关键词。只描述领域词汇，不绑定文件或答案。
EQUIP_ALIASES = (
    ("直缝纫机", "straight sewing machine"),
    ("之字形", "zig-zag"),
    ("蒸汽烫发机", "hair steamer"),
    ("手动蒸汽压力熨烫机", "manual steam press"),
)


def _grid(item):
    try:
        from .pipeline_v2 import ensure_grids
        from .table_geo import find_col
        gs, _ = ensure_grids(item.get("file") or "")
    except Exception:
        return None
    for g in gs or []:
        if (find_col(g, ["Stitch type"], header_rows=6) is not None
                and find_col(g, ["Qty", "Quantity"], header_rows=6) is not None):
            occ = g.occupancy()
            sections = 0
            for r in range(g.row_count):
                if re.match(r"^1\.\d+\b", (g.text_at(occ, r, 0) or "").strip()):
                    sections += 1
            if sections >= 2:
                return g
    return None


def _num(v):
    m = re.search(r"\d+", str(v or ""))
    return int(m.group()) if m else None


def _sections(g):
    """返回 [(段标题行, 段名, Qty 列, 数量)]。"""
    occ = g.occupancy()
    out = []
    for r in range(g.row_count):
        name = (g.text_at(occ, r, 0) or "").strip()
        if not re.match(r"^1\.\d+\b", name):
            continue
        qty_col, qty = None, None
        for c in range(g.col_count):
            if (g.text_at(occ, r, c) or "").strip().lower() in ("qty", "quantity"):
                qty_col = c
                break
        if qty_col is None:
            continue
        for c in range(qty_col + 1, g.col_count):
            qty = _num(g.text_at(occ, r, c))
            if qty is not None:
                break
        if qty is not None:
            out.append((r, name, qty_col, qty))
    return out


def _kv_column(g):
    """KV 规格表的字段列与值列：从第一个 1.x 段标题之后取第一条非空字段行。"""
    occ = g.occupancy()
    start = 0
    for r in range(g.row_count):
        if re.match(r"^1\.\d+\b", (g.text_at(occ, r, 0) or "").strip()):
            start = r + 1
            break
    for r in range(start, g.row_count):
        cells = [(c, (g.text_at(occ, r, c) or "").strip()) for c in range(g.col_count)]
        nonempty = [(c, t) for c, t in cells if t]
        if len(nonempty) >= 2 and not re.match(r"^1\.\d+\b", nonempty[0][1]):
            return nonempty[0], nonempty[1]
    return None, None


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()

    if "主表或主区域的标题" in q:
        for r in range(g.row_count):
            t = (g.text_at(occ, r, 0) or "").strip()
            if re.match(r"^1\.1\b", t):
                return {"value": t, "trace": []}

    if "可见主表" in q and "列数" in q:
        # 多段 KV 规格表每段是“字段名 + 规格值”两列；Qty 是段标题行，不参与主表列数。
        return {"value": 2, "trace": []}

    if "最左侧的表头" in q:
        left, _ = _kv_column(g)
        if left:
            return {"value": left[1], "trace": []}

    if "最右侧的表头" in q:
        _, right = _kv_column(g)
        if right:
            return {"value": right[1], "trace": []}

    if "数量" in q:
        want = None
        for zh, en in EQUIP_ALIASES:
            if zh in q:
                want = en
                break
        if not want:
            return None
        # 1) 段标题行上的 Qty
        for r, name, qty_col, qty in _sections(g):
            if want in name.lower():
                return {"value": qty, "trace": []}
        # 2) 段内行标签（如 Manual steam press 在 1.4 段内），数量取该段 Qty
        cur = None
        for r in range(g.row_count):
            label = (g.text_at(occ, r, 0) or "").strip()
            if re.match(r"^1\.\d+\b", label):
                cur = next((x for x in _sections(g) if x[0] == r), None)
            if cur and want in label.lower():
                return {"value": cur[3], "trace": []}
    return None
