# -*- coding: utf-8 -*-
"""自己数行数列数：不问模型，只看像素。

为什么要它：
  053 丢了 "Serving Size 1 cup (228g)" 一整行、055/018 少一行——模型自报行数时，少一行它
  自己不会觉得有问题，下游也没有任何独立数字可以对。人读时会数“几行字、几条横线”，这里
  把这一步做成代码，给出**跟模型无关**的第三个数字，以及每一行的 y 坐标（供按行裁切重读）。

三个量：
  text_lines  文字行（逐行自适应墨迹投影切段）——通用，无边框也能数；一个格子里的折行
              会多算一条，所以只用来做“量级校验”，不做等值比较
  rows_rules  线框行带（贯穿横线之间）——有边框的表最准，含表头
  cols        列（竖向投影 / 竖线切带）——只作参考

注意：先剔掉“整列/整行几乎全是黑”的边框条和色块，否则信息图、营养标签会把每一行都算成
有内容（053 一开始就栽在这上面）。

用法：
  python -m solver.measure 045.jpg 053.jpg    # 只报数
  python -m solver.measure 051.jpg --grid      # 连坐标一起给
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import sys
import json

import numpy as np
from PIL import Image

from ..shared.geom import runs1d as _runs

FILES = _FILES
MIN_W = 1400      # 线太细会被缩没，先放大到这个宽度再数
SIG = 35          # 比本行中位数暗这么多的像素算“墨”
RUN = 0.55        # “贯穿线”要求连续暗像素占该方向长度的比例


def _load(path, bbox=None, min_w=MIN_W):
    im = Image.open(path).convert("L")
    if bbox:
        x0, y0, x1, y1 = [int(round(v)) for v in bbox]
        im = im.crop((max(0, x0), max(0, y0), x1, y1))
    if im.width < min_w:
        k = min_w / im.width
        im = im.resize((int(im.width * k), max(1, int(im.height * k))), Image.LANCZOS)
    return np.asarray(im, dtype=np.float32)


def _ink(g, axis):
    """逐行（axis=0）或逐列（axis=1）的墨迹占比；先剔掉整条全黑的黑边/色块。"""
    if axis == 0:
        frac = (g < np.median(g) - SIG).mean(axis=0)
        keep = frac < 0.6
        if keep.sum() < 0.3 * g.shape[1]:
            keep = np.ones(g.shape[1], bool)
        sub = g[:, keep]
        med = np.median(sub, axis=1)[:, None]
        return (sub < med - SIG).mean(axis=1)
    frac = (g < np.median(g) - SIG).mean(axis=1)
    keep = frac < 0.6
    if keep.sum() < 0.3 * g.shape[0]:
        keep = np.ones(g.shape[0], bool)
    sub = g[keep, :]
    med = np.median(sub, axis=0)[None, :]
    return (sub < med - SIG).mean(axis=0)


def _clusters(p, rel=0.35, gap_frac=0.5):
    th = max(0.01, rel * float(np.percentile(p, 85)))
    on = p > th
    segs, s = [], None
    for i, v in enumerate(on):
        if v and s is None:
            s = i
        elif not v and s is not None:
            segs.append((s, i - 1))
            s = None
    if s is not None:
        segs.append((s, len(on) - 1))
    if not segs:
        return [], th
    hs = [b - a + 1 for a, b in segs]
    med = sorted(hs)[len(hs) // 2]
    gap = max(2, int(gap_frac * med))
    out = []
    for a, b in segs:
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out, th


def _lines(m, axis):
    span = m.shape[1] if axis == 0 else m.shape[0]
    need = int(span * RUN)
    pos = []
    if axis == 0:
        for y in range(m.shape[0]):
            if _runs(m[y], need):
                pos.append(y)
    else:
        for x in range(m.shape[1]):
            if _runs(m[:, x], need):
                pos.append(x)
    out = []
    for p in pos:
        if out and p - out[-1] <= max(2, int(0.004 * span)):
            out[-1] = (out[-1] + p) // 2
        else:
            out.append(p)
    return out


def _bands(pos, hi, min_h):
    cuts = [0] + [p for p in pos if 0 < p < hi] + [hi]
    return [(a, b) for a, b in zip(cuts, cuts[1:]) if b - a >= min_h]


def measure(path, bbox=None):
    g = _load(path, bbox)
    h, w = g.shape
    m = (g < np.median(g) - SIG)
    hl, vl = _lines(m, 0), _lines(m, 1)
    rows, thr = _clusters(_ink(g, 0))
    cols, thc = _clusters(_ink(g, 1), gap_frac=0.8)
    rb = _bands(hl, h, max(4, int(0.006 * h)))
    # rows_est 取文字行数：折行会多算，所以只当“量级”，不做等值比较；
    # rows_rules 只在真有竖线网格（vlines>=3）时才有意义，单独给，不参与判定
    res = {"size": [w, h], "text_lines": len(rows), "hlines": len(hl),
           "rows_rules": len(rb), "cols": len(cols), "vlines": len(vl),
           "rows": len(rows), "row_mode": "text"}
    k = [w, h, bbox]
    res["_rows"] = rows
    res["_cols"] = cols
    res["_scale"] = k
    return res


def row_bands(path, bbox=None):
    """文字行的 y 区间（原图像素坐标），用于“这一行没读到，单独裁出来重读”。"""
    m = measure(path, bbox)
    w, h = m["size"]
    im = Image.open(path)
    ow = (bbox[2] - bbox[0]) if bbox else im.width
    k = ow / w
    y0 = bbox[1] if bbox else 0
    return [[int(a * k + y0), int(b * k + y0)] for a, b in m["_rows"]]


def grid(path, bbox=None):
    """横线带 × 竖线带：每个格子的坐标（原图像素）。"""
    g = _load(path, bbox)
    h, w = g.shape
    m = (g < np.median(g) - SIG)
    hl, vl = _lines(m, 0), _lines(m, 1)
    im = Image.open(path)
    ow = (bbox[2] - bbox[0]) if bbox else im.width
    k = ow / w
    ox = bbox[0] if bbox else 0
    oy = bbox[1] if bbox else 0
    f = lambda v, o: int(round(v * k + o))
    return {"rows": [[f(a, oy), f(b, oy)] for a, b in _bands(hl, h, max(4, int(0.006 * h)))],
            "cols": [[f(a, ox), f(b, ox)] for a, b in _bands(vl, w, max(8, int(0.02 * w)))]}


def brief(path, tag=None):
    r = measure(path)
    return {"tag": tag or path[-8:], "rows": r["rows"], "row_mode": r["row_mode"],
            "text_lines": r["text_lines"], "rows_rules": r["rows_rules"],
            "cols": r["cols"], "vlines": r["vlines"]}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    for a in args:
        p = a if ("\\" in a or "/" in a) else (FILES + "\\" + a)
        print(json.dumps(brief(p, a), ensure_ascii=False))
        if "--grid" in sys.argv:
            print("  rows:", row_bands(p)[:20])


if __name__ == "__main__":
    main()
