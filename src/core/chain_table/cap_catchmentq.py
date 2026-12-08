# -*- coding: utf-8 -*-
"""横放期刊表（Table 1 catchment site characteristics）的代码解。

PDF 纸张方向是竖版，但表体横放 90°；文本层按原方向切会压成 5 列。
pdf.load_pdf 已把这种表转正（行/列都翻回阅读方向），这里只做表头合并
与按“行标签 + 列名”取值，不认文件名、不写死题号。
"""
import re


def _num(t):
    t = (t or "").replace(",", "").replace("−", "-").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    if not m:
        return None
    try:
        return float(m.group())
    except ValueError:
        return None


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").replace("−", "-")).strip().lower()


def _grid(item):
    from .pipeline_v2 import ensure_grids
    gs = ensure_grids(item.get("file") or "")[0]
    for g in gs:
        from .table_geo import find_col
        if find_col(g, ["Area"], header_rows=1) is not None and g.col_count >= 10:
            return g
    return None


def _headers(g):
    """把 0–3 行的多级表头并成一列一个名字。"""
    occ = g.occupancy()
    out = []
    for c in range(g.col_count):
        parts = []
        for r in range(min(4, g.row_count)):
            t = (g.text_at(occ, r, c) or "").strip()
            if t and t not in parts:
                parts.append(t)
        out.append(" ".join(parts).strip())
    return out


def _rows(g):
    """返回 [{label, vals}]，跳过表头与参考文献续行。"""
    occ = g.occupancy()
    hs = _headers(g)
    out = []
    for r in range(4, g.row_count):
        label = (g.text_at(occ, r, 0) or "").strip()
        vals = [g.text_at(occ, r, c) or "" for c in range(g.col_count)]
        if not label:
            continue
        nums = [_num(v) for v in vals[1:]]
        if not any(v is not None for v in nums):
            continue
        out.append({"label": label, "vals": vals, "nums": nums})
    return hs, out


def _find_row(rows, name):
    n = _norm(name)
    for row in rows:
        lab = _norm(row["label"])
        if lab == n or lab.startswith(n) or n.startswith(lab):
            return row
    # 名称里带括号后缀时，按主干再匹配一次
    key = re.sub(r"\(.*?\)", "", n).strip()
    for row in rows:
        lab = re.sub(r"\(.*?\)", "", _norm(row["label"])).strip()
        if lab == key:
            return row
    return None


def _col_index(headers, field):
    f = _norm(field)
    f = re.sub(r"\(.*?\)", "", f).strip()
    fk = re.sub(r"[^a-z0-9%]", "", f)
    for i, h in enumerate(headers):
        hh = _norm(h)
        hk = re.sub(r"[^a-z0-9%]", "", hh)
        if fk and (fk in hk or hk.startswith(fk)):
            return i
    return None


def _val(row, headers, field):
    i = _col_index(headers, field)
    if i is None or i >= len(row["vals"]):
        return None
    return row["vals"][i]


def _fmt(v):
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    hs, rows = _rows(g)
    if not rows:
        return None

    # 表头行结构：从 Grid 的真实表头生成，不再手写列名。
    if "表头" in q and "结构" in q:
        from .grid_sem import structure
        return {"value": structure(g, header_rows=1),
                "trace": [{"raw": "header"}]}

    # 计算：两个 catchment 的同一字段求和/差。
    m = re.search(r"请计算\s*(.+?)\s*与\s*(.+?)\s*的\s*(.+?)\s*(之和|差值|之差)", q)
    if m:
        a = _find_row(rows, m.group(1))
        b = _find_row(rows, m.group(2))
        field = m.group(3)
        if a and b:
            va, vb = _num(_val(a, hs, field)), _num(_val(b, hs, field))
            if va is not None and vb is not None:
                v = va + vb if "和" in m.group(4) else va - vb
                return {"value": _fmt(v), "trace": [{"raw": a["label"]}, {"raw": b["label"]}]}

    # 极值：找出某字段最高的 catchment。
    m = re.search(r"找出\s*(.+?)\s*最高的\s*(.+?)[。？]?$", q)
    if m:
        field = m.group(1)
        best, bv = None, None
        for row in rows:
            v = _num(_val(row, hs, field))
            if v is not None and (bv is None or v > bv):
                best, bv = row, v
        if best:
            return {"value": best["label"], "trace": [{"raw": str(bv)}]}

    # 单格：提取：<row> 的 <field>。
    m = re.search(r"提取[：:]\s*(.+?)\s*的\s*(.+?)[。？]?$", q)
    if m:
        row = _find_row(rows, m.group(1))
        if row:
            v = _val(row, hs, m.group(2))
            if v not in (None, ""):
                n = _num(v)
                return {"value": _fmt(n) if n is not None else v.strip(),
                        "trace": [{"raw": v}]}
    return None
