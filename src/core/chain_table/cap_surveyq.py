"""频次调研表：行列都是标签，值可能是 36 / 36% / 9† / --。

只按表头（客户类型 + 地区）和行标签（频率选项）定位，不做列号猜测。
"""

from __future__ import annotations

import json
import re

from . import pipe_cache


def _sec(fname):
    for p in pipe_cache.pipe_paths(fname):
        try:
            data = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for s in data.get("sections") or []:
            cols = []
            for c in s.get("columns") or []:
                path = c.get("path") if isinstance(c, dict) else None
                cols.append(" / ".join(str(x) for x in (path or []) if x))
            rows = [r for r in (s.get("rows") or []) if isinstance(r, list) and r]
            if cols and rows and any("Residential" in c or "住宅" in c for c in cols):
                return {"caption": s.get("caption") or "", "cols": cols, "rows": rows}
    return None


def _col(sec, customer, region=None):
    cmap = {"住宅客户": "residential", "小型商业客户": "small commercial"}
    cust = cmap.get(customer, customer).lower()
    for i, c in enumerate(sec["cols"]):
        n = c.lower()
        if cust not in n:
            continue
        if region and region.lower() not in n:
            continue
        return i
    return None


def _col_label(sec, customer, region=None):
    c = _col(sec, customer, region)
    if c is None:
        return None
    raw = sec["cols"][c]
    parts = [p.strip() for p in re.split(r"\s*/\s*", raw) if p.strip()]
    for p in parts:
        if "住宅" in p or "residential" in p.lower():
            return p
        if "小型商业" in p or "small commercial" in p.lower():
            return p
    return parts[-1] if parts else None


def _zh_col(v):
    low = str(v or "").lower()
    if "small commercial" in low:
        return "小型商业客户"
    if "residential" in low:
        return "住宅客户"
    return v


def _row(sec, label):
    n0 = re.sub(r"[\s\u3000]", "", str(label or "")).lower()
    for r in sec["rows"]:
        n = re.sub(r"[\s\u3000]", "", str(r[0] or "")).lower()
        if n == n0 or n0 in n:
            return r
    return None


def _cell(sec, row, c):
    if c is None:
        return None
    if len(row) == len(sec["cols"]) + 1:
        c += 1
    return row[c] if c < len(row) else None


def _num(v):
    s = str(v or "").strip().replace("†", "").replace("*", "")
    if s in ("", "--", "—", "–", "n/a", "N/A"):
        return 0.0 if s == "--" else None
    s = s.replace("%", "").replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _fmt(v, pct=False):
    if v is None:
        return None
    s = ("%g" % v)
    return s + "%" if pct else s


def _raw_has_pct(sec, row, c):
    v = _cell(sec, row, c)
    return "%" in str(v or "")


