# -*- coding: utf-8 -*-
"""因子设计表（038 类）：Factor / Complete name / Coded name / Levels。

pipe 的列路径是「Factor / Complete name」「Levels / Range / -1 / 0 / 1」，
本模块负责把因子行、水平值和第二张吸附剂表拆开。
"""

from .table_ops import grids_for as _grids
import re

from .grid_sem import visible_columns


def _num(v):
    m = re.search(r"-?[\d.]+", str(v or "").replace(",", ""))
    return float(m.group()) if m else None




def _first(gs):
    for g in gs:
        txt = " ".join((c.text or "") for c in g.cells[:40])
        if "Factor" in txt and "Levels" in txt:
            return g
    return None


def _ads(gs):
    for g in gs:
        txt = " ".join((c.text or "") for c in g.cells[:40])
        if "Adsorbent" in txt and ("pore volume" in txt or "particle size" in txt):
            return g
    return None


def _clean(v):
    return re.sub(r"\s*\n\s*", "", str(v or "")).strip()


def solve(item):
    q = item.get("question") or ""
    gs = _grids(item)
    g = _first(gs)
    if g is None:
        return None
    occ = g.occupancy()
    rows = []
    for r in range(1, g.row_count):
        name = _clean(g.label_text(occ, r))
        if name:
            rows.append((r, name))

    from .table_geo import first_text
    if "主表或主区域的标题" in q:
        return {"value": first_text(g).split(" / ")[0], "trace": []}

    if "最左侧的表头" in q:
        return {"value": first_text(g, row=0).split(" / ")[0], "trace": []}
    if "最右侧的表头" in q:
        for c in range(g.col_count - 1, -1, -1):
            v = _clean(g.text_at(occ, 0, c))
            if v:
                return {"value": v.split(" / ")[-1], "trace": []}
        return None
    if "可见主表" in q and "列数" in q:
        # 物理 Grid 和多表切分可能列数不同；取能覆盖更完整表头的那个。
        from .pipeline_v2 import ensure_grids
        cands = [g] + list(ensure_grids(item.get("file") or "")[0] or [])
        best = max(cands, key=lambda x: visible_columns(x)["col_count"])
        return {"value": visible_columns(best)["col_count"], "trace": []}

    m = re.search(r"x\s*[₃3]\s*对应的因子名称", q)
    if m:
        for r, name in rows:
            if _clean(g.text_at(occ, r, 1)) in ("x3", "x₃"):
                return {"value": name.replace("⁻¹", "−1"), "trace": []}

    m = re.search(r"提取“(.+?)\s*levels”对应的值", q)
    if m:
        key = m.group(1).strip().lower()
        for r, name in rows:
            if key in name.lower():
                vals = [_clean(g.text_at(occ, r, c)) for c in range(2, 6)]
                vals = [v for v in vals if v]
                return {"value": "; ".join(vals), "trace": []}

    if "HCMRM total pore volume" in q:
        for a in gs:
            txt = " ".join((c.text or "") for c in a.cells[:60])
            if "Adsorbent" not in txt or "pore volume" not in txt.lower():
                continue
            ao = a.occupancy()
            pore = size = None
            for r in range(a.row_count):
                for c in range(a.col_count):
                    lab = _clean(a.text_at(ao, r, c)).lower()
                    if "total pore volume" in lab:
                        pore = _num(a.text_at(ao, r + 1, c)) if r + 1 < a.row_count else _num(a.text_at(ao, r, c + 1))
                        if pore is None:
                            pore = _num(a.text_at(ao, r, c + 1))
                    if "average particle size" in lab:
                        size = _num(a.text_at(ao, r + 1, c)) if r + 1 < a.row_count else _num(a.text_at(ao, r, c + 1))
                        if size is None:
                            size = _num(a.text_at(ao, r, c + 1))
            if pore is not None and size is not None:
                coded = "Coded name"
                for c in range(g.col_count):
                    if "Coded name" in _clean(g.text_at(occ, 0, c)):
                        coded = "Coded name"
                        break
                nfac = sum(1 for r, _ in rows
                           if re.fullmatch(r"x\s*[₀-₉0-9]+", _clean(g.text_at(occ, r, 1))))
                return {"value": [pore, size, coded, nfac], "trace": []}
        return None
    return None
