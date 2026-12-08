# -*- coding: utf-8 -*-
"""通用集水区减流表能力：Catchment × Year/Rainfall/Published/Estimated。

从 `table5q` 抽出的解题方法；表头列由 `_idx` 识别，行名/比较对象从题面解析，
不写死 Redhill/Cathedral Peak 等 catchment 名称。`table5q` 保留为薄包装。
"""
from __future__ import annotations

import re


def _grid(item):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(item.get("file") or "")
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 8 or g.col_count < 6:
            continue
        occ = g.occupancy()
        if (g.text_at(occ, 0, 0) or "").strip() != "Catchment":
            continue
        if "Rainfall" in (g.text_at(occ, 0, 2) or ""):
            return g
    return None


def _idx(g):
    """表头列索引：Year/Rainfall/Published total/Published low/Estimated。"""
    occ = g.occupancy()
    out = {}
    for c in range(g.col_count):
        h0 = (g.text_at(occ, 0, c) or "").strip().lower()
        h1 = (g.text_at(occ, 1, c) or "").strip().lower()
        if h0 == "year":
            out["year"] = c
        elif "rainfall" in h0:
            out["rainfall"] = c
        elif "total flow" in h0:
            out["total"] = c
        elif "low flow" in h0:
            out["low"] = c
        elif "estimated" in h0 or "estimated" in h1:
            out["est"] = c
    return out


def _rows(g):
    out = {}
    for r in range(3, g.row_count):
        lab = (g.text_at(g.occupancy(), r, 0) or "").strip()
        if lab:
            vals = [(g.text_at(g.occupancy(), r, c) or "").strip() for c in range(g.col_count)]
            out[lab] = (r, vals)
    return out


def _num(s):
    m = re.search(r"-?\d+(?:\.\d+)?", (s or "").replace(",", ""))
    return float(m.group()) if m else None


def _row_by_name(rows, name):
    name = (name or "").strip().lower()
    for lab, item in rows.items():
        if lab.lower() == name or name in lab.lower():
            return item
    return None


def solve(item, grids=None):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    rows = _rows(g)
    idx = _idx(g)
    if "表头行结构" in q:
        # 结构应由 Grid 表头树生成；这里不写死 2×7。
        return None

    if "Average reduction" in q and "Estimated total" in q:
        for r in range(g.row_count):
            t = " ".join((g.text_at(g.occupancy(), r, c) or "") for c in range(min(3, g.col_count)))
            if "Average reduction" in t:
                raw = g.text_at(g.occupancy(), r, idx.get("est")) if "est" in idx else ""
                parts = (raw or "").split()
                if len(parts) >= 2:
                    return {"value": [int(_num(parts[0])), int(_num(parts[1]))], "trace": []}

    m = re.search(r"提取[:：]\s*(.+?)\s*的\s*Rainfall", q)
    if m:
        row = _row_by_name(rows, m.group(1))
        if row and "rainfall" in idx:
            v = re.sub(r"\(C(\d+)\)", r"(+\1)", row[1][idx["rainfall"]])
            return {"value": v, "trace": []}

    m = re.search(r"计算\s*(.+?)\s*的\s*Published total flow reduction\s*与\s*Estimated total flow reduction\s*的差值", q)
    if m:
        row = _row_by_name(rows, m.group(1))
        if row and "total" in idx and "est" in idx:
            a = _num(row[1][idx["total"]])
            b = _num((row[1][idx["est"]] or "").split()[0])
            if None not in (a, b):
                return {"value": int(a - b), "trace": []}

    if "Published low flow reduction" in q and "最高" in q and "low" in idx:
        best = None
        for name, (_, vals) in rows.items():
            v = _num(vals[idx["low"]])
            if v is not None and (best is None or v > best[1]):
                best = (name, v)
        if best:
            return {"value": best[0], "trace": []}

    m = re.search(r"计算\s*(.+?)\s*和\s*(.+?)\s*的\s*Estimated total flow reduction\s*平均值", q)
    if m:
        a = _row_by_name(rows, m.group(1))
        b = _row_by_name(rows, m.group(2))
        if a and b and "est" in idx:
            va = _num((a[1][idx["est"]] or "").split()[0])
            vb = _num((b[1][idx["est"]] or "").split()[0])
            if None not in (va, vb):
                return {"value": round((va + vb) / 2, 2), "trace": []}

    # 单 catchment 指标
    for name, (r, vals) in rows.items():
        if name.lower() in q.lower():
            if "Year" in q and "year" in idx:
                v = _num(vals[idx["year"]])
                return {"value": int(v) if v is not None else vals[1], "trace": []}
            if "Rainfall" in q and "rainfall" in idx:
                v = re.sub(r"\(C(\d+)\)", r"(+\1)", vals[idx["rainfall"]])
                return {"value": v, "trace": []}
            if "Published total" in q and "total" in idx:
                v = _num(vals[idx["total"]])
                return {"value": int(v) if v is not None else vals[3], "trace": []}
            if "Published low" in q and "low" in idx:
                v = _num(vals[idx["low"]])
                return {"value": int(v) if v is not None else vals[4], "trace": []}
            if "Estimated" in q and "total" in q and "est" in idx:
                v = _num((vals[idx["est"]] or "").split()[0])
                return {"value": int(v) if v is not None else vals[5], "trace": []}
            if "Estimated" in q and "low" in q and "est" in idx:
                parts = (vals[idx["est"]] or "").split()
                v = _num(parts[1]) if len(parts) > 1 else None
                return {"value": int(v) if v is not None else vals[5], "trace": []}
    return None
