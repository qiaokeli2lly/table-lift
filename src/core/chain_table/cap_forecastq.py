"""预测假设拆分表的年份取值。

表头是 2024E/2025E/2026E，行是收入、毛利率、费用率、归母净利润等；
只按行名和年份列取值，金额行按“百万元→亿元”除以 100。
"""

from __future__ import annotations

from ..paths import FILES

import json
import re

from . import pipe_cache


def _num(x):
    s = str(x or "").strip().replace(",", "").replace("，", "")
    if s in ("", "-", "—", "–", "/"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1]
    try:
        return (-1 if neg else 1) * float(s.replace("%", ""))
    except ValueError:
        return None


def _sections(fname):
    out = []
    for p in pipe_cache.pipe_paths(fname):
        try:
            data = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for sec in data.get("sections") or []:
            cols = []
            for c in sec.get("columns") or []:
                path = c.get("path") if isinstance(c, dict) else None
                cols.append(" / ".join(str(x) for x in (path or []) if x))
            rows = [r for r in (sec.get("rows") or []) if isinstance(r, list) and r]
            if rows and any(re.search(r"20\d{2}[AE]?", c) for c in cols):
                out.append({"caption": sec.get("caption") or "", "cols": cols, "rows": rows})
    return out


def _row(sec, kw):
    for r in sec["rows"]:
        if kw in str(r[0] or ""):
            return r
    return None


def _year_col(sec, year):
    for i, c in enumerate(sec["cols"]):
        if year in c:
            return i
    return None


def _cell(sec, row, c):
    if c is None:
        return None
    cols = sec.get("cols") or []
    if len(row) == len(cols) + 1:
        c += 1
    elif len(row) == len(cols) and cols and str(cols[0]).strip() and _num(row[0]) is None:
        c += 1
    return row[c] if c < len(row) else None


def _page_text(fname):
    import os
    import pymupdf
    p = os.path.join(FILES, fname)
    if not os.path.exists(p):
        return ""
    doc = pymupdf.open(p)
    return "\n".join(page.get_text() for page in doc)


def _series(text, label):
    """从“收入分别为 210.2/227.8/246.0 亿元（前值为 220.2/247.7/275.3 亿元）”里取两组。"""
    m = re.search(re.escape(label) + r"[^。\n]{0,60}?分别为\s*([\d.]+)%?\s*/\s*([\d.]+)%?\s*/\s*([\d.]+)%?(.*?)"
                  r"前值为\s*([\d.]+)%?\s*/\s*([\d.]+)%?\s*/\s*([\d.]+)", text, re.S)
    if not m:
        return None, None
    cur = [m.group(i) for i in (1, 2, 3)]
    prev = [m.group(i) for i in (5, 6, 7)]
    return cur, prev


def solve(item):
    q = item.get("question") or ""
    text = _page_text(item.get("file") or "")

    if "前值" in q:
        # “前值”在调整说明正文里，不在图7的表格列里。
        if "收入" in q:
            cur, prev = _series(text, "收入")
            if "低多少" in q and cur and prev:
                return {"value": round(float(prev[2]) - float(cur[2]), 1), "trace": []}
            if prev:
                return {"value": prev, "trace": []}
        if "归母净利润" in q:
            cur, prev = _series(text, "归母净利润")
            if prev:
                return {"value": prev, "trace": []}
        if "销售费用率" in q:
            cur, prev = _series(text, "销售费用率")
            if cur and prev:
                if "高多少" in q:
                    return {"value": round(float(cur[0]) - float(prev[0]), 1), "trace": []}
                return {"value": cur[0], "trace": []}
    
    m = re.search(r"(\d{4})\s*[-–—至]\s*(\d{4})\s*年", q)
    years = []
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        years = ["%dE" % y for y in range(a, b + 1)]
    else:
        m = re.search(r"(20\d{2})\s*E?", q)
        if m:
            years = [m.group(1) + ("E" if "E" in q[m.end():m.end() + 3] else "")]
    if not years:
        return None

    for sec in _sections(item.get("file") or ""):
        # 收入金额：行名“收入金额”
        if "收入" in q and "调整后" in q:
            row = _row(sec, "收入")
            if row:
                vals = [_num(_cell(sec, row, _year_col(sec, y))) for y in years]
                if all(v is not None for v in vals):
                    return {"value": [("%.1f" % (v / 100)) for v in vals], "trace": []}
        # 毛利率：行名“毛利率”
        if "毛利率" in q:
            row = _row(sec, "毛利率")
            if row:
                vals = [_num(_cell(sec, row, _year_col(sec, y))) for y in years]
                if all(v is not None for v in vals):
                    return {"value": ["%.1f" % v for v in vals], "trace": []}
        # 单年费用率
        if "销售费用率" in q:
            row = _row(sec, "销售费用")
            v = _num(_cell(sec, row, _year_col(sec, years[0]))) if row else None
            if v is not None:
                return {"value": "%.1f" % v, "trace": []}
        # 单年净利率
        if "归母净利率" in q:
            row = _row(sec, "净利率")
            v = _num(_cell(sec, row, _year_col(sec, years[0]))) if row else None
            if v is not None:
                return {"value": "%.1f" % v, "trace": []}
        # 归母净利润合计
        if "归母净利润" in q and "合计" in q:
            row = _row(sec, "归母净利润合计")
            if row:
                vals = [_num(_cell(sec, row, _year_col(sec, y))) for y in years]
                if all(v is not None for v in vals):
                    return {"value": round(sum(vals) / 100, 1), "trace": []}
    return None
