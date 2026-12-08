# -*- coding: utf-8 -*-
"""通用彩色块/合并块几何工具。

只回答“图像里有哪些颜色块、块覆盖哪些行列、块内有什么文字”，
不按文件名、题号或题目措辞分支。q 模块负责把题目映射到这些通用查询。
"""
from __future__ import annotations

import colorsys
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable

import numpy as np
from PIL import Image
from scipy import ndimage


@dataclass
class ColorBlock:
    color: str
    rgb: tuple[int, int, int]
    area: int
    x0: int
    x1: int
    y0: int
    y1: int
    cx: float
    cy: float

    @property
    def width(self):
        return self.x1 - self.x0 + 1

    @property
    def height(self):
        return self.y1 - self.y0 + 1

    def contains(self, x, y, pad=0):
        return (self.x0 - pad <= x <= self.x1 + pad
                and self.y0 - pad <= y <= self.y1 + pad)


def _color_name(rgb):
    """按 HSV 粗分颜色名；只用于“红色/黄色/绿色”这类视觉谓词，不用于答案。"""
    r, g, b = [int(v) / 255.0 for v in rgb]
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if v < 0.18:
        return "black"
    if s < 0.16:
        return "gray"
    if h < 0.035 or h >= 0.96:
        return "red"
    if h < 0.11:
        return "orange"
    if h < 0.20:
        return "yellow"
    if h < 0.42:
        return "green"
    if h < 0.55:
        return "cyan"
    if h < 0.72:
        return "blue"
    if h < 0.85:
        return "purple"
    return "red"


def _default_min_area(h, w):
    # 允许小色块，但滤掉边框/抗锯齿碎片；阈值按图面积缩放，不按文件。
    return max(60, int(h * w * 0.0004))


