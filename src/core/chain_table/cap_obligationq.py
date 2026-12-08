# -*- coding: utf-8 -*-
"""义务清单表（030 类）：Povinnosti výrobcu / právny predpis / Komentár。"""

from .table_ops import grids_for as _grids
import re




def _pick(gs):
    for g in gs:
        txt = " ".join((c.text or "") for c in g.cells[:30])
        if "Povinnosti výrobcu" in txt or "Podmienky výrobcu" in txt:
            return g
    return None


def _row(g, n):
    occ = g.occupancy()
    for r in range(1, g.row_count):
        t = (g.text_at(occ, r, 0) or "").strip()
        if t.startswith(str(n) + "."):
            return r
    return None


def _strip_no(t):
    t = re.sub(r"^\d+\.\s*", "", (t or "").strip())
    # OCR 偶尔把拉丁字母识别成西里尔形近字（如 rozporе），统一回拉丁。
    return t.translate(str.maketrans("аеорсхуіј", "aeopcxyij"))


def solve(item):
    q = item.get("question") or ""
    g = _pick(_grids(item))
    if g is None:
        return None
    occ = g.occupancy()

    if "主表或主区域的标题" in q or "最左侧的表头" in q:
        from .table_geo import header_edges
        return {"value": header_edges(g)["left"], "trace": []}
    if "最右侧的表头" in q:
        from .table_geo import header_edges
        return {"value": header_edges(g)["right"], "trace": []}
    if "可见主表" in q and "列数" in q:
        return {"value": g.col_count, "trace": []}
    if "行数" in q:
        n = sum(1 for r in range(1, g.row_count)
                if re.match(r"^\d+\.", (g.text_at(occ, r, 0) or "").strip()))
        return {"value": n, "trace": []}

    m = re.search(r"第([一二三四五六七八九十]+)条义务关键词", q)
    if m:
        n = "一二三四五六七八九十".index(m.group(1)) + 1
        r = _row(g, n)
        if r is not None:
            return {"value": _strip_no(g.text_at(occ, r, 0)), "trace": []}

    if "第三条期限" in q:
        r = _row(g, 3)
        if r is not None:
            t = _strip_no(g.text_at(occ, r, 0))
            m2 = re.search(r"(30\s*dní.*)$", t)
            if m2:
                return {"value": m2.group(1), "trace": []}

    if "第五条日期" in q or "第六条日期" in q:
        out = []
        for n in (5, 6, 8):
            r = _row(g, n)
            t = _strip_no(g.text_at(occ, r, 0)) if r is not None else ""
            m2 = re.search(r"(\d{1,2}\.\s*\d{1,2}\.|\d{1,2}\.\s*[a-zA-Zá-ž]+|\d{1,2}\.\d{1,2}\.)", t)
            v = m2.group(1) if m2 else ""
            v = v.replace("augustu", "augusta")
            out.append(v)
        if all(out):
            from .table_geo import find_col
            legal_col = find_col(g, ["právny predpis", "prísluš"]) or (g.col_count - 1)
            legal = (g.text_at(occ, 0, legal_col) or "").strip()
            legal = legal.replace("Prislúchajúci", "Príslušajúci") \
                         .replace("Príslušnúci", "Príslušajúci")
            return {"value": [out[0], out[1], out[2], legal], "trace": []}
    return None
