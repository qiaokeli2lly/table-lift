# -*- coding: utf-8 -*-
"""分段列边界：列边界不必贯穿全表。

样本 files/013.jpg（空调规格表）。判据见 docs/判据_分段列边界.md。

与 specsheet 的区别：
  specsheet 用 measure._lines（RUN=0.55），判据是「连续暗像素 >= 55% 跨度」。
  行带只有 15px 高时，一个粗体字母的竖画就有 10–13px，达到 0.67–0.87，
  整个行带被文字填满，竖线全是假的。
  这里改用 RUN=0.90 + 线宽 <= 2px 双约束：
    印刷线 15/15 = 1.00，线宽 1px      -> 保留
    字母竖画 13/15 = 0.87，线宽 3–6px  -> 剔除

第二个区别：
  列边界分主/次两级。主边界要 >=50% 行出现；次边界 >=2 行即可。
  013 的 x=454 只在 3 行出现（mode/Indoor/Outdoor），按半数判据会被丢掉，
  5 列会被压成 3 列。

第三个区别（这一步最容易错）：
  竖线只贯穿表体，不贯穿整页。013 页高 596，表体只占 y=135–537（402px），
  直接按整页高算，竖线占比 0.67，全部漏检。所以先用横线定出表体 bbox，
  再在 bbox 内算贯穿。

算法出处：形态学直线提取（OpenCV 教程 Extracting horizontal and vertical lines）
的等价实现——先腐蚀掉短于 n 的结构再膨胀复原。这里用「最长连续暗段占比」
代替显式腐蚀，效果一致且不引入 opencv。
"""
import sys
from collections import Counter

import numpy as np
from PIL import Image
from scipy.ndimage import binary_closing

DARK = 215        # 灰度低于此值算墨（浅色底；深色底需先反色）
RUN = 0.90        # 竖线：在行带内连续占比 >= 此值
MAXW = 2          # 线宽上限（像素）
H_RUN = 0.45      # 横线：在主表宽度内连续占比 >= 此值。013 的短横线只跨 262–646（0.51），
                  # 用 0.70 会漏 5 条（177/207/222/283/329），行数从 23 掉到 18
H_FULL = 0.50     # 找表体时按全页宽扫横线
MIN_EDGES = 3     # 至少 3 条主边界
MIN_ROWS = 3      # 表体至少 8 行
TOL = 4           # 坐标归并容差
CLOSE_N = 15      # 闭运算核长。044 的表格线是 1px 真断线（墨迹仅 4.7%），
                  # 不补断线时横线最长连续段只有 0.19、竖线 0.72，整页一条都检不出。
                  # 15px 取自成熟做法（MORPH_CLOSE + 1x15 水平核 / 15x1 垂直核）。


def _load(path, bbox=None):
    if str(path).lower().endswith(".pdf"):
        import pymupdf
        d = pymupdf.open(path)
        pix = d[0].get_pixmap(dpi=200)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
    else:
        im = Image.open(path).convert("L")
    if bbox:
        im = im.crop(bbox)
    return np.array(im).astype(np.int16)


def _close_h(mask, n=CLOSE_N):
    """水平方向闭运算：补横向断线。"""
    return binary_closing(mask, structure=np.ones((1, n), bool))


def _close_v(mask, n=CLOSE_N):
    """垂直方向闭运算：补纵向断线。"""
    return binary_closing(mask, structure=np.ones((n, 1), bool))


def _max_run(arr):
    """1D bool 数组里最长连续 True 的长度。"""
    n = arr.size
    if n == 0 or not arr.any():
        return 0
    d = np.diff(np.concatenate(([0], arr.astype(np.int8), [0])))
    st = np.flatnonzero(d == 1)
    en = np.flatnonzero(d == -1)
    return int((en - st).max())


def _runs_along(mask, axis, span):
    """沿 axis 求每一列/行的最长连续 True 占比。axis=0 逐列（竖线），axis=1 逐行（横线）。"""
    if axis == 0:
        return np.array([_max_run(mask[:, x]) for x in range(mask.shape[1])], dtype=float) / float(max(1, span))
    return np.array([_max_run(mask[y, :]) for y in range(mask.shape[0])], dtype=float) / float(max(1, span))


