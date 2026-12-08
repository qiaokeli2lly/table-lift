"""ASCII/等宽字符画的框线检测与网格重建。

为什么单独一层：
  093 是终端输出风格的表格，框线是 `+ - | = .` 这些字符本身，不是绘图线。
  `geom.py` 把字符笔画当成像素线，列数从 3 数成 5，整条几何路线失效。

判据（只看分布，不认字符）：
  一条线必须同时满足两条 ——
    cover   ：该行/列上暗像素占区间的比例 >= min_cover
    max_gap ：所有相邻暗像素的最大间隙 <= max_gap
  为什么两条都要：
    - 只看 cover，虚线（`+----+` 的短划占空比约 0.4）抓不到；
    - 只看 cover 而且把桶数写死，窄列里一个字符就能沾满所有桶，文字行会被误判成线；
    - 只看 max_gap，密集排版的文字行也会满足（单词间空档只有几个像素）。
  两者相乘后：虚线（间隙 <= 7）过、整行文字（间隙可达 20+）不过。

  第三条 —— 跨度：
    上两条分不开"短词"和"线"，因为等宽字体一个 11 字符的词 cover 也能到 0.45，
    比虚线（0.41）还高。真正的区别是**跨度**：框线横贯整格、首尾都贴到格边
    （093 的 `+-----+` 跨度 1.0），文字只占中间（`perturbations` 跨度 0.54）。

  第四条 —— 厚度：
    线只有 1~2 像素高，字符有 7~9 像素，所以上下邻行的暗像素远少于本行。

  分段：合并格里的横线只跨它自己那几列（093 的 `+-----+` 只跨中/右两列，
  全宽只有 41%），全宽统计会漏。所以先求全宽线，再在每条列/行区间内
  单独找一次，取并集。
"""
import re

from PIL import Image
import numpy as np

MIN_COVER = 0.30
MIN_SPAN = 0.85
MAX_GAP = 12
MIN_SEG = 40  # 区间太窄时 cover 无意义，跳过
THIN_RATIO = 0.40  # 邻行暗像素 <= 本行 * 该比例，才算"薄线"


def _ok(mask, min_cover=MIN_COVER, max_gap=MAX_GAP, min_span=MIN_SPAN):
    idx = np.nonzero(mask)[0]
    n = idx.size
    if n < max(3, len(mask) * 0.05):
        return False
    if n / float(len(mask)) < min_cover:
        return False
    span = (idx[-1] - idx[0] + 1) / float(len(mask))
    if span < min_span:
        return False
    if n > 1 and np.diff(idx).max() > max_gap:
        return False
    return True


def _thin_h(dark, y, x0=None, x1=None, ratio=THIN_RATIO):
    """横向薄线：上下行的暗像素远少于本行。"""
    sub = dark if x0 is None else dark[:, x0:x1]
    H = sub.shape[0]
    cur = int(sub[y].sum())
    if cur == 0:
        return False
    nb = 0
    if y >= 1:
        nb += int(sub[y - 1].sum())
    if y + 1 < H:
        nb += int(sub[y + 1].sum())
    return nb <= cur * ratio


def _thin_v(dark, x, y0=None, y1=None, ratio=THIN_RATIO):
    """纵向薄线：左右列的暗像素远少于本列。"""
    sub = dark if y0 is None else dark[y0:y1]
    W = sub.shape[1]
    cur = int(sub[:, x].sum())
    if cur == 0:
        return False
    nb = 0
    if x >= 1:
        nb += int(sub[:, x - 1].sum())
    if x + 1 < W:
        nb += int(sub[:, x + 1].sum())
    return nb <= cur * ratio


def _runs(vals, gap=3):
    """把邻近坐标并成一条线，返回**组内首像素**。

    不能取平均值：093 的 `=====` 是 135 和 138 两条相邻粗线，
    平均成 136 正好落在两条之间的空白上，后续按 y 裁格会切错。
    """
    out = []
    for v in vals:
        if out and v - out[-1][-1] <= gap:
            out[-1].append(v)
        else:
            out.append([v])
    return [g[0] for g in out]


def _bin(a):
    """二值化：固定 160 对多数图够用；极浅的虚线也能保住。"""
    return a < 160


