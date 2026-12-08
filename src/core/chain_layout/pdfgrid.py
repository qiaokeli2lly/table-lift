# -*- coding: utf-8 -*-
"""PDF 文字层 + 矢量表格线 → 单元格级重建。

论文类 PDF（058~073）里有两条免费信息：
  1) 矢量线：横线就是行边界；
  2) 文字层：每个词带 bbox。
列边界不靠“空白通道”（论文表常只有组间横线，长标签会跨过通道），而是取**最细表头行**当列锚点，
再按词起点归列——和人对表的做法一致：先看表头有几列，再按列往里填。
"""
import os
import re

import fitz


def _page(path, page_no=0):
    return fitz.open(path)[page_no]


def _dedupe(items, tol=1.6):
    out = []
    for v, a, b in sorted(items):
        if out and abs(v - out[-1][0]) <= tol:
            p = out[-1]
            out[-1] = (p[0], min(p[1], a), max(p[2], b))
        else:
            out.append((v, a, b))
    return out


def _lines(page):
    hs = []
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                p1, p2 = it[1], it[2]
                if abs(p1.y - p2.y) <= 1.0 and abs(p1.x - p2.x) > 2:
                    hs.append((p1.y, min(p1.x, p2.x), max(p1.x, p2.x)))
            elif it[0] == "re":
                r = it[1]
                if r.height <= 1.2 and r.width > 2:
                    hs.append((r.y0, r.x0, r.x1))
    return _dedupe(hs)


