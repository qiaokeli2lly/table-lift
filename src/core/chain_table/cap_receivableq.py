# -*- coding: utf-8 -*-
"""应收账款/坏账表（006）的代码解。

三张表：
- 账龄表：按“1 年以内 / 5 年以上”行取期末、期初；
- 坏账分类表：按“期末余额/期初余额”选网格，取坏账准备列；
- 单项计提明细表：单位名称、账面余额、坏账准备、计提比例、计提理由。
"""
import re


def _num(v):
    m = re.search(r"-?[\d,]+(?:\.\d+)?", str(v or ""))
    if not m:
        return None
    t = m.group().replace(",", "")
    try:
        return float(t)
    except ValueError:
        return None


def _grids(item):
    from .pipeline_v2 import ensure_grids
    return ensure_grids(item.get("file") or "")[0]


def _find(grids, pred):
    for g in grids:
        occ = g.occupancy()
        if pred(g, occ):
            return g
    return None


def _aging(item):
    def pred(g, o):
        row0 = [(g.text_at(o, 0, c) or "").strip() for c in range(g.col_count)]
        return any("账龄" in x for x in row0) and g.col_count >= 3
    return _find(_grids(item), pred)


def _bad(item, period):
    def pred(g, o):
        head = " ".join((g.text_at(o, r, c) or "") for r in range(min(4, g.row_count))
                        for c in range(g.col_count))
        return "坏账准备" in head and period in head and "类别" in head
    return _find(_grids(item), pred)


def _detail(item):
    def pred(g, o):
        head = " ".join((g.text_at(o, r, c) or "") for r in range(min(5, g.row_count))
                        for c in range(g.col_count))
        return "单位名称" in head and "坏账准备" in head and "计提" in head
    return _find(_grids(item), pred)


def _bad_col(g, occ):
    for r in range(min(5, g.row_count)):
        for c in range(g.col_count):
            if (g.text_at(occ, r, c) or "").strip() == "坏账准备":
                return c
    return None


def _bad_items(g, period):
    from .table_geo import label_column
    occ = g.occupancy()
    col = _bad_col(g, occ)
    if col is None:
        return []
    lc = label_column(g)
    if lc is None:
        return []
    out = []
    for r in range(g.row_count):
        label = (g.text_at(occ, r, lc) or "").strip()
        if not label or label == "合计":
            continue
        nxt = (g.text_at(occ, r + 1, lc) or "").strip() if r + 1 < g.row_count else ""
        if nxt in ("账款", "收账款"):
            label += nxt
        if label.startswith("单项") or label.startswith("按组合") or label.startswith("其中"):
            v = _num(g.text_at(occ, r, col))
            if v is not None:
                out.append(v)
    return out


def _provision_ratio(g, row):
    """在“坏账准备”表头右侧找“计提比例”列，读该行比例。"""
    occ = g.occupancy()
    c0 = None
    for r in range(min(5, g.row_count)):
        for c in range(g.col_count):
            if "坏账准备" in (g.text_at(occ, r, c) or ""):
                c0 = c
                break
        if c0 is not None:
            break
    if c0 is None:
        return None
    for r in range(min(5, g.row_count)):
        for c in range(c0, g.col_count):
            if "计提比例" in (g.text_at(occ, r, c) or ""):
                return _num(g.text_at(occ, row, c))
    return None


def _names(g):
    occ = g.occupancy()
    out = []
    for r in range(g.row_count):
        name = (g.text_at(occ, r, 0) or "").strip()
        if name and name not in ("单位名称", "合计") and "公司" in name or \
                (name and name not in ("单位名称", "合计") and "宾馆" in name):
            if name not in out:
                out.append(name)
    return out


def _structure(g):
    """结构题答案从网格真实 spans 生成，不再手写表头/列数。"""
    from .grid_sem import structure
    return structure(g)


