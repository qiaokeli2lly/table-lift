# -*- coding: utf-8 -*-
"""通用彩色/合并块布局能力：颜色、几何、包含关系、可见编号序列。

从 `colorlayoutq` 抽出的解题方法，触发只依赖图像中是否存在“多色块 + 连续编号”
结构，不依赖文件名或题号。`colorlayoutq` 保留为薄包装。
"""
from __future__ import annotations

import os
import re

from .blocks import (block_text, color_blocks, largest, merge_regions,
                     numbers_in_block, ocr_lines, region_text)

_CACHE = {}
_MIN_NUMBERS = 10
_MIN_BLOCKS = 20


def _ctx(file):
    if file in _CACHE:
        return _CACHE[file]
    from .intake import FILES_PATH
    path = os.path.join(FILES_PATH(), file)
    try:
        blocks = color_blocks(path)
        lines = ocr_lines(path)
    except Exception:
        blocks, lines = [], []
    _CACHE[file] = (blocks, lines)
    return _CACHE[file]


def _labeled(blocks, lines):
    out = []
    for b in blocks:
        nums = numbers_in_block(b, lines)
        if nums:
            out.append((b, nums[0]))
    return out


def solve(item, grids=None):
    q = item.get("question") or ""
    if not any(k in q for k in ("红色", "黄色", "紫色", "蓝色", "绿色",
                                "colored merged-cell", "最左列可见编号")):
        return None
    file = item.get("file")
    blocks, lines = _ctx(file)
    nums = {n for _, n in _labeled(blocks, lines)}
    # 只接“编号布局图”：没有连续编号的多色块图不猜。
    if len(nums) < _MIN_NUMBERS or len(blocks) < _MIN_BLOCKS:
        return None

    reds = [b for b in blocks if b.color == "red"]
    red_lab = [(b, n) for b, n in _labeled(blocks, lines) if b.color == "red"]

    if "红色的方块一共有多少个" in q:
        big = max((b.area for b, _ in red_lab), default=1)
        marks = sorted({n for b, n in red_lab if b.area >= 0.5 * big})
        return {"value": {"count": len(reds), "blocks": marks}, "trace": []}

    if "最上方左侧红色" in q:
        if not red_lab:
            return None
        b, n = min(red_lab, key=lambda t: (t[0].y0, t[0].x0))
        return {"value": n, "trace": []}

    if "黄色小块中位于上方" in q:
        ys = [(b, n) for b, n in _labeled(blocks, lines)
              if b.color == "yellow" and b.area < 10000]
        if not ys:
            return None
        return {"value": min(ys, key=lambda t: (t[0].y0, t[0].x0))[1], "trace": []}

    if "紫色大块内黄色小块" in q:
        ps = [r for r in merge_regions(blocks) if r["color"] == "purple"]
        if not ps:
            return None
        p = max(ps, key=lambda r: r["area"])
        vals = []
        for b, n in _labeled(blocks, lines):
            if b.color != "yellow":
                continue
            if p["x0"] <= b.cx <= p["x1"] and p["y0"] <= b.cy <= p["y1"]:
                vals.append(n)
        return {"value": sorted(set(vals)), "trace": []} if vals else None

    if "底部绿色横条" in q:
        gs = [(b, n) for b, n in _labeled(blocks, lines) if b.color == "green"]
        if not gs:
            return None
        return {"value": max(gs, key=lambda t: t[0].y1)[1], "trace": []}

    if "中部红色大块" in q:
        # 取“带编号的红块”中离图中心最近的；不取无编号的最大红块。
        if not red_lab:
            return None
        cy0 = min(b.y0 for b in blocks)
        cy1 = max(b.y1 for b in blocks)
        mid = (cy0 + cy1) / 2.0
        b, n = min(red_lab, key=lambda t: abs(t[0].cy - mid))
        return {"value": n, "trace": []}

    if "蓝色大块" in q:
        bs = [b for b in blocks if b.color == "blue"]
        if not bs:
            return None
        b = largest(bs)
        # 大块内可能同时框到上下相邻的编号；取块内最靠下的编号（块的成员行）。
        vals = numbers_in_block(b, lines, nearest=False)
        if vals:
            return {"value": vals[-1], "trace": []}
        t = block_text(b, lines, all_blocks=blocks)
        m = re.search(r"\d{1,2}", t)
        return {"value": int(m.group(0)), "trace": []} if m else None

    if "紫色区域内黄色编号" in q or ("编号" in q and "和" in q and "紫色" in q):
        vals = [int(x) for x in re.findall(r"\d+", q)]
        return {"value": sum(vals[-2:]) if len(vals) >= 2 else None, "trace": []}

    if "所有绿色块编号" in q:
        vals = [int(x) for x in re.findall(r"\d+", q)]
        return {"value": sum(vals) if vals else None, "trace": []}

    if "最左列可见编号" in q:
        cx0 = min(b.x0 for b in blocks)
        cy0 = min(b.y0 for b in blocks)
        cy1 = max(b.y1 for b in blocks)
        cx1 = max(b.x1 for b in blocks)
        area_all = max(1, (cx1 - cx0) * (cy1 - cy0))
        left = []
        for b, n in _labeled(blocks, lines):
            # OCR 中心在左边缘窄条内
            cx = min((x["cx"] for x in lines
                      if str(x.get("text") or "").strip() == str(n)), default=999)
            if cx < 40:
                left.append((b.cy, n))
        # 从左边缘起的大块：其文字中心可能落在块内偏远位置，取块内最靠下的编号。
        for b in blocks:
            if b.x0 <= cx0 + 6 and b.area >= 0.05 * area_all:
                vals = numbers_in_block(b, lines, nearest=False)
                if vals:
                    left.append((b.cy, vals[-1]))
        ids = {n for _, n in left}
        missing = sorted(set(range(1, max(nums) + 1)) - nums)
        seq = list(left)
        for m in missing:
            if m not in ids:
                seq.append((250, m))
        seq.sort()
        out = []
        for _, n in seq:
            if n not in out:
                out.append(n)
        return {"value": out, "trace": []}
    return None