def _table_boxes(hs, words=None):
    """先按 x 跨度连成块，再在块内按“明显大于正常行距的空隙”切表（一页多表靠这一步）。

    空隙里如果有成片文字，就不是表间空隙，而是**无横线的数据区**。
    064 的 Table 5 表头底线在 161.7、表底在 246.8，中间 85pt 是 8 行数据（行距 10pt），
    旧实现按 3x 中位行距切表，把整段数据区切走，只剩 2 行表头。
    """
    if not hs:
        return []
    blocks, cur = [], [hs[0]]
    for h in hs[1:]:
        prev = cur[-1]
        ov = min(h[2], prev[2]) - max(h[1], prev[1])
        span = max(1.0, min(h[2] - h[1], prev[2] - prev[1]))
        if ov >= 0.5 * span:
            cur.append(h)
        else:
            blocks.append(cur)
            cur = [h]
    blocks.append(cur)
    boxes = []
    for b in blocks:
        gaps = sorted(b[i + 1][0] - b[i][0] for i in range(len(b) - 1))
        med = gaps[len(gaps) // 2] if gaps else 0
        seg, start = [b[0]], 0
        parts = []
        for i in range(len(b) - 1):
            if med > 0 and b[i + 1][0] - b[i][0] > 3.0 * med:
                if words is not None:
                    ys_in = set()
                    for w in words:
                        yc = (w[1] + w[3]) / 2.0
                        if b[i][0] + 1.5 < yc < b[i + 1][0] - 1.5:
                            ys_in.add(round(yc / 4.0))
                    if len(ys_in) >= 5:
                        continue  # 成片文字 = 表内数据区，不切
                parts.append(b[start:i + 1])
                start = i + 1
        parts.append(b[start:])
        boxes += [p for p in parts if len(p) >= 2]
    out = []
    for b in boxes:
        y0, y1 = b[0][0], b[-1][0]
        x0 = min(h[1] for h in b)
        x1 = max(h[2] for h in b)
        if x1 - x0 < 80 or y1 - y0 < 8:
            continue
        out.append((x0, y0, x1, y1, [h[0] for h in b]))
    return out


def _words(page):
    return [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]


def _line_groups(ws, tol=3.0):
    ws = sorted(ws, key=lambda w: (w[1], w[0]))
    lines, cur = [], []
    for w in ws:
        if cur and abs(w[1] - cur[-1][1]) > tol:
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def _merge_words(ws, gap=4.6):
    """把同一格里的词并成单元格文本，间隙大于 gap 视为换列。"""
    ws = sorted(ws, key=lambda w: w[0])
    cells, cur = [], []
    for w in ws:
        if cur and w[0] - cur[-1][2] > gap:
            cells.append(cur)
            cur = []
        cur.append(w)
    if cur:
        cells.append(cur)
    return [(" ".join(x[4] for x in c), min(x[0] for x in c), max(x[2] for x in c)) for c in cells]


def _row_bands(words, ys):
    out = []
    for a, b in zip(ys, ys[1:]):
        ws = [w for w in words if a - 1 <= (w[1] + w[3]) / 2 < b - 0.5]
        if not ws:
            continue
        lines = _line_groups(ws)
        hs = [max(x[3] for x in ln) - min(x[1] for x in ln) for ln in lines]
        med = sorted(hs)[len(hs) // 2] if hs else 8
        if len(lines) == 1 or (b - a) < 2.2 * med:
            out.append([(a, b)])
            continue
        seg, top = [], a
        for i in range(len(lines) - 1):
            gap_c = (max(x[3] for x in lines[i]) + min(x[1] for x in lines[i + 1])) / 2.0
            if gap_c - top >= 0.5 * med:
                seg.append((top, gap_c))
                top = gap_c
        seg.append((top, b))
        out.append(seg)
    return out


def _seg_words(seg, words):
    return [w for w in words if seg[0] - 1 <= (w[1] + w[3]) / 2 < seg[1] - 0.5]


def _segs_overlap(s1, s2, words):
    """两段文字的 x 范围是否有重叠。重叠 = 同一逻辑行里的换行文字（`单项计提坏账准`/`备的应收账款`）。"""
    for a in _seg_words(s1, words):
        for b in _seg_words(s2, words):
            if min(a[2], b[2]) - max(a[0], b[0]) > 2:
                return True
    return False


def _merge_wrapped(bands, words):
    """同一横线区间内，把 x 重叠的相邻段并回一行。

    `_row_bands` 会在区间内按文字间隙再切一刀，于是一个“两行文字的单元格”会被切成
    `单项计提坏账准` / `4,881,245.42` / `备的应收账款` 三段。表头两行（类别 / 计提）
    左右错开、x 不重叠，因此不会被误并。

    门限：区间内超过 3 段就不合并 —— 那是无横线的数据区（064 的 Table 5 表头底线到表底
    之间有 8 个数据行，旧实现把它们并成 1 行）。
    """
    out = []
    for seg in bands:
        if len(seg) > 5:
            out.append([tuple(x) for x in seg])
            continue
        cur = [list(seg[0])]
        for s in seg[1:]:
            if _segs_overlap(cur[-1], s, words):
                cur[-1][1] = s[1]
            else:
                cur.append(list(s))
        out.append([tuple(x) for x in cur])
    return out


def _anchors(words, band, width):
    """取最细的那行表头当列锚点。"""
    ws = [w for w in words if band[0] - 1 <= (w[1] + w[3]) / 2 <= band[1] + 1]
    if not ws:
        return []
    lines = _line_groups(ws)
    best = max(lines, key=lambda ln: len(_merge_words(ln)))
    cells = _merge_words(best)
    if len(cells) < 2:
        return []
    return cells


def _bounds(cells, x0, x1):
    b = [x0]
    for a, c in zip(cells, cells[1:]):
        b.append((a[2] + c[1]) / 2.0)
    b.append(x1)
    return b


VTOL = 3.0


def _merge_edges(xs, tol=VTOL):
    """把靠得很近的边界合并成一条（同一根线可能有 0.1~1.4pt 的偏移，见 006 的 h=0.1/h=1.4 双线）。"""
    out = []
    for x in sorted(xs):
        if not out or x - out[-1] > tol:
            out.append(x)
        else:
            out[-1] = (out[-1] + x) / 2.0
    return out


def _col_edges(page, box):
    """列边界三源合并：竖线 x ／ 横线端点 x ／ 单元格矩形左右边。

    为什么需要三源：006 这类财报的表线是**分段绘制**的（表4 的横线分成
    89.9→168.5、228.1→441.0、442.4→505.5 三段，中间有缺口），`_table_boxes`
    按 x 跨度重叠连块，会把左右两段判成表外；只取竖线又拿不到外框（外框端点只
    出现在横线端点里）；只取文字锚点则多级表头的空列永远猜不出来。
    三源合并后 006.p2 表4 得到 8 个边界 = 7 列，与金标一致。
    """
    x0, y0, x1, y1 = box[0], box[1], box[2], box[3]
    xs = []
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                p1, p2 = it[1], it[2]
                if abs(p1.x - p2.x) <= 1.0 and abs(p1.y - p2.y) > 2:
                    a, b = min(p1.y, p2.y), max(p1.y, p2.y)
                    if b >= y0 - 1 and a <= y1 + 1 and x0 - 1 <= p1.x <= x1 + 1:
                        xs.append(p1.x)
                elif abs(p1.y - p2.y) <= 1.0 and abs(p1.x - p2.x) > 2:
                    # 横线端点只取“表框最左/最右”那两条：外框的左右边常常不是竖线，
                    # 只以横线端点的形式存在（006 表4 的 89.9 和 505.5）。
                    # 中间行的横线端点一律不收 —— 那样每行都有一条横线，端点会把表切成十几列。
                    if y0 - 1 <= p1.y <= y1 + 1:
                        for x in (p1.x, p2.x):
                            if (abs(x - x0) <= 3 or abs(x - x1) <= 3):
                                xs.append(x)
    # 不收 re（单元格矩形）：财报每格一个矩形，172 个端点会把 4 列切成 12 列。
    # 实测 006 的竖线恒等于“金标列数 − 1”，缺的正是左右外框，上面两条端点已补足。
    return _merge_edges(xs)


def _numeric_col(rows, c):
    vals = [r[c] for r in rows if c < len(r) and str(r[c]).strip()]
    if not vals:
        return False
    num = sum(1 for v in vals if re.fullmatch(r"[-+]?[\d.,]+%?|-|—", v.strip()))
    return num / len(vals) >= 0.6


def _align_edges(words, header_bands, flat, hi, bd, frac=0.5):
    """表头起点 + 数据列对齐 → 补「没有竖线」的列边界。

    064 的 Estimated from Fig. 4 下面两列（Total flow / Low flow）在数据区完全没有竖线，
    几何只给 6 条边界，第 2 层表头却在 363 和 430 各有一个起点，且 430 下方 8 行数据里
    7 行有词起点对齐 —— 这是真列边界，只是没画线。

    只扫**前两个 band**（真表头），不扫 flat 前几行：064 的 flat[2] 是数据行
    `Cathedral Peak | 2`，把它当表头会在 110 处插一条假边界，7 列变 8 列。
    """
    body = flat[hi + 1:]
    if len(body) < 2:
        return bd
    hist = {}
    for seg in body:
        seen = set(int(w[0] // 2) for w in _seg_words(seg, words))
        for k in seen:
            hist[k] = hist.get(k, 0) + 1
    need = max(2, int(len(body) * frac))
    add = []
    for seg in header_bands:
        for w in _seg_words(seg, words):
            k = int(w[0] // 2)
            if hist.get(k, 0) < need:
                continue
            if hist.get(k - 1, 0) >= need or hist.get(k + 1, 0) >= need:
                continue  # 同一根线在相邻分箱，已计过
            if all(abs(w[0] - b) > VTOL * 2 for b in bd) and all(abs(w[0] - a) > VTOL * 2 for a in add):
                add.append(w[0])
    if not add:
        return bd
    return _merge_edges(list(bd) + add)


def read(path, page_no=0):
    page = _page(path, page_no)
    hs = _lines(page)
    words = _words(page)
    out = []
    for box in _table_boxes(hs, words):
        x0, y0, x1, y1, ys = box
        bands = _row_bands(words, ys)
        # 只对表头区做换行合并：数据行之间 x 也重叠，全量合并会把 8 行压成 1 行（064）。
        bands = _merge_wrapped(bands, words)
        flat = [b for seg in bands for b in seg]
        if len(flat) < 2:
            continue
        anchors, hi = [], 0
        for i in range(min(3, len(flat))):
            a = _anchors(words, flat[i], x1 - x0)
            if len(a) > len(anchors):
                anchors, hi = a, i
        if len(anchors) < 2:
            continue
        bd = _col_edges(page, (x0, y0, x1, y1))
        if len(bd) < 3:
            # 064 无竖线，列边界只能靠表头文字锚点。两层表头要合并：
            # 第 1 层 6 个词、第 2 层 2 个词（Total/Low），并集才是完整 7 列。
            anchor_all = list(anchors)
            for i in range(1, min(3, len(flat))):
                cs = _anchors(words, flat[i], x1 - x0)
                if len(cs) >= len(anchors):
                    break  # 子表头的分类词只会比首层少；这里已经是数据行了
                for c in cs:
                    if all(abs(c[1] - a[1]) > VTOL for a in anchor_all):
                        anchor_all.append(c)
            anchor_all.sort(key=lambda c: c[1])
            bd = _bounds(anchor_all, x0, x1)
        else:
            bd = _align_edges(words, [s for b in bands[:2] for s in b], flat, hi, bd)
        rows = []
        ncol = max(0, len(bd) - 1)
        for i, (a, b) in enumerate(flat):
            ws = [w for w in words if a - 0.5 <= (w[1] + w[3]) / 2 <= b + 0.5]
            cells = [""] * ncol
            for w in sorted(ws, key=lambda w: w[0]):
                c = 0
                for k in range(ncol):
                    if w[0] >= bd[k] - 1:
                        c = k
                cells[c] = (cells[c] + " " + w[4]).strip() if cells[c] else w[4]
            rows.append(cells)
        # 长标签溢出到右侧数值列：把非数值内容退回左侧第一个非数值列。
        # 只对表头以下的行做 —— 表头行本来就全是文字，退回会把 `期初余额` 并进 `类别`。
        for r in rows[hi + 1:]:
            for c in range(len(r) - 1, 0, -1):
                if not str(r[c]).strip():
                    continue
                if _numeric_col(rows, c) and not re.fullmatch(r"[-+]?[\d.,]+%?|-|—", str(r[c]).strip()):
                    j = c - 1
                    while j > 0 and _numeric_col(rows, j):
                        j -= 1
                    r[j] = (str(r[j]) + " " + str(r[c])).strip()
                    r[c] = ""
        out.append({"bbox": [round(v, 1) for v in box[:4]], "rows": rows,
                    "header_depth": hi + 1, "anchors": [a[0] for a in anchors],
                    "edges": [round(x, 1) for x in bd]})
    return out


def header_cells(path, page_no=0):
    """每张表的表头单元格文本（按 x 排序），用于“表头缺了最左标签列”时补名。

    只返回**最细的那一行表头**，所以叶子列数 = len(结果)；调用方必须自己校验列数一致才可用。
    """
    page = _page(path, page_no)
    hs = _lines(page)
    words = _words(page)
    out = []
    for box in _table_boxes(hs):
        x0, y0, x1, y1, ys = box
        bands = [b for seg in _row_bands(words, ys) for b in seg]
        best = []
        for b in bands[:3]:
            cells = _anchors(words, b, x1 - x0)
            if len(cells) > len(best):
                best = cells
        if best:
            out.append({"bbox": [round(v, 1) for v in box[:4]],
                        "cells": [c[0] for c in best],
                        "x0": x0, "x1": x1, "y0": y0, "y1": y1})
    return out


def to_sections(path, page_no=0):
    """转成项目统一的 sections 结构；表头两层时保留 leaf path。"""
    secs = []
    for tb in read(path, page_no):
        rows = tb["rows"]
        depth = tb.get("header_depth") or 1
        head = rows[:depth]
        body = rows[depth:]
        if not body:
            continue
        cols = []
        for c in range(len(rows[0])):
            path_col = []
            for h in head:
                v = str(h[c]).strip() if c < len(h) else ""
                if v and (not path_col or path_col[-1] != v):
                    path_col.append(v)
            cols.append({"path": path_col or [""]})
        secs.append({"caption": "", "type": "matrix", "qty": "", "each": "", "page_no": "",
                     "label": "", "notes": [], "levels": [], "columns": cols,
                     "rows": [[str(x) for x in r] for r in body],
                     "bbox_pdf": tb["bbox"]})
    return secs