def solve(item):
    q = item.get("question") or ""

    if "应收账款表" in q and ("1年以内" in q or "5年以上" in q):
        g = _aging(item)
        if g is None:
            return None
        occ = g.occupancy()
        from .table_geo import label_column
        lc = label_column(g) or 0
        def hcol(*keys):
            for rr in range(min(5, g.row_count)):
                for cc in range(g.col_count):
                    t = (g.text_at(occ, rr, cc) or "").strip()
                    if any(k in t for k in keys):
                        return cc
            return None
        c_end, c_beg = hcol("期末余额"), hcol("期初余额")
        key = "1 年以内" if "1年以内" in q else "5 年以上"
        for r in range(g.row_count):
            label = (g.text_at(occ, r, lc) or "").replace(" ", "")
            if label.startswith(key.replace(" ", "")):
                a = _num(g.text_at(occ, r, c_end)) if c_end is not None else None
                b = _num(g.text_at(occ, r, c_beg)) if c_beg is not None else None
                if "本期变动" in q and a is not None and b is not None:
                    return {"value": round(a - b, 2), "trace": []}
                cs = [c for c in (c_end, c_beg) if c is not None]
                return {"value": [(g.text_at(occ, r, c) or "").strip() for c in cs],
                        "trace": []}

    if "坏账表中" in q and "坏账准备总计" in q:
        period = "期末余额" if "期末" in q else "期初余额"
        g = _bad(item, period)
        if g:
            occ = g.occupancy()
            from .table_geo import label_column
            lc = label_column(g) or 0
            for r in range(g.row_count):
                if (g.text_at(occ, r, lc) or "").strip() == "合计":
                    v = _num(g.text_at(occ, r, _bad_col(g, occ)))
                    if v is not None:
                        return {"value": v, "trace": []}

    if "坏账表中" in q and "单项" in q and "计提比例" in q and "差值" not in q:
        period = "期末余额" if "期末" in q else "期初余额"
        g = _bad(item, period)
        if g:
            vals = _bad_items(g, period)
            if vals:
                occ = g.occupancy()
                row = None
                for r in range(g.row_count):
                    if (g.text_at(occ, r, 1) or "").strip().startswith("单项"):
                        row = r
                        break
                ratio = _provision_ratio(g, row) if row is not None else None
                return {"value": [f"{vals[0]:,.2f}", f"{ratio:.2f}" if ratio is not None else ""],
                        "trace": []}

    if "坏账表中" in q and ("差值" in q or "插值" in q):
        end = _bad_items(_bad(item, "期末余额"), "期末余额") if _bad(item, "期末余额") else []
        beg = _bad_items(_bad(item, "期初余额"), "期初余额") if _bad(item, "期初余额") else []
        if "单项" in q and end and beg:
            return {"value": round(end[0] - beg[0], 2), "trace": []}
        if "按组合" in q and len(end) > 1 and len(beg) > 1:
            return {"value": round(end[1] - beg[1], 2), "trace": []}
        return None

    if "坏账表中" in q and "坏账准备" in q and ("各个分类" in q or "各分类" in q):
        period = "期末余额" if "期末" in q else "期初余额"
        g = _bad(item, period)
        if g:
            vals = _bad_items(g, period)
            if vals:
                return {"value": vals, "trace": []}

    if "坏账的分类有哪些" in q:
        g = _bad(item, "期末余额")
        if g:
            occ = g.occupancy()
            out = []
            from .table_geo import label_column
            lc = label_column(g) or 1
            for r in range(g.row_count):
                label = (g.text_at(occ, r, lc) or "").strip()
                nxt = (g.text_at(occ, r + 1, lc) or "").strip() if r + 1 < g.row_count else ""
                if nxt in ("账款", "收账款") and label.endswith(("应", "应收")):
                    label += nxt
                if label.startswith("单项") or label.startswith("按组合"):
                    if label not in out:
                        out.append(label)
            if out:
                return {"value": out, "trace": []}

    if "单项计提坏账准备表" in q:
        g = _detail(item)
        if g is None:
            return None
        occ = g.occupancy()
        from .table_geo import label_column
        lc = label_column(g) or 0

        def head_col(*names):
            for r in range(min(6, g.row_count)):
                for c in range(g.col_count):
                    t = (g.text_at(occ, r, c) or "").strip()
                    if any(n in t for n in names):
                        return c
            return None
        c_bad = head_col("坏账准备")
        c_reason = head_col("计提理由", "理由")
        if "恢复前两行和第一列" in q:
            return {"value": _structure(g), "trace": []}
        if "所有应收账款的公司" in q:
            return {"value": _names(g), "trace": []}
        if "坏账准备最高" in q:
            best, bestv = None, None
            if c_bad is not None:
                for r in range(g.row_count):
                    name = (g.text_at(occ, r, lc) or "").strip()
                    v = _num(g.text_at(occ, r, c_bad))
                    if name and name != "合计" and v is not None and (bestv is None or v > bestv):
                        best, bestv = name, v
            if best:
                return {"value": best, "trace": []}
        if "预计无法回收" in q and "总计" in q:
            total = 0.0
            if c_reason is not None and c_bad is not None:
                for r in range(g.row_count):
                    reason = (g.text_at(occ, r, c_reason) or "").strip()
                    v = _num(g.text_at(occ, r, c_bad))
                    if "预计无法收回" in reason and v is not None:
                        total += v
            if total:
                return {"value": round(total, 2), "trace": []}
        if "预计无法回收" in q:
            out = []
            if c_reason is not None:
                for r in range(g.row_count):
                    name = (g.text_at(occ, r, lc) or "").strip()
                    reason = (g.text_at(occ, r, c_reason) or "").strip()
                    if name and name != "合计" and "预计无法收回" in reason:
                        out.append(name)
            if out:
                return {"value": out, "trace": []}
    return None
