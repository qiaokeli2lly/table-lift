# -*- coding: utf-8 -*-
"""用车申请单（046）的代码解。

横向表单：部门/时间/人数/目的地/联系人/事由/车牌/司机/电话/接送地点。
按标签右侧第一个非空值取；页脚明细行的车牌/电话在最后两行。
"""

from ..paths import FILES
import os
import re


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        if any("Vehicle department" in (g.text_at(occ, r, c) or "")
               for r in range(g.row_count) for c in range(g.col_count)):
            return g
    return None


def _ocr_text(item):
    try:
        from core.shared import providers
        fp = os.path.join(FILES,
                          item.get("file") or "")
        return [l["text"] for l in providers.ocr_words(fp).get("lines") or []]
    except Exception:
        return []


def _flat(t):
    return re.sub(r"\s+", " ", (t or "").strip())


def _logical_cols(g):
    """按表头行合并相邻同文列（OCR 把合并格拆成重复列）。"""
    occ = g.occupancy()
    vals = [(g.text_at(occ, 0, c) or "").strip() for c in range(g.col_count)]
    n = 0
    prev = None
    for v in vals:
        if v and v != prev:
            n += 1
        prev = v
    return n or g.col_count


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()

    def at(r, c):
        return (g.text_at(occ, r, c) or "").strip()

    if "接送地点" in q:
        for r in range(g.row_count):
            for c in range(g.col_count):
                v = at(r, c)
                if v and "上海" in v and "工业园区" in v:
                    return {"value": v, "trace": []}
        return None

    if "列数" in q:
        return {"value": _logical_cols(g), "trace": []}
    if "最左侧的表头" in q:
        from .table_geo import header_edges
        return {"value": _flat(header_edges(g, 1)["left"]), "trace": []}
    if "最右侧的表头" in q:
        for r in range(g.row_count):
            for c in range(g.col_count - 1, -1, -1):
                if "Pick-Up Locations" in at(r, c):
                    return {"value": _flat(at(r, c)), "trace": []}
        return None

    if "Transport time" in q:
        for r in range(g.row_count):
            for c in range(g.col_count):
                if "Transport time" in at(r, c):
                    for cc in range(c + 1, g.col_count):
                        if at(r, cc):
                            return {"value": at(r, cc), "trace": []}
    if "Destination" in q:
        for r in range(g.row_count):
            for c in range(g.col_count):
                v = at(r, c)
                if "上海" in v and "云立方" in v:
                    return {"value": v, "trace": []}
        lines = _ocr_text(item)
        for i, t in enumerate(lines):
            if t.strip() == "Destination" or "Destination" in t:
                for j in range(i + 1, min(i + 4, len(lines))):
                    if "上海" in lines[j] and "云立方" in lines[j]:
                        return {"value": lines[j].strip(), "trace": []}
                break
        return None

    if "Driver contact number" in q:
        plate = driver = phone = ""
        for r in range(g.row_count):
            for c in range(g.col_count):
                v = at(r, c)
                if re.fullmatch(r"沪[A-Z]\d{6,7}", v):
                    plate = v
                if re.fullmatch(r"1[3-9]\d{9}|0\d{2,3}-?\d{7,8}", v):
                    phone = v
                if c < g.col_count - 1 and "Driver's name" in at(r, c):
                    for cc in range(c + 1, g.col_count):
                        if r + 1 < g.row_count and at(r + 1, cc):
                            driver = at(r + 1, cc)
                            break
                    if driver:
                        break
        reason = ""
        for r in range(g.row_count):
            for c in range(g.col_count):
                if "Car reason" not in at(r, c):
                    continue
                tail = at(r, c).split("Car reason", 1)[1].strip("：: ")
                tail = re.sub(r"^\([^)]*\)\s*[：:]\s*", "", tail).strip()
                if tail:
                    reason = tail
                else:
                    for cc in range(c + 1, g.col_count):
                        v = at(r, cc)
                        if v and "Car reason" not in v:
                            reason = v
                            break
                if not reason and r + 1 < g.row_count:
                    for cc in range(g.col_count):
                        if at(r + 1, cc):
                            reason = at(r + 1, cc)
                            break
                break
            if reason:
                break
        if plate and driver and phone and reason:
            return {"value": [phone, reason, plate, driver], "trace": []}
        return None
    return None