def frame_lines(path, min_cover=MIN_COVER, max_gap=MAX_GAP):
    """返回 (竖线 x 列表, 横线 y 列表)，原图像素坐标。"""
    a = np.array(Image.open(path).convert("L"))
    dark = _bin(a)
    h, w = dark.shape
    vx = [x for x in range(w) if _ok(dark[:, x], min_cover, max_gap) and _thin_v(dark, x)]
    hy = [y for y in range(h) if _ok(dark[y, :], min_cover, max_gap) and _thin_h(dark, y)]
    return _runs(vx, 3), _runs(hy, 3)


V_FRAC = 0.25  # 竖线在该行区间内的暗像素占比下限（`|` 是断续字符，只有 0.47 左右）
H_SPAN = 0.80  # 横线在该列区间内的跨度下限


def merges(g, path=None, v_frac=V_FRAC, h_span=H_SPAN, dark=None):
    """按"格线存在性"求合并格。

    合并格里那条格线根本不存在 —— 这是唯一可靠的判据，比猜内容稳。
    093 的 Note 行横跨三列（x=328 处 frac 0.06，其余行 0.47），
    RECORDS 跨两行（y=194 处左列 span 0.78，其余列 1.00）。

    返回 {spans: [(r0,c0,r1,c1)...], owner: {(r,c): (r0,c0)}}。
    """
    if dark is None:
        a = np.array(Image.open(path if path else g["path"]).convert("L"))
        dark = _bin(a)
    xs, ys = g["xs"], g["ys"]
    nrow, ncol = g["nrow"], g["ncol"]
    parent = {(r, c): (r, c) for r in range(nrow) for c in range(ncol)}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # 横向：竖线 x=xs[c+1] 在第 r 行区间内是否存在
    for r in range(nrow):
        y0, y1 = ys[r] + 2, ys[r + 1] - 2
        if y1 - y0 < 4:
            continue
        for c in range(ncol - 1):
            col = dark[y0:y1, xs[c + 1]]
            frac = col.sum() / float(y1 - y0)
            if frac < v_frac:
                union((r, c), (r, c + 1))

    # 纵向：横线 y=ys[r+1] 在第 c 列区间内是否贯穿
    for c in range(ncol):
        x0, x1 = xs[c] + 2, xs[c + 1] - 2
        if x1 - x0 < 4:
            continue
        for r in range(nrow - 1):
            row = dark[ys[r + 1], x0:x1]
            idx = np.nonzero(row)[0]
            span = ((idx[-1] - idx[0] + 1) / float(x1 - x0)) if idx.size > 1 else 0.0
            if span < h_span:
                union((r, c), (r + 1, c))

    groups = {}
    for cell in parent:
        groups.setdefault(find(cell), []).append(cell)
    spans = []
    owner = {}
    for root, cells in groups.items():
        r0 = min(c[0] for c in cells)
        c0 = min(c[1] for c in cells)
        r1 = max(c[0] for c in cells)
        c1 = max(c[1] for c in cells)
        spans.append((r0, c0, r1, c1))
        for c in cells:
            owner[c] = (r0, c0)
    spans.sort()
    return {"spans": spans, "owner": owner}


def is_charframe(path, min_gap=4, min_lines=3):
    """这张图是不是"用字符画出来的框"（终端输出 / ASCII art 表格）。

    判据是线的**断续性**，不是线的多少：
      字符线（`|`、`-`）由一个个字形拼成，相邻字形之间有 8~12px 空隙；
      印刷框线是连续的实线，间隙 0~1px。
    只看"有多少条线"会把密排的普通表也当字符框。
    """
    a = np.array(Image.open(path).convert("L"))
    dark = _bin(a)
    vx, hy = frame_lines(path)
    if len(vx) + len(hy) < min_lines:
        return False
    gaps = []
    for x in vx:
        idx = np.nonzero(dark[:, x])[0]
        if idx.size > 2:
            gaps.append(float(np.diff(idx).max()))
    for y in hy:
        idx = np.nonzero(dark[y, :])[0]
        if idx.size > 2:
            gaps.append(float(np.diff(idx).max()))
    if not gaps:
        return False
    return float(np.median(gaps)) >= min_gap


def span_box(g, span):
    """合并区 -> 像素框（去掉格线本身 2px）。"""
    r0, c0, r1, c1 = span
    xs, ys = g["xs"], g["ys"]
    return (xs[c0] + 2, ys[r0] + 2, xs[c1 + 1] - 2, ys[r1 + 1] - 2)


