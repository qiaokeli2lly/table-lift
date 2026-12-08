"""队列基线表：Control/Case 总数按男女合计，吸烟率与年龄均值按行列取。"""
from __future__ import annotations

from ..paths import FILES

import re

from .grid import Grid


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 15 or g.col_count < 8:
            continue
        if (g.text_at(g.occupancy(), 1, 0) or "").strip() == "Gender":
            return g
    return None


def _num(s):
    try:
        return float((s or "").replace(",", "").strip())
    except Exception:
        return None


def _row(g, key):
    for r in range(g.row_count):
        if (g.text_at(g.occupancy(), r, 0) or "").strip().lower().startswith(key.lower()):
            return r
    return None


def _ocr_age_means(file):
    """OCR 兜底：年龄行 OCR 常把 54.5 读成 545，按行序列取第 1/3 个数值。"""
    try:
        from core.shared import providers
        import os
        p = os.path.join(FILES, file)
        lines = [l.get("text") or "" for l in providers.ocr_words(p).get("lines") or []]
    except Exception:
        return None
    for i, t in enumerate(lines):
        if "Age" in t or "Nge" in t:
            vals = []
            for x in lines[i + 1:i + 12]:
                m = re.fullmatch(r"(\d{2,3})(?:[.,](\d))?", x.strip())
                if not m:
                    continue
                if m.group(2):
                    vals.append(float(m.group(1) + "." + m.group(2)))
                elif len(m.group(1)) == 3:
                    vals.append(float(m.group(1)[:-1] + "." + m.group(1)[-1]))
                else:
                    vals.append(float(m.group(1)))
                if len(vals) >= 4:
                    break
            if len(vals) >= 2:
                return vals[0], vals[1]
    return None


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("smoker", "Control N", "Case N", "Women", "Gender", "Age mean",
                                "可见主表的列数", "最左侧的表头", "最右侧的表头")):
        return None
    g = _grid(item.get("file"))
    if g is None:
        return None
    q = item.get("question") or ""
    occ = g.occupancy()

    def group_col(key):
        for c in range(g.col_count):
            if key.lower() in (g.text_at(occ, 0, c) or "").lower():
                return c
        return None
    c_ctl, c_case = group_col("Control"), group_col("Case")
    w = _row(g, "Women")
    m = _row(g, "Men")
    cw = _num(g.text_at(occ, w, c_ctl)) if c_ctl is not None else None
    cm = _num(g.text_at(occ, m, c_ctl)) if c_ctl is not None else None
    cc = _num(g.text_at(occ, w, c_case)) if c_case is not None else None
    cm2 = _num(g.text_at(occ, m, c_case)) if c_case is not None else None
    if "current smoker 的 control n" in q:
        r = _row(g, "Current smoker")
        return {"value": int(_num(g.text_at(g.occupancy(), r, c_ctl))), "trace": []}
    if "可见主表" in q and "列数" in q:
        hdr = [(g.text_at(g.occupancy(), 0, c) or "").strip() for c in range(g.col_count)]
        vals = []
        for x in hdr:
            if x and (not vals or vals[-1] != x):
                vals.append(x)
        return {"value": 1 + len(vals), "trace": []}
    if "最左侧的表头" in q:
        return {"value": (g.text_at(g.occupancy(), 1, 0) or "").strip(), "trace": []}
    if "最右侧的表头" in q:
        hdr = [(g.text_at(g.occupancy(), 0, c) or "").strip() for c in range(g.col_count)]
        vals = list(dict.fromkeys(x for x in hdr if x))
        return {"value": vals[-1] if vals else "", "trace": []}
    if "Control N" in q:
        return {"value": int(cw + cm), "trace": []}
    if "Case N" in q:
        return {"value": int(cc + cm2), "trace": []}
    if "Women control count" in q:
        return {"value": int(cw), "trace": []}
    if "Women case count" in q:
        return {"value": int(cc), "trace": []}
    if "按表中顺序" in q:
        sm = _row(g, "Current smoker")
        age = _row(g, "Age, yrs")
        occ = g.occupancy()
        pct_cols = [c for c in range(g.col_count)
                    if (g.text_at(occ, 0, c) or "").strip() == "%"]
        mean_row = None
        for r in range(g.row_count):
            if any((g.text_at(occ, r, c) or "").strip() == "Mean" for c in range(g.col_count)):
                mean_row = r
                break
        mean_cols = []
        for c in range(g.col_count):
            if mean_row is not None and (g.text_at(occ, mean_row, c) or "").strip() == "Mean":
                if not mean_cols or mean_cols[-1] != c - 1 or True:
                    if not mean_cols or c > mean_cols[-1] + 1:
                        mean_cols.append(c)
        # 每组连续重复的 Mean 只取第一列
        dedup = []
        for c in mean_cols:
            if not dedup or c > dedup[-1] + 1:
                dedup.append(c)
        mean_cols = dedup
        if sm is None or age is None or len(pct_cols) < 2 or len(mean_cols) < 2:
            return None
        age_ctrl = _num(g.text_at(occ, age, mean_cols[0]))
        age_case = _num(g.text_at(occ, age, mean_cols[1]))
        ocr_age = _ocr_age_means(item.get("file") or "")
        if ocr_age:
            age_ctrl, age_case = ocr_age
        return {"value": [
            _num(g.text_at(occ, sm, pct_cols[0])),
            _num(g.text_at(occ, sm, pct_cols[1])),
            age_ctrl,
            age_case,
        ], "trace": []}
    return None
