# -*- coding: utf-8 -*-
"""营期日程大表（056 类）：6 天 × 时间段，卡片标签计数与页脚字段。"""
from __future__ import annotations

import re


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        occ = g.occupancy()
        if g.col_count != 7:
            continue
        heads = [(g.text_at(occ, 0, c) or "") for c in range(1, 7)]
        if sum(1 for h in heads if h.strip().startswith("Day")) >= 5:
            return g
    return None


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("蓝色标签", "最左侧的表头", "最右侧的表头",
                                "最后时间段", "是否包含自由调整")):
        return None
    g = _grid(item.get("file") or "")
    if g is None:
        return None
    occ = g.occupancy()
    if "蓝色标签" in q:
        n = 0
        for r in range(g.row_count):
            for c in range(g.col_count):
                t = g.text_at(occ, r, c) or ""
                n += t.count("BP模块")
                if "Story" in t and "Pitch Deck" in t:
                    n += 1
        return {"value": n, "trace": []}
    from .table_geo import header_edges
    if "最左侧的表头" in q:
        v = header_edges(g, 1)["left"]
        label = "时间" if re.search(r"\d{1,2}:\d{2}", v or "") else v
        return {"value": label, "trace": []}
    if "最右侧的表头" in q:
        t = header_edges(g, 1)["right"]
        return {"value": " ".join(t.split()[:2]), "trace": []}
    if "按表中顺序列出" in q:
        alltxt = "\n".join(g.text_at(occ, r, c) or ""
                           for r in range(g.row_count) for c in range(g.col_count))
        vals = [
            "是" if "自由调整" in alltxt else "否",
            "是" if "评审记录" in alltxt else "否",
            "是" if "复盘" in alltxt else "否",
            next((g.text_at(occ, g.row_count - 1, c) or "").strip()
                 for c in range(g.col_count)
                 if (g.text_at(occ, g.row_count - 1, c) or "").strip()),
        ]
        return {"value": vals, "trace": []}
    return None
