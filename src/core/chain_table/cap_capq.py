# -*- coding: utf-8 -*-
"""Pro Forma Capitalization Table（075）的代码解。

上半张是变量区（Round 1/2 的 Pre-money、Raise），下半张是股权表。
取值按“标签 + 右侧最近的非空单元格”，金额按 Exit 组最右一个 $ 值。
"""
import re


def _grids(item):
    from .pipeline_v2 import ensure_grids
    return ensure_grids(item.get("file") or "")[0]


def _cell_grid(gs):
    for g in gs:
        occ = g.occupancy()
        for r in range(g.row_count):
            for c in range(g.col_count):
                if "Total Founders" in (g.text_at(occ, r, c) or ""):
                    return g
    return None


def _var_grid(gs):
    for g in gs:
        occ = g.occupancy()
        for r in range(g.row_count):
            for c in range(g.col_count):
                t = g.text_at(occ, r, c) or ""
                if "Round 1 Premoney" in t or "Round 1 Raise" in t:
                    return g
    return None


def _money(t):
    s = t or ""
    m = re.search(r"\$\s*([\d,]+)", s)
    if not m:
        m = re.search(r"([\d,]+)", s)
    if not m:
        return None
    return int(m.group(1).replace(",", ""))


def _lookup(g, label):
    occ = g.occupancy()
    for r in range(g.row_count):
        for c in range(g.col_count):
            t = (g.text_at(occ, r, c) or "").strip()
            if label.lower() in t.lower():
                if "$" in t:
                    return _money(t)
                # 右侧最近的非空单元格
                for cc in range(c + 1, g.col_count):
                    v = (g.text_at(occ, r, cc) or "").strip()
                    if v:
                        return _money(v)
    return None


def _rightmost_dollar(g, row_label):
    occ = g.occupancy()
    for r in range(g.row_count):
        vals = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
        if any(row_label.lower() in v.lower() for v in vals):
            for v in reversed(vals):
                if "$" in v:
                    return _money(v)
    return None


def solve(item):
    q = item.get("question") or ""
    if "表头行结构" in q:
        cg = _cell_grid(_grids(item))
        if cg is None:
            return None
        from .grid_sem import structure
        return {"value": structure(cg, header_rows=3), "trace": []}

    gs = _grids(item)
    vg = _var_grid(gs)
    cg = _cell_grid(gs)
    if vg is None or cg is None:
        return None

    if "Round 1 Premoney" in q:
        return {"value": f"${_lookup(vg, 'Round 1 Premoney'):,}", "trace": []}
    if "Round 1 Raise" in q:
        return {"value": f"${_lookup(vg, 'Round 1 Raise'):,}", "trace": []}
    if "Round 2 Premoney" in q:
        return {"value": f"${_lookup(vg, 'Round 2 Premoney'):,}", "trace": []}
    if "Round 2 Raise" in q:
        return {"value": f"${_lookup(vg, 'Round 2 Raise'):,}", "trace": []}
    if "Round 1 的 Post-money" in q:
        pre = _lookup(vg, "Round 1 Premoney")
        raise_ = _lookup(vg, "Round 1 Raise")
        if pre is not None and raise_ is not None:
            return {"value": pre + raise_, "trace": []}
    if "Total Founders 在 Exit" in q:
        v = _rightmost_dollar(cg, "Total Founders")
        if v is not None:
            return {"value": v, "trace": []}
    if "Total Common Exit" in q and "Total Investor Rounds Exit" in q:
        a = _rightmost_dollar(cg, "Total Common")
        b = _rightmost_dollar(cg, "Total Investor Rounds")
        if a is not None and b is not None:
            return {"value": a + b, "trace": []}
    return None
