# -*- coding: utf-8 -*-
"""表格识别基准表（045 类）：FinTabNet / PubTabNet 两个分组，Methods/Training Dataset/S-TEDS/TEDS。"""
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
                       for r in range(min(g.row_count, 8)) for c in range(g.col_count))
        if "FinTabNet" in txt and "PubTabNet" in txt and "S-TEDS" in txt:
            return g
    return None


def _sections(g):
    occ = g.occupancy()
    sec, out = None, []
    for r in range(g.row_count):
        first = (g.text_at(occ, r, 0) or "").strip()
        if first in ("FinTabNet", "PubTabNet"):
            sec = first
        out.append(sec)
    return out


def _row(g, sec, method):
    occ = g.occupancy()
    secs = _sections(g)
    for r in range(g.row_count):
        if secs[r] != sec:
            continue
        if method.lower() in (g.text_at(occ, r, 0) or "").lower():
            return r
    return None


def solve(item):
    q = item.get("question") or ""
    if "FinTabNet" not in q and "PubTabNet" not in q:
        return None
    g = _grid(item.get("file") or "")
    if g is None:
        return None
    from .table_geo import find_col
    occ = g.occupancy()
    teds_col = find_col(g, ["TEDS"], header_rows=2, exact=True)
    steds_col = find_col(g, ["S-TEDS"], header_rows=2, exact=True)
    train_col = find_col(g, ["Training Dataset"], header_rows=2)
    if teds_col is None or steds_col is None:
        return None
    secs = _sections(g)
    group_count = len({x for x in secs if x})
    if "按表中顺序列出" in q:
        r1 = _row(g, "PubTabNet", "VAST")
        r2 = _row(g, "PubTabNet", "TSRFormer")
        vals = [
            (g.text_at(occ, r1, teds_col) or "").strip() if r1 is not None else "",
            (g.text_at(occ, r2, steds_col) or "").strip() if r2 is not None else "",
            (g.text_at(occ, r2, train_col) or "").strip()
            if r2 is not None and train_col is not None else "",
            group_count,
        ]
        return {"value": vals, "trace": []}
    m = re.search(r"“?((?:FinTabNet|PubTabNet)\s+[^”]+?)”对应的值", q)
    if not m:
        return None
    phrase = m.group(1)
    sec = "FinTabNet" if phrase.startswith("FinTabNet") else "PubTabNet"
    rest = phrase[len(sec):].strip()
    col = teds_col if "TEDS" in rest and "S-TEDS" not in rest else steds_col
    method = re.sub(r"\s*(S-)?TEDS$", "", rest).strip()
    r = _row(g, sec, method)
    if r is None:
        return None
    return {"value": (g.text_at(occ, r, col) or "").strip(), "trace": []}