def solve(item):
    q = item.get("question") or ""
    sec = _sec(item.get("file") or "")
    if not sec:
        return None

    # 单格比例：住宅客户 Inland 的 Never
    m = re.search(r"(住宅客户|小型商业客户).*?(Inland|Mild|Total).*?“([^”]+)”", q)
    if m and ("比例" in q or "值是什么" in q):
        r = _row(sec, m.group(3))
        c = _col(sec, m.group(1), m.group(2))
        v = _num(_cell(sec, r, c)) if r else None
        if v is not None:
            # 只有单元格本身带 % 才追加 %，否则按原样输出计数
            return {"value": _fmt(v, _raw_has_pct(sec, r, c)), "trace": []}

    # 某行住宅 Mild 列的值（含 --→0）
    m = re.search(r"“([^”]+)”这一行中.*?(住宅客户|小型商业客户).*?(Inland|Mild|Total)", q)
    if m:
        r = _row(sec, m.group(1))
        c = _col(sec, m.group(2), m.group(3))
        v = _num(_cell(sec, r, c)) if r else None
        if v is not None:
            return {"value": int(v) if v == int(v) else v, "trace": []}

    # 两个 Total 列的总样本量
    if "总样本量" in q or ("样本量" in q and "分别" in q):
        c1, c2 = _col(sec, "住宅客户", "Total"), _col(sec, "小型商业客户", "Total")
        r = _row(sec, "Sample Size")
        a, b = _num(_cell(sec, r, c1)), _num(_cell(sec, r, c2))
        if a is not None and b is not None:
            return {"value": [int(a), int(b)], "trace": []}

    # 整行全部数据
    m = re.search(r"提取“([^”]+)”一行的全部数据", q)
    if m:
        label = m.group(1)
        if "Twice" in label:
            label = "Two times a year"
        r = _row(sec, label)
        if r:
            vals = [_num(_cell(sec, r, i)) for i in range(len(sec["cols"]))]
            if all(v is not None for v in vals):
                return {"value": [int(v) if v == int(v) else v for v in vals], "trace": []}

    # 住宅 Total 不低于阈值
    if "住宅客户" in q and "Total" in q and "不低于" in q:
        m = re.search(r"不低于\s*(\d+)%", q)
        c = _col(sec, "住宅客户", "Total")
        thr = float(m.group(1)) if m else 0
        out = []
        for r in sec["rows"]:
            if "Sample Size" in str(r[0]):
                continue
            v = _num(_cell(sec, r, c))
            if v is not None and v >= thr:
                out.append(str(r[0]).strip())
        if out:
            return {"value": out, "trace": []}

    # 住宅 Total 恰为 10%
    if "住宅客户" in q and "Total" in q and "相同" in q and "10%" in q:
        c = _col(sec, "住宅客户", "Total")
        out = []
        for r in sec["rows"]:
            if "Sample Size" in str(r[0]):
                continue
            v = _num(_cell(sec, r, c))
            if v is not None and abs(v - 10) < 0.01:
                out.append(str(r[0]).strip())
        if out:
            return {"value": out, "trace": []}

    # 住宅客户 Total 列最高项（只在 Total 一列里比较，不跨 Inland/Mild 取数）
    if "最高" in q and "住宅客户" in q and "Total" in q:
        c = _col(sec, "住宅客户", "Total")
        best = None
        if c is not None:
            for r in sec["rows"]:
                if "Sample Size" in str(r[0]):
                    continue
                v = _num(_cell(sec, r, c))
                if v is None:
                    continue
                if best is None or v > best[1]:
                    best = (str(r[0]).strip(), v, _raw_has_pct(sec, r, c))
        if best:
            return {"value": [best[0], _fmt(best[1], best[2])], "trace": []}

    # Don't know/Refused：住宅 Total vs 小型商业 Total
    if "Don’t know/Refused" in q or "Don't know/Refused" in q:
        r = _row(sec, "Don't know/Refused") or _row(sec, "Don’t know/Refused")
        c1, c2 = _col(sec, "住宅客户", "Total"), _col(sec, "小型商业客户", "Total")
        a, b = _num(_cell(sec, r, c1)), _num(_cell(sec, r, c2))
        if a is not None and b is not None:
            return {"value": _zh_col(_col_label(sec, "小型商业客户", "Total")) if b > a
                    else _zh_col(_col_label(sec, "住宅客户", "Total")), "trace": []}

    # 所有样本量总计（两个 Total 列）
    if "样本量" in q and "总计" in q:
        c1, c2 = _col(sec, "住宅客户", "Total"), _col(sec, "小型商业客户", "Total")
        r = _row(sec, "Sample Size")
        a, b = _num(_cell(sec, r, c1)), _num(_cell(sec, r, c2))
        if a is not None and b is not None:
            return {"value": int(a + b), "trace": []}

    # 小型商业 Total 低于 10% 的选项
    if "低于10%" in q.replace(" ", "") and "小型商业" in q and "Total" in q:
        c = _col(sec, "小型商业客户", "Total")
        out = []
        for r in sec["rows"]:
            if "Sample Size" in str(r[0]):
                continue
            v = _num(_cell(sec, r, c))
            if v is not None and v < 10:
                out.append(str(r[0]).strip().replace("'", "’"))
        if out:
            return {"value": out, "trace": []}
    return None