def color_blocks(path, min_area=None, quantize=16, include_gray=False):
    """返回图中饱和色连通块，按 (y0,x0) 排序。

    先按 HSV 归到颜色名，再在“同色名”掩码上做连通域：这样同一种颜色的
    抗锯齿/深浅变化不会碎成很多块，而被黑框隔开的两块仍保持独立。
    白/灰/黑默认不当彩色块；include_gray=True 时把灰色填充也当块
    （用于灰色合并单元格，不用于文字/边框）。
    """
    a = np.array(Image.open(path).convert("RGB"))
    h, w = a.shape[:2]
    if min_area is None:
        min_area = _default_min_area(h, w)
    hi = a.max(axis=2)
    lo = a.min(axis=2)
    saturated = (hi - lo >= 35) & (hi >= 40)
    q = (a // int(quantize)) * int(quantize)
    # 量化色 -> 颜色名；只对饱和区域实际出现的颜色建映射。
    base_mask = saturated.copy()
    if include_gray:
        base_mask |= (hi - lo < 12) & (hi >= 120) & (hi <= 230)
    colors = np.unique(q[base_mask].reshape(-1, 3), axis=0)
    name_of = {tuple(int(v) for v in c): _color_name(c) for c in colors}
    names = sorted({n for n in name_of.values()
                    if n not in ("black",) and (include_gray or n != "gray")})
    name_index = {n: i for i, n in enumerate(names)}
    name_img = np.full((h, w), -1, dtype=np.int16)
    for c, n in name_of.items():
        if n in name_index:
            name_img[np.all(q == c, axis=2)] = name_index[n]
    out = []
    for name in names:
        mask = (name_img == name_index[name])
        if name != "gray":
            mask &= saturated
        if int(mask.sum()) < min_area:
            continue
        lab, n = ndimage.label(mask, structure=np.ones((3, 3)))
        if not n:
            continue
        sizes = ndimage.sum(mask, lab, range(1, n + 1))
        for i, s in enumerate(sizes, 1):
            if int(s) < min_area:
                continue
            ys, xs = np.where(lab == i)
            bw = int(xs.max()) - int(xs.min()) + 1
            bh = int(ys.max()) - int(ys.min()) + 1
            if bw < 8 or bh < 8:
                continue
            # 灰色表格线/边框会连成一张大网；只保留真正填充的灰色单元格。
            if name == "gray" and s / float(max(1, bw * bh)) < 0.25:
                continue
            # 该连通域的主色：取掩码内量化色均值，用于展示/排序。
            rgb = tuple(int(v) for v in q[ys, xs].mean(axis=0))
            out.append(ColorBlock(
                color=name, rgb=rgb,
                area=int(s), x0=int(xs.min()), x1=int(xs.max()),
                y0=int(ys.min()), y1=int(ys.max()),
                cx=float(xs.mean()), cy=float(ys.mean())))
    out.sort(key=lambda b: (b.y0, b.x0, -b.area))
    return out


@lru_cache(maxsize=64)
def _ocr_cached(path, mtime):
    from core.shared import providers
    r = providers.ocr_words(path)
    lines = []
    for x in (r.get("lines") or []):
        t = str(x.get("text") or "").strip()
        if not t:
            continue
        lines.append({"text": t, "cx": float(x.get("cx") or 0),
                      "cy": float(x.get("cy") or 0)})
    return lines


def ocr_lines(path):
    """OCR 行（中心坐标）。按路径+mtime 缓存，避免同一轮重复调模型。"""
    try:
        st = os.stat(path)
        key = (os.path.abspath(path), int(st.st_mtime))
        return _ocr_cached(key[0], key[1])
    except OSError:
        return []


def normalize_span_text(text):
    """把 OCR 的 Span 写法归一为 ``RowSpan="n"`` / ``ColumnSpan="n"``。

    只做文字归一，不改变数字；兼容 Column Span、ColumnSpan=2"、全角引号等。
    """
    s = re.sub(r"[\u00a0\u3000]", " ", str(text or ""))
    s = re.sub(r"[“”]", '"', s)
    s = re.sub(r"\s+", " ", s).strip()

    def repl(m):
        return '%sSpan="%s"' % (m.group(1).capitalize(), m.group(2))

    s = re.sub(r"\b(Row|Column)\s*Span\s*=\s*[\"']?\s*(\d+)\s*[\"']?", repl, s, flags=re.I)
    # 两个注解粘在一起时拆成两行，保留原顺序。
    s = re.sub(r'(RowSpan="\d+")\s*(ColumnSpan="\d+")', r"\1\n\2", s)
    s = re.sub(r'(ColumnSpan="\d+")\s*(RowSpan="\d+")', r"\1\n\2", s)
    return s.strip()


def canonical_span_text(text):
    """合并重复的 Span 注解，按 RowSpan、ColumnSpan 去重输出。

    只处理纯 Span 文本；普通文字保持原样。
    """
    s = normalize_span_text(text)
    rs = []
    cs = []
    for m in re.finditer(r'RowSpan="(\d+)"', s):
        if m.group(1) not in rs:
            rs.append(m.group(1))
    for m in re.finditer(r'ColumnSpan="(\d+)"', s):
        if m.group(1) not in cs:
            cs.append(m.group(1))
    if not rs and not cs:
        return s
    rest = re.sub(r'(Row|Column)Span="\d+"', "", s)
    rest = re.sub(r"[\s\n]+", " ", rest).strip(" ,;")
    parts = ['RowSpan="%s"' % v for v in rs] + ['ColumnSpan="%s"' % v for v in cs]
    return "\n".join(parts) if not rest else (rest + "\n" + "\n".join(parts))


def block_text(block, lines, pad=None, all_blocks=None):
    """块内 OCR 文本，按从上到下、从左到右拼接。

    pad 默认随块高缩放，避免大块中心文字因彩色边框被裁掉；若给了
    all_blocks，则同一文字落在别的颜色块里时不归本块（例如蓝块旁的黄块编号）。
    """
    if pad is None:
        pad = max(2, min(14, int(0.12 * max(1, block.height))))
    inside = [x for x in lines if block.contains(x["cx"], x["cy"], pad=pad)]
    if all_blocks:
        keep = []
        for x in inside:
            other = [b for b in all_blocks
                     if b is not block and b.color != block.color
                     and b.contains(x["cx"], x["cy"], pad=0)]
            if not other:
                keep.append(x)
        inside = keep
    inside.sort(key=lambda x: (x["cy"], x["cx"]))
    raw = "\n".join(x["text"] for x in inside).strip()
    txt = canonical_span_text(raw)
    # 两个注记在原图同一行连着写时保留空格；分行写的继续用换行。
    if re.search(r'RowSpan="\d+"[^\n]*ColumnSpan\s*=\s*"?\d+', raw):
        txt = re.sub(r'(RowSpan="\d+")\n(ColumnSpan="\d+")', r"\1 \2", txt)
    return txt


def _axis_span(lo, hi, centers):
    """把像素区间映射到最近的一组轴中心，返回 (start, span)。"""
    if not centers:
        return 0, 1
    cs = sorted(float(x) for x in centers)
    inside = [i for i, c in enumerate(cs) if lo - 2 <= c <= hi + 2]
    if inside:
        return inside[0], inside[-1] - inside[0] + 1
    mid = (lo + hi) / 2.0
    i = min(range(len(cs)), key=lambda k: abs(cs[k] - mid))
    return i, 1


def axis_centers(lines, pattern, axis="cy"):
    """从 OCR 行提取轴中心；pattern 匹配文本，返回按坐标排序的中心列表。"""
    vals = []
    for x in lines:
        m = re.search(pattern, x["text"], re.I)
        if m:
            vals.append((x[axis], int(m.group(1)) if m.groups() else 0))
    vals.sort()
    return [v for v, _ in vals]


def _row_label_number(text):
    """识别 OCR 的 Row 标签：Row 1 / Rowl / Row3 / ROw 5 / ROw/。"""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    m = re.search(r"^R[Oo][Ww]\s*[/lL]?\s*(\d+)?$", s)
    if not m:
        return None
    if m.group(1):
        return int(m.group(1))
    # 只有 Rowl / ROw/：l 常是 1，/ 常是 7（OCR 缺笔）。
    tail = re.sub(r"^R[Oo][Ww]\s*", "", s)
    return 1 if tail.lower() == "l" else 7 if tail == "/" else None


def row_axis_centers(lines, row_count=None):
    """从 OCR 提取 Row n 的 y 中心；缺行用相邻间距线性补齐。"""
    found = {}
    for x in lines:
        n = _row_label_number(x["text"])
        if n is not None:
            found[n] = float(x["cy"])
    if not found:
        return []
    max_n = int(row_count or max(found))
    for n in range(1, max_n + 1):
        if n in found:
            continue
        below = [k for k in found if k > n]
        above = [k for k in found if k < n]
        if above and below:
            a, b = max(above), min(below)
            t = (n - a) / float(b - a)
            found[n] = found[a] + t * (found[b] - found[a])
        elif above:
            found[n] = found[max(above)] + (n - max(above)) * 20.0
        elif below:
            found[n] = found[min(below)] - (min(below) - n) * 20.0
    return [found[n] for n in range(1, max_n + 1) if n in found]


def layout_blocks(blocks, lines, row_centers=None, col_centers=None, row_count=None):
    """给每个颜色块补 row/col/rowspan/colspan 和块内文字。

    row_centers/col_centers 可由 OCR 的 Row n / A-F 行给出；没有时只返回 bbox。
    """
    if row_centers is None:
        row_centers = row_axis_centers(lines, row_count=row_count)
    if col_centers is None:
        col_centers = axis_centers(lines, r"^[A-Z]$", "cx")
    out = []
    for b in blocks:
        d = {"block": b, "text": block_text(b, lines)}
        if row_centers:
            d["row"], d["rowspan"] = _axis_span(b.y0, b.y1, row_centers)
        if col_centers:
            d["col"], d["colspan"] = _axis_span(b.x0, b.x1, col_centers)
        out.append(d)
    return out


def merge_regions(blocks, gap=6, align=4):
    """把同一颜色、被细表格线切开的连通块合成“大块”。

    只做几何合组，不改原始 blocks；计数仍用原始块，问“大块/区域”时才用本结果。
    合并条件：同色，且上边界对齐并横向相邻，或左边界对齐并纵向相邻。
    """
    parent = list(range(len(blocks)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        a, b = find(i), find(j)
        if a != b:
            parent[b] = a

    for i, a in enumerate(blocks):
        for j in range(i + 1, len(blocks)):
            b = blocks[j]
            if a.color != b.color:
                continue
            xgap = max(0, max(a.x0, b.x0) - min(a.x1, b.x1))
            ygap = max(0, max(a.y0, b.y0) - min(a.y1, b.y1))
            same_top = abs(a.y0 - b.y0) <= align
            same_left = abs(a.x0 - b.x0) <= align
            if (same_top and xgap <= gap) or (same_left and ygap <= gap):
                union(i, j)
    groups = {}
    for i, b in enumerate(blocks):
        groups.setdefault(find(i), []).append(b)
    out = []
    for members in groups.values():
        out.append({
            "color": members[0].color,
            "blocks": members,
            "members": members,
            "area": sum(b.area for b in members),
            "x0": min(b.x0 for b in members),
            "x1": max(b.x1 for b in members),
            "y0": min(b.y0 for b in members),
            "y1": max(b.y1 for b in members),
            "cx": sum(b.cx * b.area for b in members) / max(1, sum(b.area for b in members)),
            "cy": sum(b.cy * b.area for b in members) / max(1, sum(b.area for b in members)),
        })
    out.sort(key=lambda d: (d["y0"], d["x0"]))
    return out


def region_text(region, lines, all_blocks=None):
    """大块文字：只在成员块内取字，避免把洞里/旁边的其他颜色编号算进来。"""
    texts = []
    for b in region["members"]:
        t = block_text(b, lines, all_blocks=all_blocks)
        if t:
            texts.append((b.y0, b.x0, t))
    texts.sort()
    seen = []
    for _, _, t in texts:
        if t not in seen:
            seen.append(t)
    return "\n".join(seen)


def numbers_in_block(block, lines, pad=None, nearest=False):
    """块内 1–2 位编号；nearest=True 时按离块中心由近到远排序。"""
    if pad is None:
        pad = max(2, min(14, int(0.12 * max(1, block.height))))
    out = []
    for x in lines:
        m = re.fullmatch(r"\d{1,2}", str(x.get("text") or "").strip())
        if m and block.contains(x["cx"], x["cy"], pad=pad):
            out.append((x["cx"], x["cy"], int(m.group(0))))
    if nearest:
        out.sort(key=lambda t: (abs(t[0] - block.cx) + abs(t[1] - block.cy)))
    else:
        out.sort(key=lambda t: (t[1], t[0]))
    return [n for _, _, n in out]


def text_in_block_any(block, lines, pad=None):
    """不看颜色冲突的块内文字（用于 OCR 中心偏出彩色块的情况）。"""
    return block_text(block, lines, pad=pad, all_blocks=None)



def blocks_of_color(blocks, color):
    return [b for b in blocks if b.color == color]


def largest(blocks):
    return max(blocks, key=lambda b: b.area) if blocks else None


def smallest(blocks):
    return min(blocks, key=lambda b: b.area) if blocks else None
