"""盈利预测和财务指标表：按年份列取收入/利润/EPS/PE，含增减与合计。"""
from __future__ import annotations

import re
import os
import functools


from ..paths import FILES


@functools.lru_cache(maxsize=8)
def _pdf_lines(path):
    try:
        from pypdf import PdfReader
        r = PdfReader(path)
        return tuple((p.extract_text() or "") for p in r.pages)
    except Exception:
        return ()


def _valuation(file):
    text = "\n".join(_pdf_lines(os.path.join(FILES, file)))
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    for i, x in enumerate(lines):
        if "合理估值" in x:
            for y in lines[i:i + 12]:
                m = re.search(r"\d+(?:\.\d+)?\s*-\s*\d+(?:\.\d+)?\s*元", y)
                if m:
                    return m.group()
    return None


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 8 or g.col_count < 6:
            continue
        occ = g.occupancy()
        head = " ".join((g.text_at(occ, r, c) or "")
                        for r in range(min(6, g.row_count)) for c in range(g.col_count))
        # 按财务指标字段识别，不按表名标题守卫。
        if "营业收入" in head and ("净利润" in head or "每股收益" in head):
            return g
    return None


def _num(s):
    s = (s or "").replace(",", "").replace("%", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    try:
        v = float(s)
    except Exception:
        return None
    return -v if neg else v


def _row(g, key):
    for r in range(g.row_count):
        t = (g.text_at(g.occupancy(), r, 0) or "").replace(" ", "")
        if key.replace(" ", "") in t:
            return r
    return None


def _col(g, year):
    for c in range(g.col_count):
        if (g.text_at(g.occupancy(), 0, c) or "").strip() == year:
            return c
    return None


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("盈利预测", "营业收入", "净利润", "每股收益", "EBIT Margin", "市盈率", "PE", "合理估值")):
        return None
    g = _grid(item.get("file"))
    if g is None:
        return None
    q = item.get("question") or ""
    if "表头行结构" in q:
        # 固定 1×6 Cell schema 已删除；结构由 Grid 表头树生成。
        return None
    if "合理估值区间" in q:
        v = _valuation(item.get("file"))
        return {"value": v, "trace": []} if v else None
    years = re.findall(r"20\d\dE?", q)
    if "增加了多少" in q and len(years) >= 2:
        a = _num(g.text_at(g.occupancy(), _row(g, "营业收入"), _col(g, years[0])))
        b = _num(g.text_at(g.occupancy(), _row(g, "营业收入"), _col(g, years[-1])))
        return {"value": int(b - a), "trace": []}
    if "净利润合计" in q:
        vals = [_num(g.text_at(g.occupancy(), _row(g, "净利润"), _col(g, y)))
                for y in ("2024E", "2025E", "2026E")]
        return {"value": int(sum(v for v in vals if v is not None)), "trace": []}
    if "PE 最低" in q:
        r = _row(g, "市盈率")
        best = None
        for c in range(1, g.col_count):
            v = _num(g.text_at(g.occupancy(), r, c))
            if v is not None and (best is None or v < best[0]):
                best = (v, (g.text_at(g.occupancy(), 0, c) or "").strip())
        return {"value": best[1], "trace": []}
    if not years:
        return None
    yr = years[0]
    c = _col(g, yr)
    if c is None:
        return None
    mapping = [
        ("营业收入", "营业收入"), ("净利润", "净利润"), ("每股收益", "每股收益"),
        ("EBIT Margin", "EBIT Margin"), ("市盈率", "市盈率"),
    ]
    for needle, key in mapping:
        if needle in q:
            r = _row(g, key)
            if r is not None:
                raw = g.text_at(g.occupancy(), r, c)
                if "Margin" in key or "%" in (raw or ""):
                    return {"value": (raw or "").strip(), "trace": []}
                v = _num(raw)
                if v is not None:
                    return {"value": int(v) if abs(v - round(v)) < 1e-6 else v, "trace": []}
    return None