def _flat(t):
    """格内换行 -> 空格。

    模型读一格时会把格内换行（093 的 `local structure` / `perturbations`）
    用 \n 分行返回，但那本来就是一个格子的内容，拼回一行。
    """
    t = (t or "").strip()
    t = re.sub(r"[ \t]*\n[ \t]*", " ", t)
    return re.sub(r"[ ]{2,}", " ", t).strip()


def rebuild(g, m, texts):
    """把"合并区 + 各区文本"还原成 caption / notes / columns / rows。

    只用排版关系，不看内容含义：
      横跨全宽的区     -> 说明行（notes）。它同时是表头与表体的分界。
      分界之上的列 0 区 -> caption（放图名/角标题）
      分界之上的其余区 -> 按列从上行到下叠成表头路径（跨列区铺到每一列）
      分界之下列 0 的纵向合并 -> 行标签列，值进 label，不进 rows
      分界之下其余区   -> 按行组装成 rows
    """
    ncol = g["ncol"]
    spans = m["spans"]
    wide = [s for s in spans if (s[3] - s[1] + 1) >= ncol]
    narrow = [s for s in spans if s not in wide]

    notes = []
    for s in wide:
        t = _flat(texts.get(s))
        if t:
            notes.append(t)

    if wide:
        cut = min(s[0] for s in wide)
        head = [s for s in narrow if s[2] < cut]
        body = [s for s in narrow if s[0] > cut]
    else:
        head, body = narrow, []

    caption = ""
    lone = [s for s in head if s[1] == 0 and s[3] == 0]
    if len(lone) == 1:
        caption = _flat(texts.get(lone[0]))
        head = [s for s in head if s is not lone[0]]

    cols = {}
    for s in head:
        r0, c0, r1, c1 = s
        t = _flat(texts.get(s))
        if not t:
            continue
        for c in range(max(c0, 1), c1 + 1):
            cols.setdefault(c, []).append((r0, t))

    width = max(cols) if cols else ncol - 1
    paths = []
    for c in range(1, width + 1):
        seq = [t for _, t in sorted(cols.get(c, []))]
        paths.append(seq if seq else [""])

    label = ""
    for s in body:
        if s[1] == 0:
            t = _flat(texts.get(s))
            if t:
                label = label or t

    byr = {}
    for s in body:
        if s[1] == 0:
            continue
        byr.setdefault(s[0], {})[s[1]] = _flat(texts.get(s))
    rows = []
    for r in sorted(byr):
        rows.append([byr[r].get(c, "") for c in range(1, width + 1)])

    return {
        "caption": caption,
        "notes": notes,
        "columns": paths,
        "rows": rows,
        "label": label,
    }


def grid(path, min_cover=MIN_COVER, max_gap=MAX_GAP):
    """返回 {xs, ys, ncol, nrow, cells[(r,c)]=(x0,y0,x1,y1), size}；不成立返回 None。"""
    a = np.array(Image.open(path).convert("L"))
    dark = _bin(a)
    h, w = dark.shape
    vx, hy = frame_lines(path, min_cover, max_gap)

    # 两轮互补：只用全宽线分段时区间过宽，只跨部分列的线达不到 cover。
    # 每轮拿上一轮的线当区间边界，区间变窄后它们才浮出来。
    xs, ys = list(vx), list(hy)
    for _ in range(2):
        for c in range(len(xs) - 1):
            x0, x1 = xs[c] + 2, xs[c + 1] - 2
            if x1 - x0 < MIN_SEG:
                continue
            ys += [
                y for y in range(h)
                if _ok(dark[y, x0:x1], min_cover, max_gap) and _thin_h(dark, y, x0, x1)
            ]
        ys = _runs(sorted(set(ys)), 3)
        for r in range(len(ys) - 1):
            y0, y1 = ys[r] + 2, ys[r + 1] - 2
            if y1 - y0 < MIN_SEG:
                continue
            xs += [
                x for x in range(w)
                if _ok(dark[y0:y1, x], min_cover, max_gap) and _thin_v(dark, x, y0, y1)
            ]
        xs = _runs(sorted(set(xs)), 3)

    if len(xs) < 2 or len(ys) < 2:
        return None
    cells = {}
    for r in range(len(ys) - 1):
        for c in range(len(xs) - 1):
            cells[(r, c)] = (xs[c], ys[r], xs[c + 1], ys[r + 1])
    return {
        "xs": xs,
        "ys": ys,
        "ncol": len(xs) - 1,
        "nrow": len(ys) - 1,
        "cells": cells,
        "size": (w, h),
    }
