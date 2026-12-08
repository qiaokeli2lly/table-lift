# -*- coding: utf-8 -*-
"""几何坐标层：先找表框，框内切行，再切列，最后给出每个格子的框。

顺序是这一层的关键。上一版先切文字行、再猜块，行距在不同表里差三倍，必然一半切错。
人读的顺序其实反过来：
  1) 先看这张纸上有几个“框”（长横线 + 长竖线围出来的矩形）
  2) 框里从上到下有几条横线 → 几行
  3) 框里从左到右有几条竖线 → 几列；没有竖线（三线表）就以“文字簇最多的那一行”当列模板
  4) 某条竖线没穿过这一行 = 这一格合并了，格数要减

对外接口：
  table(path, bbox=None) -> {frame, rows:[{y,cells,merges}], cols:[x...], n_rows, n_cols}
  cells(path, bbox=None) -> 每行的格子框 [[(x0,x1),...], ...]（供裁单格重抄）
  brief(path)             -> 命令行用的摘要

用法：
  python -m solver.geom 047.jpg 049.jpg 045.jpg
  python -m solver.geom 047.jpg --json
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import os
import sys
import json

import numpy as np
from PIL import Image

FILES = _FILES
MIN_W = 1200


def _load(path, bbox=None):
    im = Image.open(path).convert("L")
    if bbox:
        im = im.crop(tuple(int(round(v)) for v in bbox))
    if im.width < MIN_W:
        k = min(MIN_W / im.width, 2.0)   # 放太大只会把扫描噪声放大成假线
        im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
    g = np.asarray(im, dtype=np.float32)
    thr = float(_otsu(g.astype(np.uint8)))
    return (g < thr), g, (g.shape[1], g.shape[0])


def _otsu(g):
    hist, _ = np.histogram(g, bins=256, range=(0, 256))
    total = g.size
    sum_all = float(np.dot(np.arange(256), hist))
    wb, sum_b, best, thr = 0.0, 0.0, -1.0, 128
    for i in range(256):
        wb += hist[i]
        if wb == 0:
            continue
        wf = total - wb
        if wf == 0:
            break
        sum_b += i * hist[i]
        mb = sum_b / wb
        mf = (sum_all - sum_b) / wf
        var = wb * wf * (mb - mf) ** 2
        if var > best:
            best, thr = var, i
    return int(min(215, max(110, thr)))


def runs1d(one_d, min_len):
    """一维布尔序列里长度 >= min_len 的连续 True 段，返回 [(start, end)] 闭区间。

    geom 与 measure 曾各有一份逐字相同的 `_runs`，合并到这里。
    """
    out, s = [], None
    for i, v in enumerate(one_d):
        if v and s is None:
            s = i
        elif not v and s is not None:
            if i - s >= min_len:
                out.append((s, i - 1))
            s = None
    if s is not None and len(one_d) - s >= min_len:
        out.append((s, len(one_d) - 1))
    return out


_runs = runs1d  # 本文件内部沿用的旧名


def hlines(m, frac=0.30):
    """横线：[(y, x0, x1)]。允许中间断开（扫描件），断开不超过 5% 宽就并成一条。"""
    h, w = m.shape
    raw = {}
    for y in range(h):
        rs = _runs(m[y], int(0.15 * w))
        if rs:
            raw[y] = rs
    out = []
    for y in sorted(raw):
        segs = sorted(raw[y])
        merged = [list(segs[0])]
        for a, b in segs[1:]:
            if a - merged[-1][1] <= int(0.05 * w):
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        a = min(s for s, e in merged)
        b = max(e for s, e in merged)
        if b - a >= frac * w and float(m[y, a:b + 1].mean()) >= 0.88:
            if out and y - out[-1][0] <= 2:
                continue
            out.append((y, a, b))
    return out


def vlines(m, frac=0.12, solid=0.88):
    """竖线：[(x, y0, y1)]。

    solid：这条竖线在它的跨度内要有多“连续”。复印件上的细线常是灰的（不是纯黑），
    0.88 会把 269/364 这种真实列分隔线判掉，整张表少两列（012 表 A 就是这么掉的）。
    """
    h, w = m.shape
    raw = {}
    for x in range(w):
        rs = _runs(m[:, x], int(0.06 * h))
        if rs:
            raw[x] = rs
    out = []
    for x in sorted(raw):
        segs = sorted(raw[x])
        merged = [list(segs[0])]
        for a, b in segs[1:]:
            if a - merged[-1][1] <= int(0.02 * h):
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        a = min(s for s, e in merged)
        b = max(e for s, e in merged)
        if b - a >= frac * h and float(m[a:b + 1, x].mean()) >= solid:
            if out and x - out[-1][0] <= 2:
                prev = out[-1]
                out[-1] = (prev[0], min(prev[1], a), max(prev[2], b))
                continue
            out.append((x, a, b))
    return out


def _text_bands(m, y0=0, y1=None, min_h=6):
    sub = m[y0:(y1 if y1 else m.shape[0])]
    h, w = sub.shape
    if h == 0 or w == 0:
        return []                       # 空框：没有行可数，交给上层弃权
    prof = sub.sum(axis=1) / max(1, w)
    if prof.size == 0:
        return []
    on = prof > max(0.005, 0.25 * float(np.percentile(prof, 85)))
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
        return []
    hs = [b - a + 1 for a, b in segs]
    med = sorted(hs)[len(hs) // 2]
    gap = max(2, int(0.40 * med))
    out = []
    for a, b in segs:
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return [(a + y0, b + y0) for a, b in out if b - a + 1 >= min_h]


def _text_clusters(m, y0, y1, gap_frac=0.9):
    """某一带里的文字簇（列的位置）。"""
    sub = m[y0:y1 + 1]
    hh = max(1, sub.shape[0])
    prof = sub.sum(axis=0) / hh
    on = prof > max(0.02, 0.25 * float(np.percentile(prof, 85)))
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
        return []
    ws = [b - a + 1 for a, b in segs]
    med = sorted(ws)[len(ws) // 2]
    gap = max(4, int(gap_frac * med))
    out = []
    for a, b in segs:
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def regions(path):
    """一张纸上有几块表：按“竖线的 y 跨度”聚类；没有竖线就按横线的大空隙切。"""
    m, g, (w, h) = _load(path)
    vl = vlines(m)
    hl = hlines(m)
    out = []
    if len(vl) >= 2:
        vs = sorted(vl, key=lambda t: t[1])
        groups = [[vs[0]]]
        for x, y0, y1 in vs[1:]:
            g0 = groups[-1]
            gy0 = min(t[1] for t in g0)
            gy1 = max(t[2] for t in g0)
            if y0 <= gy1 and min(y1, gy1) - max(y0, gy0) >= 0.4 * max(1, min(y1 - y0, gy1 - gy0)):
                g0.append((x, y0, y1))
            else:
                groups.append([(x, y0, y1)])
        for gp in groups:
            if len(gp) < 2:
                continue
            x0 = min(t[0] for t in gp)
            x1 = max(t[0] for t in gp)
            y0 = min(t[1] for t in gp)
            y1 = max(t[2] for t in gp)
            ins = [(y, a, b) for y, a, b in hl if y0 - 0.02 * h <= y <= y1 + 0.02 * h]
            if ins:
                y0 = min(y0, min(y for y, a, b in ins))
                y1 = max(y1, max(y for y, a, b in ins))
            out.append([int(x0), int(y0), int(x1), int(y1)])
    if not out:
        out = [[0, 0, w, h]]          # 无竖线（三线表）不硬切块，整页当一块，靠文字行切行
    rs = [r for r in out if r[2] - r[0] > 0.2 * w and r[3] - r[1] > 0.02 * h]
    im0 = Image.open(path)
    k = 1.0
    if im0.width < MIN_W:
        k = im0.width / float(w)
    return [[int(round(v * k)) for v in r] for r in rs]


def table(path, bbox=None, vfrac=0.12, vsolid=0.88):
    m, g, (w, h) = _load(path, bbox)
    hl = hlines(m)
    vl = vlines(m, frac=vfrac, solid=vsolid)
    # 表框：有竖线取竖线跨度，没有就用最长横线的左右端
    if vl:
        x0 = min(x for x, a, b in vl)
        x1 = max(x for x, a, b in vl)
    else:
        x0, x1 = (min(a for y, a, b in hl), max(b for y, a, b in hl)) if hl else (0, w)
    if hl:
        y0 = min(y for y, a, b in hl)
        y1 = max(y for y, a, b in hl)
    else:
        y0, y1 = 0, h
    # 行：横线数出来的行 vs 文字带数出来的行，取“更细”的那个
    # （横线被扫描吃掉时行数会少一半，053/057 就是；文字带不会漏但可能把一段折行拆开）
    inner = [y for y, a, b in hl if y0 < y < y1]
    rows_r = []
    if len(inner) >= 2:
        ys = [y0] + inner + [y1]
        rows_r = [(a, b) for a, b in zip(ys, ys[1:]) if b - a >= 8]
    rows_t = _text_bands(m, y0, y1)
    if len(inner) >= 2:
        ys = [y0] + inner + [y1]
        rows_r = [(a, b) for a, b in zip(ys, ys[1:]) if b - a >= 8]
    else:
        rows_r = []
    if len(rows_r) >= 2:
        rows, row_mode = rows_r, "rules"
    else:
        rows, row_mode = rows_t, "text"
    # 补漏线：某一“行”比中位行高出一大截，且里面能看出两条以上文字带 → 这里面还缺横线（053/057 就是）
    if row_mode == "rules" and len(rows) >= 3 and rows_t and len(rows) <= 0.6 * len(rows_t):
        med = sorted(b - a for a, b in rows)[len(rows) // 2]
        new = []
        for a, b in rows:
            bands = [t for t in rows_t if t[0] >= a - 2 and t[1] <= b + 2]
            if b - a > 2.2 * med and len(bands) >= 2:
                cuts = [a]
                bh = sorted(q - p for p, q in bands)[len(bands) // 2]
                for p, q in zip(bands, bands[1:]):
                    if q[0] - p[1] >= max(4, 0.9 * bh):   # 只有明显的白缝才算漏线，折行不算
                        cuts.append(int((p[1] + q[0]) / 2))
                cuts.append(b)
                pieces = [(cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1)]
                if min(y - x for x, y in pieces) >= 0.5 * med:   # 切出来的每一行都得像个行
                    new += pieces
            else:
                new.append((a, b))
        if len(new) > len(rows):
            rows = new

    # 列：不裁图、不缩放，直接问“这一行有哪些竖线穿过来”（047 每块列数不同就靠这个）
    out_rows = []
    tpl = None
    for a, b in rows:
        need = 0.6 * max(1, b - a)
        cov = sorted(set(x for x, v0, v1 in vl
                         if min(v1, b) - max(v0, a) >= need and x0 - 2 <= x <= x1 + 2))
        if len(cov) >= 2 and cov[-1] - cov[0] >= 0.5 * (x1 - x0):
            er = [x0] + [x for x in cov if x0 + 3 < x < x1 - 3] + [x1]
            mode = "rules"
        else:
            if tpl is None:                      # 无竖线的三线表：列模板取“多数行都有的那几簇”
                cl_rows = [_text_clusters(m, aa, bb) for aa, bb in rows]
                cnt = {}
                for cl in cl_rows:
                    cnt[len(cl)] = cnt.get(len(cl), 0) + 1
                modal = max([n for n in cnt if n >= 2], key=lambda n: cnt[n], default=0)
                pick = [cl for cl in cl_rows if len(cl) == modal] or cl_rows
                best = max(pick, key=len) if pick else []
                tpl = [int((s + e) / 2) for s, e in best]
            mid = sorted(set(int((p + q) / 2) for p, q in zip(tpl, tpl[1:])
                             if x0 + 3 < (p + q) / 2 < x1 - 3))
            er = [x0] + mid + [x1]
            mode = "template"
        out_rows.append({"y": [int(a), int(b)], "mode": mode,
                         "edges": [int(e) for e in er],
                         "cells": len(er) - 1,
                         "merges": [],
                         "ink": int(m[a:b + 1].sum())})
    # 换块：相邻两行“列边界集合”差太多，就是另一张表（047 五块、049 两块靠这个分开）
    a0 = out_rows[0]["edges"] if out_rows else [0, w]
    for i in range(1, len(out_rows)):
        cur = out_rows[i]["edges"]
        sa, sb = set(a0), set(cur)
        jac = len(sa & sb) / max(1, len(sa | sb))
        if jac < 0.5:
            out_rows[i]["block_start"] = True
            a0 = cur
    main_row = max(out_rows, key=lambda r: r["cells"]) if out_rows else None
    n_blocks = 1 + sum(1 for r in out_rows if r.get("block_start"))
    # 可信度：只对自己“看得清”的表发言。信息图、超大扫描、低分辨率一律弃权（conf=low）
    conf = "low"
    if row_mode == "rules" and out_rows and main_row:
        n = len(out_rows)
        if 3 <= n and 0.6 * len(rows_t) <= n <= 1.6 * len(rows_t) and main_row["cells"] <= 15:
            conf = "high"
    return {"size": [w, h], "frame": [int(x0), int(y0), int(x1), int(y1)],
            "row_mode": row_mode,
            "col_mode": main_row["mode"] if main_row else "none",
            "rows": out_rows,
            "edges": main_row["edges"] if main_row else [int(x0), int(x1)],
            "n_rows": len(out_rows), "n_blocks": n_blocks, "conf": conf,
            "n_cols": main_row["cells"] if main_row else 0}


def cells(path, bbox=None):
    t = table(path, bbox)
    out = []
    for r in t["rows"]:
        cuts = [e for e in t["edges"] if e not in r["merges"]]
        out.append([(cuts[i], cuts[i + 1]) for i in range(len(cuts) - 1)])
    return out


def brief(path, tag=None):
    rs = regions(path)
    out = {"tag": tag, "regions": len(rs), "blocks": []}
    for bb in rs:
        t = table(path, bb)
        out["blocks"].append({"bbox": bb, "rows": t["n_rows"], "cols": t["n_cols"],
                              "conf": t.get("conf"),
                              "row_mode": t["row_mode"], "col_mode": t["col_mode"],
                              "cells": [r["cells"] for r in t["rows"]]})
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    for a in args:
        tag = a.split(".")[0]
        p = os.path.join(FILES, a)
        if not os.path.exists(p):
            cands = [f for f in os.listdir(FILES) if f.startswith(tag + ".")]
            p = os.path.join(FILES, cands[0]) if cands else p
        b = brief(p, tag)
        print("%-5s 块数=%d" % (tag, b["regions"]))
        for i, bl in enumerate(b["blocks"]):
            print("   b%-2d bbox=%-28s 行=%-2d(%s) 列=%-2d(%s) 格数=%s"
                  % (i, bl["bbox"], bl["rows"], bl["row_mode"],
                     bl["cols"], bl["col_mode"], bl["cells"][:20]))


if __name__ == "__main__":
    main()
