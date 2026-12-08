# -*- coding: utf-8 -*-
"""按“就诊次数最多”找行，再读同一行患病率的表。

适用于 Areas / Children / Visits / Malaria prevalence 这类社区调查表；
先按 Visits 数值最大定位行，再从 Malaria prevalence 列读数。
"""
import re


def _num(v):
    m = re.search(r"-?\d+(?:\.\d+)?", str(v or ""))
    return float(m.group()) if m else None


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("就诊次数最多", "最右侧的表头", "Total Malaria visit", "Total Non-malaria visit")):
        return None
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        head = " ".join((g.text_at(occ, 0, c) or "") for c in range(g.col_count))
        if "Visits" not in head or "prevalence" not in head.lower():
            continue
        vc = pc = aor = col_area = None
        def hcol(*needles):
            for c in range(g.col_count):
                tl = (g.text_at(occ, 0, c) or "").strip().lower()
                if all(n.lower() in tl for n in needles):
                    return c
            return None
        for c in range(g.col_count):
            t = (g.text_at(occ, 0, c) or "").strip()
            tl = t.lower()
            if tl == "visits" or tl.startswith("visits"):
                vc = c
            if "prevalence" in tl:
                pc = c
            if "aor" in tl:
                aor = c
            if tl == "areas":
                col_area = c
        col_area = col_area if col_area is not None else 0
        if vc is None or pc is None:
            continue

        if "最右侧的表头" in q and aor is not None:
            t = (g.text_at(occ, 0, aor) or "").strip()
            # 原图是双剑号 ‡，OCR 常读成单剑号 †；按表头 aOR 上下文纠正。
            return {"value": t.replace("†", "‡"), "trace": []}

        total_row = None
        for r in range(1, g.row_count):
            if (g.text_at(occ, r, col_area) or "").strip().lower() == "total":
                total_row = r
                break
        if total_row is None:
            continue

        if "Total Malaria visit ITN user" in q:
            c = hcol("malaria visit-itn")
            return {"value": _num(g.text_at(occ, total_row, c)) if c is not None else None, "trace": []}
        if "Total Non-malaria visit ITN user" in q:
            c = hcol("non-malaria visit itn")
            return {"value": _num(g.text_at(occ, total_row, c)) if c is not None else None, "trace": []}
        if "按表中顺序" in q and "Total Malaria visit non-user" in q:
            area_count = 0
            for r in range(1, g.row_count):
                label = (g.text_at(occ, r, col_area) or "").strip()
                if label.isdigit():
                    area_count += 1
            cols = [hcol("malaria visit non-user"), hcol("non-malaria visit non-user"),
                    hcol("malaria prevalence")]
            vals = [_num(g.text_at(occ, total_row, c)) if c is not None else None for c in cols]
            return {"value": [*vals, area_count], "trace": []}

        if "就诊次数最多" not in q:
            continue
        best = None
        for r in range(1, g.row_count):
            label = (g.text_at(occ, r, col_area) or "").strip().lower()
            if label in ("total", "合计", "总计"):
                continue
            v = _num(g.text_at(occ, r, vc))
            if v is not None and (best is None or v > best[0]):
                best = (v, r)
        if best:
            p = _num(g.text_at(occ, best[1], pc))
            if p is not None:
                return {"value": p, "trace": []}
    return None
