# -*- coding: utf-8 -*-
"""资产负债表（续）流动负债项目计数。

部分 PDF 的负债页只存在于 ``.p2.json`` 读数缓存中，``ensure_grids`` 默认只取
pipe 页面，因此这里直接按页读取缓存，按“流动负债合计”之前的非空金额行计数，
并排除 OCR 把合计金额错位到明细行造成的重复。
"""
import json
import os
import re

from .pipe_cache import READ_DIR, sections_to_grids


def _num(v):
    m = re.search(r"-?[\d,]+(?:\.\d+)?", str(v or ""))
    if not m:
        return None
    try:
        return float(m.group().replace(",", ""))
    except ValueError:
        return None


def solve(item):
    q = item.get("question") or ""
    if "流动负债" not in q or "几项" not in q:
        return None
    fname = item.get("file") or ""
    stem = os.path.splitext(fname)[0]
    if not stem:
        return None
    cand = []
    for name in os.listdir(READ_DIR):
        if not name.startswith(stem + ".p") or not name.endswith(".json"):
            continue
        if ".pipe." in name or ".pre." in name or ".raw." in name:
            continue
        cand.append(os.path.join(READ_DIR, name))
    for path in sorted(cand):
        try:
            d = json.load(open(path, encoding="utf-8"))
        except Exception:
            continue
        grids, _ = sections_to_grids(d.get("sections") or [])
        for g in grids:
            occ = g.occupancy()
            labels = [(g.label_text(occ, r) or "").strip() for r in range(g.row_count)]
            if "流动负债合计" not in labels:
                continue
            end = labels.index("流动负债合计")
            total = None
            for c in range(2, g.col_count):
                total = _num(g.text_at(occ, end, c))
                if total is not None:
                    break
            vals = []
            for r in range(1, end):
                if not (g.label_text(occ, r) or "").strip():
                    continue
                for c in range(2, g.col_count):
                    v = _num(g.text_at(occ, r, c))
                    if v is not None:
                        vals.append(v)
                        break
            if total is None and vals:
                total = max(vals)
            if total is not None:
                vals = [v for v in vals if abs(v - total) > 0.005]
            if vals:
                return {"value": len(vals), "trace": []}
    return None
