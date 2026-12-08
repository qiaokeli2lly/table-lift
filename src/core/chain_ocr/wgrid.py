# -*- coding: utf-8 -*-
"""wgrid.py —— 无线表读法：没有框线时，用文字块自己把行列“聚”出来。

依据（不是我想的）：
  · MinerU / PaddleOCR / PdfTable 都把表先分成 wired / wireless 两类，各用一套读法：
    有线表靠框线分割重建网格；无线表靠文字块的布局分析（RapidTable/SLANet 或用对齐度聚类）。
    见 MinerU "Wired vs Wireless Table Detection"、PaddleOCR 通用表格识别v2、arXiv:2409.05125。
  · 无线表的经典非模型做法（楚识科技《从规则有线到灵活无界的表格重构策略》、
    GTE WACV2021）：取所有文字块坐标 → 用水平/垂直投影得候选行列边界 →
    按中心点/左右边界的对齐度聚类，把文字块归入行列。
  · GTE 还给了个保险：如果图上有框线，最终行/列数不得少于“框线数 + 1”。

这份实现只做两件事：一维聚类定行、一维聚类定列，然后按“框落在哪些行列之间”定跨度。
不做语义分组、不猜表头——那是上层的事。
"""
import bisect

from ..shared import providers


def _cluster(vals, tol):
    """一维聚类：相邻值差 ≤ tol 归一类，返回每类中心。"""
    if not vals:
        return []
    vs = sorted(vals)
    groups, cur = [], [vs[0]]
    for v in vs[1:]:
        if v - cur[-1] <= tol:
            cur.append(v)
        else:
            groups.append(cur)
            cur = [v]
    groups.append(cur)
    return [sum(g) / len(g) for g in groups]


def _merge_close(centers, min_gap):
    """两类中心挨得太近就并（一行里上下两小行文字，不该算两行）。"""
    if not centers:
        return []
    out = [centers[0]]
    for c in centers[1:]:
        if c - out[-1] < min_gap:
            out[-1] = (out[-1] + c) / 2
        else:
            out.append(c)
    return out


def _edges(centers, lo, hi):
    """类中心 → 区间边界（相邻中心取中点，两端外扩到内容外沿）。"""
    if len(centers) == 1:
        return [lo, hi]
    mids = [(a + b) / 2 for a, b in zip(centers, centers[1:])]
    return [lo] + mids + [hi]


def grid(lines, y_tol=None, row_frac=0.25, min_gap=5):
    """文字块 → (xs, ys) 网格边界。

    列不靠“左右边界聚类”（每行边距抖几像素就多一列，021 实测 3 列被读成 12 列），
    改用**垂直投影**：某条竖带在超过 (1-row_frac) 的行里都没有字，才算列分隔。
    这正是无线表文献里的做法（楚识：水平/垂直投影得候选行列边界；GTE：按对齐度聚类）。
    """
    if not lines:
        return None
    hs = sorted(max(4.0, l["h"] or 4.0) for l in lines)
    h_med = hs[len(hs) // 2]
    y_tol = y_tol if y_tol is not None else 0.6 * h_med

    yc = _cluster([l["cy"] for l in lines], y_tol)
    yc = _merge_close(yc, 0.55 * h_med)
    top = min(l["cy"] - (l["h"] or 0) / 2 for l in lines)
    bot = max(l["cy"] + (l["h"] or 0) / 2 for l in lines)
    ys = _edges(yc, top, bot)

    # 每一“行”一条覆盖带
    bands = []
    for i in range(len(ys) - 1):
        a, b = ys[i], ys[i + 1]
        boxes = [l for l in lines if a <= l["cy"] < b]
        if boxes:
            bands.append(boxes)
    if not bands:
        return None
    left = min(l["cx"] - (l["w"] or 0) / 2 for l in lines)
    right = max(l["cx"] + (l["w"] or 0) / 2 for l in lines)
    W = int(right - left) + 1
    cover = [0] * W
    for boxes in bands:
        mask = [False] * W
        for l in boxes:
            x0 = int(l["cx"] - (l["w"] or 0) / 2 - left)
            x1 = int(l["cx"] + (l["w"] or 0) / 2 - left)
            for x in range(max(0, x0), min(W, x1 + 1)):
                mask[x] = True
        for x in range(W):
            if mask[x]:
                cover[x] += 1

    n = len(bands)
    ok = [c == 0 for c in cover]           # 完全空白
    thin = [c <= max(0.0, row_frac * n) for c in cover]   # 只有零星行有字（标题跨行）
    sep = [a or b for a, b in zip(ok, thin)]
    # 太窄的空隙不算分隔（字间空隙）
    runs, s = [], None
    for x, v in enumerate(sep):
        if v and s is None:
            s = x
        elif not v and s is not None:
            runs.append((s, x - 1))
            s = None
    if s is not None:
        runs.append((s, W - 1))
    cuts = [x for a, b in runs if b - a + 1 >= min_gap for x in [(a + b) // 2]]
    xs = [left] + [left + c for c in cuts] + [right]
    # 去掉过窄的列
    xs2 = [xs[0]]
    for x in xs[1:]:
        if x - xs2[-1] >= 6:
            xs2.append(x)
    if xs2[-1] < right:
        xs2[-1] = right
    return ys, xs2


def build(lines):
    """→ {n_rows,n_cols,cells,spans}。一个文字块跨几列/几行，就记成 colspan/rowspan。"""
    g = grid(lines)
    if not g:
        return None
    ys, xs = g
    n_rows, n_cols = len(ys) - 1, len(xs) - 1
    if n_rows < 1 or n_cols < 1:
        return None
    mat = [[""] * n_cols for _ in range(n_rows)]
    spans = []
    bucket = {}
    for l in lines:
        x0, x1 = l["cx"] - (l["w"] or 0) / 2, l["cx"] + (l["w"] or 0) / 2
        y0, y1 = l["cy"] - (l["h"] or 0) / 2, l["cy"] + (l["h"] or 0) / 2
        c0 = max(0, bisect.bisect_right(xs, x0) - 1)
        c1 = min(n_cols - 1, max(c0, bisect.bisect_left(xs, x1) - 1))
        r0 = max(0, bisect.bisect_right(ys, (y0 + y1) / 2) - 1)
        bucket.setdefault((r0, c0), []).append((len(spans), l, c1 - c0 + 1))
    for (r, c), items in bucket.items():
        items.sort(key=lambda t: (t[1]["cy"], t[1]["cx"]))
        mat[r][c] = " ".join(t[1]["text"] for t in items).strip()
        cs = max(t[2] for t in items)
        if cs > 1:
            spans.append([r, c, 1, cs])
            for j in range(1, cs):
                if c + j < n_cols:
                    mat[r][c + j] = ""
    return {"n_rows": n_rows, "n_cols": n_cols, "cells": mat, "spans": spans,
            "rows_centers": ys, "cols_centers": xs}


def read_page(path, max_lines=400):
    """整页 OCR（官方高精识别）→ 无线表网格。"""
    r = providers.ocr_words(path)
    if not r.get("ok"):
        return None, r
    lines = [l for l in r["lines"] if l["text"]][:max_lines]
    return build(lines), {"n": len(lines)}