def _pick(frac, thresh, maxw=MAXW):
    """占比达标的连续段，厚度不超过 maxw 的取中心。"""
    hit = frac >= thresh
    out, i, n = [], 0, len(hit)
    while i < n:
        if hit[i]:
            j = i
            while j < n and hit[j]:
                j += 1
            if j - i <= maxw:
                out.append((i + j - 1) // 2)
            i = j
        else:
            i += 1
    return out


def _merge(xs, tol=TOL):
    if not xs:
        return []
    xs = sorted(xs)
    groups, cur = [], [xs[0]]
    for x in xs[1:]:
        if x - cur[-1] <= tol:
            cur.append(x)
        else:
            groups.append(cur)
            cur = [x]
    groups.append(cur)
    return [int(round(sum(g) / float(len(g)))) for g in groups]


def _dilate_y(mask):
    """纵向膨胀 1px，容忍表格线的轻微倾斜。

    044 的横线左低右高约 2–3px，一条线跨 2–3 个 y，
    不膨胀时最长连续段被切成几截，整页一条横线都检不出（frame 返回 None）。
    """
    out = mask.copy()
    out[1:] |= mask[:-1]
    out[:-1] |= mask[1:]
    return out


def frame(path, bbox=None):
    """先用横线定出表体 bbox。返回 dict 或 None。

    闭运算有门限：先按原图扫，扫不出（<2 条横线）才补断线。
    013/015 的线本就是实线，一上来就闭运算会把表头文字连成假横线（013 多 2 行、015 退化成 2 表）。
    """
    a = _load(path, bbox)
    mask = a < DARK
    h, w = a.shape
    ys = []
    for mm in (mask, _close_h(mask)):
        fy = _runs_along(_dilate_y(mm), 1, w)
        ys = _merge(_pick(fy, H_FULL, maxw=8))
        if len(ys) >= 2:
            break
    if len(ys) < 2:
        return None
    y0, y1 = ys[0], ys[-1]
    cover = mask[ys, :].any(axis=0)
    xs = np.flatnonzero(cover)
    if xs.size < 2:
        return None
    return {"a": a, "mask": mask, "y0": int(y0), "y1": int(y1),
            "x0": int(xs.min()), "x1": int(xs.max()), "ys": ys}


def _clean_h(ys, ink_fn, factor=0.50):
    """丢掉「文字造成的假横线」。

    015 的 1.2 表头文字横排很密，在 y=332 形成假横线，把 23px 的表头切成 10+13 两段。
    但 1.3 的 479/489 间距也只有 10px，那不是假线，是表头双线夹的空白装饰带——
    两者靠墨迹区分：假线的上下段都有字，装饰带的上一段是空白。
    """
    if len(ys) < 3:
        return ys
    diffs = sorted(ys[i + 1] - ys[i] for i in range(len(ys) - 1))
    med = diffs[len(diffs) // 2]
    out = [ys[0]]
    for y in ys[1:]:
        if y - out[-1] < factor * med and ink_fn(out[-1], y) > 0.02:
            continue
        out.append(y)
    return out


def _local_h(f):
    """各列内部的短横线：只在部分列有分隔线时补行边界。

    044 的数据区只有第 3、4 列有横线（204/333），其余 5 列纵向合并、无横线，
    全宽扫描看不到它们。按列带分别扫，再取并集，就能把 3 家单位切成 3 行。
    门限 0.85：要求该线在本列内基本贯穿，避免把列内的下划线/文字横画当成行线。
    """
    m = _close_v(f["mask"])
    out = []
    edges = vlines_of(f)
    for a, b in zip(edges, edges[1:]):
        if b - a < 12:
            continue
        band = m[f["y0"]:f["y1"] + 1, a:b]
        fr = _runs_along(band, 1, band.shape[1])
        for y in _pick(fr, 0.85, maxw=8):
            out.append(f["y0"] + y)
    return out


def hlines(path, bbox=None):
    """表体内横线 y 列表：全宽横线 ∪ 各列内部短横线。

    全宽横线同样门限式补断线：先原图，不足 3 条才闭运算。
    """
    f = frame(path, bbox)
    if not f:
        return []
    ys = []
    for mm in (f["mask"], _close_h(f["mask"])):
        sub = mm[:, f["x0"]:f["x1"] + 1]
        fr = _runs_along(sub, 1, sub.shape[1])
        ys = [y for y in _merge(_pick(fr, H_RUN, maxw=8)) if f["y0"] - TOL <= y <= f["y1"] + TOL]
        if len(ys) >= 3:
            break
    ys = _merge(sorted(ys + [y for y in _local_h(f) if f["y0"] - TOL <= y <= f["y1"] + TOL]))
    return _clean_h(ys, lambda a, b: _ink(f, a, b))


def _whole(path, bbox=None):
    """frame 定不出表体时的退化骨架：整图当一张表。

    044 的表格线是 1px 低对比断线（墨迹仅占 4.7%），横线最长连续段只有 0.19–0.35 宽，
    frame 必然返回 None。但竖线是整高贯通的，用整图扫竖线仍能给出列边界。
    这里只提供骨架，行切分仍要 hlines，所以 tables() 不会因此凭空造表。
    """
    a = _load(path, bbox)
    return {"a": a, "mask": a < DARK, "y0": 0, "y1": a.shape[0] - 1,
            "x0": 0, "x1": a.shape[1] - 1, "ys": []}


def vlines_of(f):
    """从 frame 骨架算贯穿竖线。先原图，漏判才闭运算补纵向断线。"""
    out = []
    for mm in (f["mask"], _close_v(f["mask"])):
        band = mm[f["y0"]:f["y1"] + 1, f["x0"]:f["x1"] + 1]
        fr = _runs_along(band, 0, band.shape[0])
        out = _merge([f["x0"] + x for x in _pick(fr, RUN)])
        if len(out) >= 3:
            return out
    return out


def vlines(path, bbox=None):
    """表体内贯穿全高的竖线（表框 + 通栏分隔）。"""
    f = frame(path, bbox) or _whole(path, bbox)
    return vlines_of(f)


def row_vlines(path, bbox=None):
    """每一行带内部的竖线 x（含左右边界）。"""
    f = frame(path, bbox)
    if not f:
        return []
    ys = hlines(path, bbox)
    out = []
    for k in range(len(ys) - 1):
        ya, yb = ys[k], ys[k + 1]
        if yb - ya < 4:
            continue
        band = f["mask"][ya + 1:yb, f["x0"]:f["x1"] + 1]
        fr = _runs_along(band, 0, band.shape[0])
        out.append({"y": (int(ya), int(yb)),
                    "vlines": _merge([f["x0"] + x for x in _pick(fr, RUN)])})
    return out


def xlevels(path, bbox=None):
    """列边界分两级：主（>=50% 行）/ 次（>=2 行）。"""
    rows = row_vlines(path, bbox)
    if not rows:
        return {"major": [], "minor": [], "edges": [], "ncol": 0, "rows": 0}
    return _xlevels_of(rows)


def _dedup_frame(xs, tol=20):
    """双线边框去重：最外侧两条平行线间距 <= tol 时只留最外那条。

    015 的边框是双线（外框 72 + 内框 87/92，右侧 531 + 537），
    不去重会把 2 列读成 4 列。tol 取 20 是因为 015 的装饰线间距 15–20px，
    而 1.2 的 'long' 窄列（146–175，宽 29px）必须保住，不能被当成边框吃掉。
    """
    if len(xs) < 3:
        return xs
    out = [xs[0]]
    for x in xs[1:-1]:
        if x - out[-1] <= tol:
            continue
        out.append(x)
    if xs[-1] - out[-1] <= tol and len(out) >= 2:
        out[-1] = xs[-1]
    else:
        out.append(xs[-1])
    return out


def _xlevels_of(rows):
    """给一组行带算主/次列边界。"""
    cnt = Counter()
    for r in rows:
        for x in r["vlines"]:
            cnt[x] += 1
    n = len(rows)
    edges = _dedup_frame(sorted(cnt))
    major = [x for x in edges if cnt[x] >= 0.5 * n]
    minor = [x for x in edges if 2 <= cnt[x] < 0.5 * n]
    return {"major": major, "minor": minor, "edges": edges,
            "ncol": max(0, len(edges) - 1), "rows": n}


def _ink(f, y0, y1):
    """行带内的墨迹占比（去掉左右各 2px 边框）。"""
    band = f["mask"][y0 + 1:y1, f["x0"] + 2:f["x1"] - 1]
    if band.size == 0:
        return 1.0
    return float(band.mean())


def tables(path, bbox=None):
    """切多表。两条切分判据并用：

    ① 无竖线的行带 = 表间空白（014 用这条，y=346-379、560-593）；
    ② 高行带且只有外框 = 标题带（015 用这条，三个表共用一个外框，
       表间是 46px 高的 Item No / Item Name 蓝灰带，不是空白）。

    015 的标题带被丢弃而不是并入表体：它是 4 格（Item No | 1.1 | Item Name | 名称），
    列结构与数据行的 2 列不同，并进去会把列数读成 4。产品名由上层 OCR 取，
    segcol 只负责表体几何。
    """
    f = frame(path, bbox)
    if not f:
        return []
    rows = row_vlines(path, bbox)
    if not rows:
        return []
    hs = sorted(r["y"][1] - r["y"][0] for r in rows)
    med = hs[len(hs) // 2] if hs else 15
    groups, cur = [], []
    for r in rows:
        h = r["y"][1] - r["y"][0]
        is_gap = not r["vlines"]
        is_title = h > 2 * med and len(r["vlines"]) <= 2
        if is_gap:
            if len(cur) >= MIN_ROWS:
                groups.append(cur)
            cur = []
        elif is_title:
            if len(cur) >= MIN_ROWS:
                groups.append(cur)
            cur = []
        else:
            cur.append(r)
    if len(cur) >= MIN_ROWS:
        groups.append(cur)
    out = []
    for g in groups:
        # 表头常被一条“双横线夹空白”的装饰带夹住，可能出现在表头之前（015 的 1.2：
        # y=322–332 空白、332–345 表头），也可能在之后（015 的 1.1：145–164）。
        # 这条带若计成数据行，每张表会多 1 行。窗口取前两行。
        keep = []
        for r in g:
            if len(keep) <= 1 and _ink(f, r["y"][0], r["y"][1]) < 0.02:
                continue
            keep.append(r)
        g = keep
        lv = _xlevels_of(g)
        if len(lv["major"]) < 2:
            continue
        out.append({
            "bbox": [lv["edges"][0], g[0]["y"][0], lv["edges"][-1], g[-1]["y"][1]],
            "edges": lv["edges"], "major": lv["major"], "minor": lv["minor"],
            "ncol": lv["ncol"], "rows": lv["rows"],
            "header_depth": 1 if len(set(g[0]["vlines"]) & set(lv["edges"])) <= 2 else 0,
            "row_cells": [{"y": r["y"], "cuts": r["vlines"]} for r in g],
        })
    return out


def hsegs(path, bbox=None):
    """横线带跨度：[(y, x0, x1)]，坐标与 frame/tables 一致（相对 bbox 的局部坐标）。

    `hlines()` 只留 y，判断「某列上有没有横线」必须知道这条线横到哪。
    一条 y 上可能有多段（左右两块表的横线不连通），所以按列方向断开处切段。
    """
    f = frame(path, bbox)
    if not f:
        return []
    out = []
    for y in hlines(path, bbox):
        band = f["mask"][max(0, y - 1):y + 2, :]
        cols = np.flatnonzero(band.any(axis=0))
        if cols.size < 2:
            continue
        cuts = [0] + [int(i) + 1 for i in np.flatnonzero(np.diff(cols) > 3)] + [len(cols)]
        for a, b in zip(cuts, cuts[1:]):
            if b <= a:
                continue
            x0, x1 = int(cols[a]), int(cols[b - 1])
            if x1 - x0 >= 8:
                out.append((int(y), x0, x1))
    return out


def _cell_at(row, x0, x1, tol=2):
    """这一行有没有一个格正好是 [x0, x1]（±tol）。"""
    for (a, b) in row.get("cells") or []:
        if abs(a - x0) <= tol and abs(b - x1) <= tol:
            return True
    return False


def _h_covered(hsl, x0, x1, y, tol=3, min_overlap=6, frac=0.5):
    """y 附近有没有横线能把 [x0, x1] 这一格真正分开。

    两条同时成立才算：
    1. 重叠 > min_overlap（6px）——出处：从 PDF 矢量线条重建检验报告表格
       （阿里云开发者社区，2026-11-29）第七节，端点恰好相接不算交叉；
    2. 重叠 >= frac × 格宽——这一步是实测补的：044 工期列宽 116px，
       y=201 处只有一条 13px 的短横线（x=789..802，覆盖 11%），
       单看「>6px」会把它当成行分隔线，把本该跨 3 行的工期格切碎。
       真分隔线至少覆盖半格。
    """
    w = max(1, x1 - x0)
    for (y_, a, b) in hsl:
        if abs(y_ - y) > tol:
            continue
        ov = min(b, x1) - max(a, x0)
        if ov > min_overlap and ov >= frac * w:
            return True
    return False


def _vspans_from_lines(rows, edges, hsl, tol=3, min_overlap=6):
    """按「下一行有同样的列区间 + 两行之间没有横线」推 rowspan。

    出处同上第七节：`while (r+rs < rows && hasBounds(下一行, bx1, bx2)
    && !hCoversAny(...)) rs++`。

    只认线，不看字：表头里「真合并」和「真两行」长得一样（044 的「工期（天）」
    下面三行是一格，而「项目 经理」下面三行是真三行），看字必错。
    """
    out = []
    n = len(rows)
    if n < 2 or not hsl:
        return out
    for c in range(max(0, len(edges) - 1)):
        x0, x1 = edges[c], edges[c + 1]
        r = 0
        while r < n - 1:
            if not _cell_at(rows[r], x0, x1) or not _cell_at(rows[r + 1], x0, x1):
                r += 1
                continue
            if _h_covered(hsl, x0, x1, rows[r]["y"][1], tol, min_overlap):
                r += 1
                continue
            rs, rr = 1, r + 1
            while (rr < n and _cell_at(rows[rr], x0, x1)
                   and not _h_covered(hsl, x0, x1, rows[rr - 1]["y"][1], tol, min_overlap)):
                rs += 1
                rr += 1
            if rs > 1:
                out.append([r, c, rs, 1])
            r = max(rr, r + 1)
    return out


def to_skel(t, hsl=None, off=(0, 0)):
    """把 tables() 的一张表转成 gcells.skeleton() 的骨架格式。

    hsl：hlines() 的 [(y, x0, x1)]，与 tables() 同坐标系（都是 _load 后的原图坐标）；
         传进来就自动推 vspans，不传就置空。
    off：把局部坐标还原成原图坐标的偏移。tables(path, bbox) 内部先 crop，
         所以带 bbox 调时它的 edges/bbox 都是相对 bbox 的局部坐标。

    取舍：colspan 仍按“本行缺哪条全局边界”数，与 gcells.skeleton 同一判据，
    不能拿格宽除以平均列宽（列宽不等，012 是 23/325/146）。
    """
    ox, oy = off
    edges = [int(round(v)) + ox for v in (t.get("edges") or [])]
    if len(edges) < 2:
        return None
    xidx = {}
    for i, v in enumerate(edges):
        xidx.setdefault(v, i)
    rows, spans = [], []
    for ri, rc in enumerate(t.get("row_cells") or []):
        y_a, y_b = int(rc["y"][0]) + oy, int(rc["y"][1]) + oy
        cov = [int(round(v)) + ox for v in (rc.get("cuts") or [])]
        have = sorted({xidx[v] for v in cov if v in xidx})
        cells = []
        gi = 0
        for i in have:
            if i <= gi:
                continue
            cells.append((edges[gi], edges[i]))
            if i - gi > 1:
                spans.append([ri, gi, 1, i - gi])
            gi = i
        if gi < len(edges) - 1:
            cells.append((edges[gi], edges[-1]))
            if len(edges) - 1 - gi > 1:
                spans.append([ri, gi, 1, len(edges) - 1 - gi])
        if not cells:
            cells = [(edges[0], edges[-1])]
        rows.append({"y": [y_a, y_b], "cells": cells})
    if not rows:
        return None
    vspans = _vspans_from_lines(rows, edges, hsl) if hsl else []
    return {"bbox": [int(round(v)) + (ox if i % 2 == 0 else oy)
                     for i, v in enumerate(t["bbox"])],
            "n_rows": len(rows), "n_cols": len(edges) - 1,
            "edges": edges, "rows": rows, "spans": spans, "vspans": vspans,
            "y_edges": [r["y"][0] for r in rows] + [rows[-1]["y"][1]],
            "src": "segcol"}



def read(path, bbox=None):
    """几何骨架（可多表）。启用门限：至少一张表的主边界 >=2 且行带 >=8。"""
    ts = tables(path, bbox)
    return {"tables": ts}


def brief(path, bbox=None):
    ts = read(path, bbox)["tables"]
    tag = path.replace("\\", "/").split("/")[-1]
    if not ts:
        return {"tag": tag, "tables": 0}
    return {"tag": tag, "tables": len(ts),
            "detail": [{"ncol": t["ncol"], "rows": t["rows"],
                        "edges": t["edges"], "header_depth": t["header_depth"]} for t in ts]}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python -m solver.segcol <图片路径>")
        sys.exit(1)
    import json
    print(json.dumps(brief(sys.argv[1]), ensure_ascii=False, indent=1))

