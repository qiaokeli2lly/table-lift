# -*- coding: utf-8 -*-
"""通用固定资产表能力：期末/期初账面价值、分类合计、最高类别、本期计提。

从 `fixedassetq` 抽出的解题方法；列位置由表头/列名决定，不再写死 end[6]、
end[1]、end[3] 等固定索引。`fixedassetq` 保留为薄包装。
"""
from __future__ import annotations

import glob
import json
import os
import re


def _root():
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _section(item):
    f = item.get("file") or ""
    stem = os.path.splitext(f)[0]
    paths = sorted(glob.glob(os.path.join(_root(), "cache", "read", f"{stem}.p*.json")))
    for p in paths:
        if ".raw." in p:
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for s in d.get("sections", []):
            cols = [c.get("path", [""])[-1] for c in s.get("columns", [])]
            if len(cols) >= 6 and "合计" in cols and any("房屋" in c for c in cols):
                if len(s.get("rows", [])) >= 20:
                    return s, cols
    return None, None


def _num(t):
    t = (t or "").replace(",", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    return float(m.group()) if m else None


def _fmt(v):
    if v is None:
        return None
    return int(v) if float(v).is_integer() else round(v, 2)


def _row(s, key):
    for r in s.get("rows", []):
        if (r[0] or "").strip() == key:
            return r
    return None


def _col(cols, *names):
    for name in names:
        for i, c in enumerate(cols):
            if name and name in (c or ""):
                return i + 1  # rows[0] 是行标签
    return None


def _total_col(cols):
    for i, c in enumerate(cols):
        if (c or "").strip() == "合计":
            return i + 1
    return len(cols)


def _data_cols(cols):
    return [(i + 1, c) for i, c in enumerate(cols) if c and c.strip() != "合计"]


def _vals(row, cols):
    out = []
    for i, _c in _data_cols(cols):
        v = _num(row[i])
        out.append(_fmt(v) if v is not None else 0)
    return out


def solve(item, grids=None):
    q = item.get("question") or ""
    s, cols = _section(item)
    if s is None:
        return None
    rows = s.get("rows", [])
    total = _total_col(cols)

    if "结构" in q and "第一行" in q:
        # 结构由 Grid/section 的真实表头与行生成，这里不写死 26×7。
        return None

    end = _row(s, "1. 期末账面价值")
    beg = _row(s, "2. 期初账面价值")
    if "期初账面价值合计比期末" in q and end and beg:
        return {"value": _fmt(_num(beg[total]) - _num(end[total])), "trace": []}

    if "房屋及建筑物和机器设备的期末账面价值合计" in q and end:
        a = _col(cols, "房屋", "建筑物")
        b = _col(cols, "机器")
        if a and b:
            return {"value": _fmt(_num(end[a]) + _num(end[b])), "trace": []}

    if "期末账面价值最高的资产类别" in q and end:
        best_c, best_v = None, None
        for i, c in _data_cols(cols):
            v = _num(end[i])
            if v is not None and (best_v is None or v > best_v):
                best_c, best_v = c, v
        if best_c:
            return {"value": best_c, "trace": [{"raw": str(best_v)}]}

    if "累计折旧本期计提合计" in q:
        r = None
        for x in rows:
            if (x[0] or "").strip() == "本期计提" and _num(x[total]) is not None:
                r = x
                break
        if r:
            return {"value": _fmt(_num(r[total])), "trace": []}

    if "有几个资产类别" in q:
        return {"value": len(_data_cols(cols)), "trace": []}

    if "账面原值期末余额按资产类别列出" in q:
        r = _row(s, "4. 期末余额")
        if r:
            return {"value": _vals(r, cols), "trace": []}

    if "本期购置的各分类资产金额" in q:
        r = _row(s, "购置")
        if r:
            return {"value": _vals(r, cols), "trace": []}

    if "本期购置的房屋及建筑" in q:
        r = _row(s, "购置")
        if r:
            # 题面可能写“官网设备”（管网设备）或“机器设备”，按类别词逐个映射，
            # 不再固定取第 1/2/4 列。
            asked = re.findall(r"(房屋及建筑\w*|官网设备|管网设备|机器设备|运输工具)", q)
            aliases = (("房屋", ("房屋", "建筑物")),
                       ("官网", ("官网", "管网")),
                       ("机器", ("机器",)),
                       ("运输", ("运输",)))
            vals = []
            for token in asked:
                idx = None
                for key, names in aliases:
                    if key in token or any(n in token for n in names):
                        idx = _col(cols, *names)
                        break
                if idx is None:
                    return None
                vals.append(_fmt(_num(r[idx]) or 0))
            if len(vals) == 3:
                return {"value": vals, "trace": []}
    return None
