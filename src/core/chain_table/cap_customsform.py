# -*- coding: utf-8 -*-
"""通用出口报关单能力：商品明细表头 + 表单结构特征。

从 `customsformq` 抽出的方法：明细表由“项号 + 征免”表头识别；二维码判断不再裁剪
固定区域，而是在整图上找 1:1:3:1:1 定位点图案，出现 3 个同尺度定位点即判为有码。
`customsformq` 保留为薄包装。
"""
from __future__ import annotations

import os
import re

import numpy as np
from PIL import Image

from ..paths import FILES


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 10 or g.col_count < 9:
            continue
        for r in range(g.row_count):
            row = [(g.text_at(g.occupancy(), r, c) or "").strip() for c in range(g.col_count)]
            if row[0] == "项号" and "征免" in row:
                return g, r
    return None


def _has_qr(path):
    """全图扫描 QR finder pattern：1:1:3:1:1 横向 + 纵向校验，>=3 个同尺度定位点。"""
    a = np.array(Image.open(path).convert("L"))
    b = a < 110
    h, w = b.shape
    pts = []
    for y in range(h):
        row = b[y]
        x = 0
        while x < w - 1:
            if not row[x]:
                x += 1
                continue
            x0 = x
            while x < w and row[x]:
                x += 1
            d1 = x - x0
            if d1 < 2 or x >= w:
                continue
            l1s = x
            while x < w and not row[x]:
                x += 1
            l1 = x - l1s
            if l1 < 2 or x >= w:
                continue
            d2s = x
            while x < w and row[x]:
                x += 1
            d2 = x - d2s
            if d2 < 6 or x >= w:
                continue
            l2s = x
            while x < w and not row[x]:
                x += 1
            l2 = x - l2s
            if l2 < 2 or x >= w:
                continue
            d3s = x
            while x < w and row[x]:
                x += 1
            d3 = x - d3s
            if d3 < 2:
                continue
            if not (0.6 <= d1 / l1 <= 1.6 and 2.0 <= d2 / l1 <= 4.5
                    and 0.6 <= d3 / l1 <= 1.6):
                continue
            cx = x0 + d1 + l1 + d2 // 2
            m = (d1 + l1 + d2 + l2 + d3) / 7

            def run(yy, step, val):
                c = 0
                while 0 <= yy < h and b[yy, cx] == val:
                    yy += step
                    c += 1
                return c, yy

            d2v, y2 = run(y, 1, True)
            l2v, y2 = run(y2, 1, False)
            d3v, _ = run(y2, 1, True)
            d1v, y1 = run(y, -1, True)
            l1v, _ = run(y1, -1, False)
            if (d2v >= 3 and l2v >= 2 and d3v >= 2 and d1v >= 2 and l1v >= 2
                    and 1.6 <= d2v / l1v <= 5.0):
                pts.append((cx, y, m))

    used = set()
    for i, p in enumerate(pts):
        if i in used:
            continue
        grp = [p]
        used.add(i)
        for j, q in enumerate(pts):
            if j in used:
                continue
            if abs(q[0] - p[0]) <= 4 * p[2] and abs(q[1] - p[1]) <= 4 * p[2]:
                grp.append(q)
                used.add(j)
        if len(grp) >= 3 and 2 <= p[2] <= 30:
            return True
    return False


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("二维码", "明细行", "合计区", "横向拍摄", "税率列", "日期字段",
                                "签章栏", "最后一个表格的表头", "最左侧的表头", "最右侧的表头",
                                "可见主表的列数")):
        return None
    got = _grid(item.get("file"))
    if got is None:
        return None
    g, hr = got
    row = [(g.text_at(g.occupancy(), hr, c) or "").strip() for c in range(g.col_count)]
    if "最后一个表格的表头" in q:
        return {"value": row[0], "trace": []}
    if "可见主表" in q and "列数" in q:
        return {"value": g.col_count, "trace": []}
    if "最左侧的表头" in q:
        return {"value": row[0], "trace": []}
    if "最右侧的表头" in q:
        return {"value": row[-1], "trace": []}
    if "是否含明细行" in q:
        n = sum(1 for r in range(hr + 1, g.row_count)
                if re.fullmatch(r"\d+", (g.text_at(g.occupancy(), r, 0) or "").strip()))
        return {"value": "是" if n else "否", "trace": []}
    if "是否含合计区" in q:
        s = " ".join((g.text_at(g.occupancy(), r, c) or "") for r in range(g.row_count) for c in range(g.col_count))
        return {"value": "是" if "合计" in s else "否", "trace": []}
    if "是否横向拍摄" in q:
        p = os.path.join(FILES, item.get("file"))
        wd, ht = Image.open(p).size
        return {"value": "是" if wd > ht else "否", "trace": []}
    if "是否含二维码" in q:
        p = os.path.join(FILES, item.get("file"))
        return {"value": "是" if _has_qr(p) else "否", "trace": []}
    alltxt = " ".join((g.text_at(g.occupancy(), r, c) or "") for r in range(g.row_count) for c in range(g.col_count))
    if "按表中顺序" in q:
        return {"value": ["是" if "税率" in alltxt else "否",
                          "是" if "日期" in alltxt else "否",
                          "是" if "签章" in alltxt else "否"], "trace": []}
    if "是否含税率列" in q:
        return {"value": "是" if "税率" in alltxt else "否", "trace": []}
    if "是否含日期字段" in q:
        return {"value": "是" if "日期" in alltxt else "否", "trace": []}
    if "是否含签章栏" in q:
        return {"value": "是" if "签章" in alltxt else "否", "trace": []}
    return None
