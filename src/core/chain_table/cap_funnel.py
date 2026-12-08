# -*- coding: utf-8 -*-
"""通用漏斗管理计划表能力：Account Manager × 指标，含 Shortfall/Surplus。

从 `funnelq` 抽出的解题方法，触发只依赖表内容（SHORTFALL/Rework/Account Manager），
不依赖文件名或题号。`funnelq` 保留为薄包装。
"""
from __future__ import annotations

import re

from .table_ops import grids_for as _grids
from .value import first_number as _num


def _pick(gs):
    for g in gs:
        txt = " ".join((c.text or "") for c in g.cells[:100])
        if ("SHORTFALL" in txt and "Rework" in txt) or ("Account Manager" in txt and "Contracts Generated" in txt):
            return g
    return None


def _colmap(g):
    from .model import TableModel
    m = TableModel(g)
    out = {}
    occ = g.occupancy()
    for c in range(g.col_count):
        raw = (g.text_at(occ, 0, c) or "").strip()
        parts = [p.strip() for p in re.split(r"\s*/\s*", raw) if p.strip()]
        if parts:
            out[parts[-1].lower()] = c
    return m, out


def _row(g, occ, name):
    t = re.sub(r"\s+", " ", name.strip().lower())
    for r in range(1, g.row_count):
        if re.sub(r"\s+", " ", (g.label_text(occ, r) or "").strip().lower()) == t:
            return r
    return None


def _norm(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (s or "").lower())


def _col(cols, name):
    t = _norm(name)
    for k, c in cols.items():
        kk = _norm(re.sub(r"\([^)]*\)", "", k))
        if kk == t:
            return c
    for k, c in cols.items():
        kk = _norm(re.sub(r"\([^)]*\)", "", k))
        if t and (t in kk or kk in t):
            return c
    return None


def _cell(g, cols, row, name):
    c = _col(cols, name)
    if c is None or row is None:
        return None
    return g.text_at(g.occupancy(), row, c)


def _numcell(g, cols, row, name):
    return _num(_cell(g, cols, row, name))


def solve(item, grids=None):
    q = re.sub(r"[。.]$", "", (item.get("question") or "").strip())
    g = _pick(_grids(item))
    if g is None:
        return None
    m, cols = _colmap(g)
    occ = g.occupancy()

    if "表头行结构" in q:
        # 结构由 Grid 表头树生成；这里不写死 schema。
        return None

    if re.search(r"提取：Account Manager\s*$", q):
        for c in sorted(m.cols):
            name = m.cols[c] or ""
            parts = [p.strip() for p in re.split(r"\s*/\s*", name) if p.strip()]
            if len(parts) >= 2 and parts[0] and parts[0] != "Account Manager":
                return {"value": parts[0], "trace": []}
        return None

    m1 = re.search(r"提取：(.+?)\s*行\s*(.+?)\s*$", q)
    if m1:
        r = _row(g, occ, m1.group(1))
        cell = _cell(g, cols, r, m1.group(2))
        if cell is not None:
            v = _num(cell)
            if v is not None and "%" not in cell:
                return {"value": int(v) if v.is_integer() else v, "trace": []}
            return {"value": cell.strip(), "trace": []}

    m2 = re.search(r"提取：Individual Best Average 的 (.+?)\s*[。.]?$", q)
    if m2:
        r = _row(g, occ, "Individual Best Average")
        cell = _cell(g, cols, r, m2.group(1))
        if cell is not None:
            return {"value": cell.strip(), "trace": []}

    m3 = re.search(r"计算 Rework 行 (.+?) 与 (.+?) 的乘积", q)
    if m3:
        r = _row(g, occ, "Rework")
        a = _numcell(g, cols, r, m3.group(1))
        b = _numcell(g, cols, r, m3.group(2))
        if None not in (a, b):
            return {"value": round(a * b, 2), "trace": []}

    m4 = re.search(r"计算 Rework 行 (.+?) 减 (.+?)\s*行\s*(.+?)\s*[。.]?$", q)
    if m4:
        a = _numcell(g, cols, _row(g, occ, "Rework"), m4.group(1))
        b = _numcell(g, cols, _row(g, occ, m4.group(2)), m4.group(3))
        if None not in (a, b):
            return {"value": int(a - b) if float(a - b).is_integer() else a - b, "trace": []}

    if "Rework 行是否达到正向 surplus" in q:
        v = _numcell(g, cols, _row(g, occ, "Rework"), "SHORTFALL / SURPLUS")
        if v is not None:
            return {"value": "是" if v > 0 else "否", "trace": []}
    return None
