# -*- coding: utf-8 -*-
"""小学课程表（037 类）：时间 × 星期，按“周X第N节”取值。"""
from __future__ import annotations

import re

_WD = {"一": 2, "二": 3, "三": 4, "四": 5, "五": 6}
_CN = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8}


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        occ = g.occupancy()
        row0 = [(g.text_at(occ, 0, c) or "").strip() for c in range(g.col_count)]
        if g.col_count == 7 and any("课程表" in x for x in row0):
            heads = [(g.text_at(occ, 1, c) or "").strip() for c in range(2, 7)]
            if all("星期" in h for h in heads):
                return g
    return None


def _val(g, wd, period):
    occ = g.occupancy()
    col = _WD.get(wd)
    if col is None:
        return None
    for r in range(g.row_count):
        if (g.text_at(occ, r, 1) or "").strip() == "第%s节" % period:
            return (g.text_at(occ, r, col) or "").strip()
    return None


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in tuple("第%s节" % x for x in "一二三四五六七八") +
               ("上午节数", "下午节数", "可见主表的列数")):
        return None
    g = _grid(item.get("file") or "")
    if g is None:
        return None
    if "可见主表" in q and "列数" in q:
        return {"value": g.col_count, "trace": []}
    if "按表中顺序列出" in q:
        vals = []
        for m in re.finditer(r"周([一二三四五])第([一二三四五六七八])节", q):
            vals.append(_val(g, m.group(1), m.group(2)))
        if "上午节数" in q or "下午节数" in q:
            occ = g.occupancy()
            split = next((r for r in range(g.row_count)
                          if "下午" in re.sub(r"\s+", "", g.label_text(occ, r) or "")),
                         g.row_count)
            periods = [r for r in range(g.row_count)
                       if re.fullmatch(r"第[一二三四五六七八]节",
                                       (g.text_at(occ, r, 1) or "").strip())]
            if "上午节数" in q:
                vals.append(sum(1 for r in periods if r < split))
            if "下午节数" in q:
                vals.append(sum(1 for r in periods if r > split))
        if all(v is not None for v in vals):
            return {"value": vals, "trace": []}
    m = re.search(r"周([一二三四五])第([一二三四五六七八])节", q)
    if m:
        v = _val(g, m.group(1), m.group(2))
        if v is not None:
            return {"value": v, "trace": []}
    return None
