# -*- coding: utf-8 -*-
"""设备规格表（013 类）：Item No / Item Name / Component & Specification / Notes。"""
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
        txt = " ".join((g.text_at(occ, r, c) or "")
                       for r in range(min(g.row_count, 2)) for c in range(g.col_count))
        if "Item No" in txt and "Item Name" in txt and "Notes" in txt:
            return g
    return None


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("设备名称", "主表或主区域的标题", "最右侧的表头",
                                "室外机", "制冷", "按表中顺序", "电源")):
        return None
    g = _grid(item.get("file") or "")
    if g is None:
        return None
    occ = g.occupancy()

    def at(r, c):
        return (g.text_at(occ, r, c) or "").strip()

    # 013：给定温度判断制冷能力，按 Operating temperature 的 Cooling / Outdoor 范围。
    if "室外机" in q and "制冷" in q:
        mt = re.search(r"(\d+(?:\.\d+)?)\s*(?:度|℃|°C)", q)
        if mt:
            temp = float(mt.group(1))
            cool_col = heat_col = None
            for r in range(g.row_count):
                if "Operating temperature" not in at(r, 0):
                    continue
                for c in range(1, g.col_count):
                    if "Heating" in at(r, c):
                        heat_col = c
                for c in range(1, g.col_count):
                    if c != heat_col and at(r, c):
                        cool_col = c
                break
            if cool_col is not None:
                for r in range(g.row_count):
                    if not any("Outdoor unit" in at(r, c) for c in range(g.col_count)):
                        continue
                    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", at(r, cool_col))]
                    if len(nums) >= 2:
                        return {"value": "可以" if nums[0] <= temp <= nums[-1] else "不可以",
                                "trace": []}
                    break

    # 013：按字段列值（电源/过滤网/室内机颜色/保修）。
    if "按表中顺序列出" in q and "电源" in q:
        alltxt = " ".join(at(r, c) for r in range(g.row_count) for c in range(g.col_count)).lower()

        def field_value(*keys):
            for r in range(g.row_count):
                for c in range(g.col_count):
                    t = at(r, c).lower()
                    if any(k.lower() in t for k in keys):
                        for cc in range(c + 1, g.col_count):
                            v = at(r, cc)
                            if v and v != at(r, c):
                                return v
            return ""

        power = field_value("Rated voltage", "Power supply")
        power = re.sub(r"\((\d+)\)(?=Hz)", r"\1", power)
        filt = field_value("Filter")
        color = "未提及" if "color" not in alltxt and "颜色" not in alltxt else field_value("Color", "颜色")
        warranty = ""
        for r in range(g.row_count):
            if "Warranty" not in at(r, 0):
                continue
            parts = []
            for cc in range(1, g.col_count):
                v = at(r, cc)
                if v and v not in parts:
                    parts.append(v)
            warranty = " ".join(parts)
            break
        return {"value": [power, filt, color, warranty], "trace": []}
    from .table_geo import header_edges, label_value
    if "主表或主区域的标题" in q or "设备名称" in q:
        hit = label_value(g, ["Item Name"], direction="right")
        return {"value": hit[0] if hit else "", "trace": []}
    if "最右侧的表头" in q:
        return {"value": header_edges(g, 2)["right"].split(" / ")[-1], "trace": []}
    return None
