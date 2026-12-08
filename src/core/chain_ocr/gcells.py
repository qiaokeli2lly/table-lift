# -*- coding: utf-8 -*-
"""几何定骨架 + 模型只填字。

为什么要有这一层：
  012 暴露的问题不是"看不清字"，是"搭错结构"——模型把表头丢了、把 11 列压成 8 列、
  把纵向合并填成了重复值。而几何层（`geom`）在同一张图上行数列数全对。
  所以分工改成：**几何负责有几行几列、哪格合并；模型只负责格子里写的是什么。**

对外：
  blocks(path)                  -> [bbox, ...]        一页切成几张表
  skeleton(path, bbox)          -> dict               行/列/合并骨架（原图坐标）
  fill(path, skel, model=None)  -> matrix             按骨架填字，返回 rows×cols
  read(path)                    -> [table, ...]       完整读一页
  to_gold(tables)               -> dict               转成 gold 的 cells 形态（合并续格留空）

每个 table 形如：
  {"caption": "", "bbox": [...], "n_rows": 9, "n_cols": 3,
   "cells": [[...]], "spans": [[r, c, rowspan, colspan], ...]}
"""
from ..paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)
import json
import os
import re

import numpy as np
from PIL import Image

from ..shared import geom
from ..shared import providers

CACHE = os.path.join(_CACHE_DIR, "gcells")


# ---------------- 分块 ----------------

def blocks(path):
    """一页切几张表。

    两个坑（012 实测）：
      1) 表单页左右外框是一条贯穿全页的长竖线，按“竖线跨度聚类”会把整页粘成一块；
      2) 短表的边框高度不到整页 12%，被 `geom.vlines(frac=0.12)` 直接滤掉，块内列数就少一列。

    做法：先剔掉贯穿全页的外框线再聚类；组内再用「不被任何竖线穿过的文字带」切分——
    两张表之间的标题行（A. Only for TGT…）正好落在这个缝里。
    """
    m, g, (w, h) = geom._load(path)
    vl = geom.vlines(m)
    hl = geom.hlines(m)
    if not vl or not hl:
        return [[0, 0, w, h]]
    inner = [t for t in vl if (t[2] - t[1]) < 0.55 * h]
    use = inner if len(inner) >= 4 else vl
    ys = sorted(use, key=lambda t: t[1])
    groups = [[ys[0]]]
    for x, y0, y1 in ys[1:]:
        g0 = groups[-1]
        gy0 = min(t[1] for t in g0)
        gy1 = max(t[2] for t in g0)
        if y0 <= gy1 and min(y1, gy1) - max(y0, gy0) >= 0.5 * max(1, min(y1 - y0, gy1 - gy0)):
            g0.append((x, y0, y1))
        else:
            groups.append([(x, y0, y1)])

    out = []
    for gp in groups:
        if len(gp) < 2:
            continue
        y0 = min(t[1] for t in gp)
        y1 = max(t[2] for t in gp)
        ins = [y for y, a, b in hl if y0 - 0.03 * h <= y <= y1 + 0.03 * h]
        if ins:
            y0, y1 = min(y0, min(ins)), max(y1, max(ins))
        # 左右边界取「横线的跨度」，不取竖线的 x：
        # 表 C 的右边框只有 ~100px 高，正好卡在 frac=0.12 的门限下被滤掉，
        # 按竖线取 x 会少掉最后一列（Remarks）。
        hs = [(a, b) for y, a, b in hl if y0 - 2 <= y <= y1 + 2]
        if hs:
            x0, x1 = min(a for a, b in hs), max(b for a, b in hs)
        else:
            x0, x1 = min(t[0] for t in gp), max(t[0] for t in gp)
        # 组内切分：文字带不落在任何“行区间”里 = 表外标题，切断。
        # 不能用“竖线是否覆盖”判：两张表的分隔竖线常常连续跨过标题行（012 的序号列边框就是）。
        hl_in = sorted(y for y, a, b in hl if y0 - 2 <= y <= y1 + 2)
        bands = geom._text_bands(m, int(y0), int(y1))
        if len(hl_in) >= 3 and bands:
            ivs = [(a, b) for a, b in zip(hl_in, hl_in[1:])]
            med = sorted(b - a for a, b in ivs)[len(ivs) // 2]
            cuts = []
            for (ta, tb) in bands:
                # 只看“落不落在某一行区间里”。不能再加“行高要接近中位数”——
                # 012 的行 6/7/8 是两行文字（60px vs 中位 32px），加高度门限会把它们当表外标题切开。
                inside = any(a - 1 <= ta and tb <= b + 1 for a, b in ivs)
                if not inside and (tb - ta) <= 0.06 * h:
                    cuts.append((ta, tb))
        else:
            cuts = []
        if not cuts:
            out.append([int(x0), int(y0), int(x1), int(y1)])
        else:
            edges = [int(y0)] + [int((a + b) / 2) for a, b in cuts] + [int(y1)]
            for a, b in zip(edges, edges[1:]):
                if b - a > 0.02 * h:
                    out.append([int(x0), int(a), int(x1), int(b)])

    out = [r for r in out if r[2] - r[0] > 0.15 * w and r[3] - r[1] > 0.02 * h]
    out.sort(key=lambda r: r[1])
    merged = []
    for r in out:
        if merged and r[1] < merged[-1][3] - 0.3 * (merged[-1][3] - merged[-1][1]):
            p = merged[-1]
            merged[-1] = [min(p[0], r[0]), min(p[1], r[1]), max(p[2], r[2]), max(p[3], r[3])]
        else:
            merged.append(list(r))
    im0 = Image.open(path)
    k = im0.width / float(w)
    out_blocks = [[int(round(v * k)) for v in r] for r in merged]

    # 断线表兜底：竖线断续时右半边可能一条竖线都凑不成组，整张表只剩左半截。
    # 044 就是这样：[3,7,534,401]，而真表一直画到 x=999。
    # 判据：所有块的最右边界不到页宽 80%，且 segcol 全页恰好判出 1 张跨 80% 以上页宽的表。
    if out_blocks and max(r[2] for r in out_blocks) < 0.8 * im0.width:
        try:
            from . import segcol
            cand = [x for x in segcol.tables(path)
                    if x.get("ncol", 0) >= 3 and x.get("rows", 0) >= 3]
            if len(cand) == 1:
                bb = [int(round(v)) for v in cand[0]["bbox"]]
                if bb[2] - bb[0] > 0.8 * im0.width:
                    return [bb]
        except Exception:
            pass
    return out_blocks


# ---------------- 骨架 ----------------

def skeleton(path, bbox, pad=4):
    """行/列/合并。返回原图坐标下的格框。

    pad：裁图时向外放几像素。表框线正好压在 bbox 边上时，不放会被切掉半个像素，
    右边框检测不到，列数就少一列（012 表 1 就是这样从 3 列掉成 2 列）。
    """
    pb = [bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad]
    t = geom.table(path, pb, vfrac=0.05, vsolid=0.70)
    # 门限回退（segcol）：geom 判出的列数明显少于 segcol 时，说明竖线是断的
    # （044 末行间距 68px 被 _clean_h 误杀，geom 给 4 列而真值 7 列；013 只剩 2 列而真值 5 列）。
    # 只在 segcol 恰好判出 1 张、列>=3 行>=3、且列数比 geom 多 2 以上时才换：
    # 多表页不换（skeleton() 是单表接口，换了会丢表，014/015 都是 3 张）；
    # 两边列数一致的正常表也不换，一次都不碰。
    try:
        from . import segcol
        cand = [x for x in segcol.tables(path, pb)
                if x.get("ncol", 0) >= 3 and x.get("rows", 0) >= 3]
        if len(cand) == 1:
            n_g = t.get("n_cols") or 0
            r_g = t.get("n_rows") or 0
            n_s = cand[0]["ncol"]
            r_s = cand[0]["rows"]
            # 列上多 2 以上（013：geom 2 vs segcol 5），或列不亏而行上少 2 以上
            # （044：geom 6 行里混进 2 条“双横线夹空白”的装饰带，segcol 只认线、给 4 行）。
            # 行数差超过 4 的一律不换，避免把折行表压扁。
            gain_col = n_s - n_g
            shrink_row = r_g - r_s
            if abs(r_s - r_g) <= 4 and (gain_col >= 2 or (gain_col >= 0 and shrink_row >= 2)):
                # hlines 与 tables 同坐标系（_load 后都相对 pb），一起交给 to_skel，
                # 由它按「下一行同列区间 + 两行间无横线」推 vspans。
                sk = segcol.to_skel(cand[0], hsl=segcol.hsegs(path, pb),
                                    off=(pb[0], pb[1]))
                if sk:
                    return sk
    except Exception:
        pass
    base_w = float(pb[2] - pb[0])
    k = t["size"][0] / base_w if base_w else 1.0
    x0 = pb[0]
    y0 = pb[1]

    def sx(v):
        return int(round(x0 + v / k))

    def sy(v):
        return int(round(y0 + v / k))

    gedges = [sx(e) for e in t["edges"]]
    xidx = {}
    for i, v in enumerate(gedges):
        xidx.setdefault(v, i)
    rows, spans = [], []
    for ri, r in enumerate(t["rows"]):
        y_a, y_b = sy(r["y"][0]), sy(r["y"][1])
        cov = [sx(e) for e in r["edges"]]
        # 本行缺哪条全局边界 → 那条边界被合并跨过。
        # colspan 只能这么数：按“缺了几条边界”，不能拿格宽除以平均列宽（列宽不等，012 是 23/325/146）。
        have = sorted({xidx[v] for v in cov if v in xidx})
        cells = []
        gi = 0
        for i in have:
            if i <= gi:
                continue
            cells.append((gedges[gi], gedges[i]))
            if i - gi > 1:
                spans.append([ri, gi, 1, i - gi])
            gi = i
        if gi < len(gedges) - 1:
            cells.append((gedges[gi], gedges[-1]))
            if len(gedges) - 1 - gi > 1:
                spans.append([ri, gi, 1, len(gedges) - 1 - gi])
        rows.append({"y": [y_a, y_b], "cells": cells})

    # 纵向合并：某格上下两行之间没有横线 → 这两格其实是一格。
    # 判据只能用几何（横线覆盖），不能看文字：表头里"真合并"和"真两行"长得一样。
    vspans = []
    m2, kp = None, 1.0
    try:
        m2, _g2, (w2, _h2) = geom._load(path)
        kp = w2 / float(max(1, Image.open(path).width))
        cy0, cy1 = int(pb[1] * kp), int(pb[3] * kp)
        cx0, cx1 = int(pb[0] * kp), int(pb[2] * kp)
        sub = m2[cy0:cy1, cx0:cx1]
        segs = geom.hlines(sub)
    except Exception:
        segs = []
    seg_orig = [(pb[1] + y / kp, pb[0] + a / kp, pb[0] + b / kp) for (y, a, b) in segs]

    def covered(x0, x1, y):
        # 判据来自腾讯云《从 PDF 矢量线条重建检验报告表格》：
        # 用「重叠长度 > 6px」，不能用「有交叉」（端点恰好相接会误判），
        # 也不能用「完全包含」（线略微出头/欠头就漏判，导致把真两行错并成一行）。
        for (sy_, sx0, sx1) in seg_orig:
            if abs(sy_ - y) > 3:
                continue
            if min(sx1, x1) - max(sx0, x0) > 6:
                return True
        return False

    for ri in range(len(rows) - 1):
        yb = rows[ri]["y"][1]
        up = {tuple(rows[ri]["cells"][j]): j for j in range(len(rows[ri]["cells"]))}
        lo = {tuple(rows[ri + 1]["cells"][j]): j for j in range(len(rows[ri + 1]["cells"]))}
        for box in lo:
            if box in up and not covered(box[0], box[1], yb):
                # 列号必须取「全局列网格」的下标。
                # 上一行若有横向合并，它的 cells 列表会比全局列数短，
                # 用 enumerate 的下标当列号会整体错位（012 表 A 把 c8/c9/c10 记成了 c5/c6/c7）。
                vspans.append([ri, xidx[box[0]], 2, 1])
    n_cols = len(gedges) - 1
    out_rows = []
    for ri, r in enumerate(rows):
        out_rows.append(r["cells"])

    return {"bbox": list(bbox), "n_rows": len(rows), "n_cols": n_cols,
            "edges": gedges, "rows": rows, "spans": spans, "vspans": vspans,
            # rows 里的 y 已经是原图坐标，这里不能再 sy 一次（否则整块骨架被二次压缩）
            "y_edges": [r["y"][0] for r in rows] + [rows[-1]["y"][1]] if rows else []}


# ---------------- 填字 ----------------

PROMPT_COL = """这是一张表格里的**一整列**（只裁了这一列），从上到下共 {n_rows} 个格子。

要求：
1. 输出一个 JSON 数组，正好 {n_rows} 个字符串，按从上到下的顺序。
2. 空白格子输出空字符串 ""，不要跳过、不要合并。
3. 原样抄写，不要翻译、不要改写、不要补全。
4. 只输出 JSON 数组，不要解释，不要 markdown 代码块。"""


def _ask_col(img, n_rows, model=None):
    r = providers.vl_call(img, model=model or providers.MODEL_OCR,
                          prompt=PROMPT_COL.format(n_rows=n_rows), max_tokens=2048)
    if not r.get("ok"):
        return None, r
    txt = re.sub(r"^```(?:json)?|```$", "", (r.get("text") or "").strip(), flags=re.M).strip()
    i, j = txt.find("["), txt.rfind("]")
    if i < 0 or j < 0:
        return None, {"reason": "no_json", "raw": txt[:200]}
    try:
        arr = json.loads(txt[i:j + 1])
    except Exception as e:
        return None, {"reason": "bad_json", "error": str(e)[:200], "raw": txt[i:i + 200]}
    if not isinstance(arr, list):
        return None, {"reason": "not_list"}
    arr = ["" if x is None else str(x).strip() for x in arr]
    arr = (arr + [""] * n_rows)[:n_rows]
    return arr, r


def fill_cols(path, skel, model=None):
    """按列切条填字：列的身份由裁剪保证，模型只负责“往下读”。"""
    n_rows, edges = skel["n_rows"], skel["edges"]
    y0, y1 = skel["bbox"][1], skel["bbox"][3]
    mat = [[""] * skel["n_cols"] for _ in range(n_rows)]
    info = []
    for c in range(skel["n_cols"]):
        x0, x1 = edges[c], edges[c + 1]
        img = _crop_box(path, [x0 - 2, y0 - 2, x1 + 2, y1 + 2], tag=f"c{c}")
        vals, meta = _ask_col(img, n_rows, model=model)
        if vals is None:
            info.append((c, meta))
            continue
        for r in range(n_rows):
            mat[r][c] = vals[r]
    return _blank_spans(mat, skel["spans"]), info


def _crop_box(path, bbox, tag=""):
    im = Image.open(path).convert("RGB")
    x0, y0, x1, y1 = [int(v) for v in bbox]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(im.width, x1), min(im.height, y1)
    c = im.crop((x0, y0, x1, y1))
    if c.width < 400:
        k = min(3.0, 400 / max(1, c.width))
        c = c.resize((int(c.width * k), int(c.height * k)), Image.LANCZOS)
    os.makedirs(os.path.join(CACHE, "img"), exist_ok=True)
    p = os.path.join(CACHE, "img", f"{_tag(path)}_{tag}_{x0}_{y0}_{x1}_{y1}.png")
    c.save(p)
    return p


PROMPT = """把这张表格图片转成一个 JSON 二维数组，严格按下面给定的形状输出。

要求：
1. 必须正好 {n_rows} 行、每行正好 {n_cols} 个字符串。
2. 保留所有表头行，一行都不要删。
3. 合并单元格：文字只写在它左上角的那一格；被合并覆盖的其它格，一律填空字符串 ""。
4. 原图上空白的格子填空字符串 ""，不要编造、不要补全、不要翻译、不要改写。
5. 折行的文字按原样用空格连成一行，不要换行符。
6. 只输出 JSON，不要解释，不要 markdown 代码块。

参考：这张表一共有 {n_cols} 列。输出必须是 {n_rows} × {n_cols}。"""


def _ask_fill(path, skel, model=None):
    """整块图 + 骨架提示 → 二维数组。"""
    r = providers.vl_call(path, model=model or providers.MODEL_VL,
                          prompt=PROMPT.format(n_rows=skel["n_rows"], n_cols=skel["n_cols"]),
                          max_tokens=8192)
    if not r.get("ok"):
        return None, r
    txt = r.get("text") or ""
    txt = re.sub(r"^```(?:json)?|```$", "", txt.strip(), flags=re.M).strip()
    i, j = txt.find("["), txt.rfind("]")
    if i < 0 or j < 0:
        return None, {"reason": "no_json", "raw": txt[:300]}
    try:
        arr = json.loads(txt[i:j + 1])
    except Exception as e:
        return None, {"reason": "bad_json", "error": str(e)[:200], "raw": txt[i:i + 300]}
    if not isinstance(arr, list):
        return None, {"reason": "not_list"}
    out = []
    for row in arr:
        if not isinstance(row, list):
            row = [row]
        row = ["" if x is None else str(x).strip() for x in row]
        row = (row + [""] * skel["n_cols"])[:skel["n_cols"]]
        out.append(row)
    out = (out + [[""] * skel["n_cols"] for _ in range(skel["n_rows"])])[:skel["n_rows"]]
    return out, r


def fill(path, skel, model=None, retries=1):
    """按骨架填字；失败重试一次。返回 (matrix, info)。"""
    last = None
    img = _crop(path, skel["bbox"])
    for _ in range(retries + 1):
        m, info = _ask_fill(img, skel, model=model)
        if m is not None:
            return _blank_spans(m, skel["spans"]), info
        last = info
    return [[""] * skel["n_cols"] for _ in range(skel["n_rows"])], last


def _crop(path, bbox, pad=0):
    im = Image.open(path).convert("RGB")
    x0, y0, x1, y1 = bbox
    x0 = max(0, x0 - pad); y0 = max(0, y0 - pad)
    x1 = min(im.width, x1 + pad); y1 = min(im.height, y1 + pad)
    c = im.crop((int(x0), int(y0), int(x1), int(y1)))
    if c.width < 1000:
        k = min(2.0, 1000 / c.width)
        c = c.resize((int(c.width * k), int(c.height * k)), Image.LANCZOS)
    os.makedirs(os.path.join(CACHE, "img"), exist_ok=True)
    p = os.path.join(CACHE, "img", f"{_tag(path)}_{int(x0)}_{int(y0)}_{int(x1)}_{int(y1)}.png")
    c.save(p)
    return p


def _tag(path):
    return os.path.splitext(os.path.basename(path))[0]


def _blank_spans(matrix, spans):
    """合并格只在左上角留字，其余清空。"""
    for r, c, rs, cs in spans:
        for i in range(rs):
            for j in range(cs):
                if i == 0 and j == 0:
                    continue
                if 0 <= r + i < len(matrix) and 0 <= c + j < len(matrix[r + i]):
                    matrix[r + i][c + j] = ""
    return matrix


# ---------------- 出口 ----------------

def read(path, use_cache=True, model=None, mode="cols", split_caption=True):
    """读一页：分块 → 骨架 → 填字。

    mode="cols"：按列切条填字（默认）。列身份由裁剪保证，模型不会自己重排列。
    mode="block"：整块填字，便宜，但模型会把空列吞掉（012 实测 11 列变 10 列）。
    """
    os.makedirs(CACHE, exist_ok=True)
    tag = _tag(path)
    cache_p = os.path.join(CACHE, tag + f".{mode}.json")
    if use_cache and os.path.exists(cache_p):
        return json.load(open(cache_p, encoding="utf-8"))

    tables = []
    for bbox in blocks(path):
        skel = skeleton(path, bbox)
        if skel["n_rows"] < 1 or skel["n_cols"] < 1:
            continue
        if mode == "cols":
            mat, info = fill_cols(path, skel, model=model)
        else:
            mat, info = fill(path, skel, model=model)
        parts = _split_caption(mat) if split_caption else [mat]
        for m in parts:
            tables.append({"caption": "", "bbox": bbox,
                           "n_rows": len(m), "n_cols": skel["n_cols"],
                           "cells": m, "spans": skel["spans"]})
    json.dump(tables, open(cache_p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return tables


CAPTION = re.compile(r"^\s*(?:[A-Za-z][.、]|（[一二三四五六七八九十]+）|\([0-9]+\)|[0-9]+\.[0-9]+)\s*\S")


def _split_caption(matrix):
    """把“夹在两张表之间的标题行”当成切分点。

    012 的表 A 和表 B 外框连在一起，几何层只能给出一整块 11 行；
    其中第 6 行只有一个格子有字（B. Only for TGT (Science)），它不是数据，是下一张表的标题。
    标题行本身丢弃（它是 caption，不是任何一张表的行）。
    """
    parts, cur = [], []
    for row in matrix:
        nonempty = [x for x in row if x.strip()]
        if len(nonempty) == 1 and CAPTION.match(nonempty[0]) and len(nonempty[0]) <= 60:
            if cur:
                parts.append(cur)
            cur = []
            continue
        cur.append(row)
    if cur:
        parts.append(cur)
    return parts or [matrix]


def to_gold(tables):
    return [{"caption": t.get("caption", ""), "label": t.get("caption", ""),
             "rows": len(t["cells"]), "cells": t["cells"],
             "_note": f"gcells: bbox={t['bbox']} spans={len(t['spans'])}"}
            for t in tables]


def main():
    import sys
    for a in [x for x in sys.argv[1:] if not x.startswith("-")]:
        p = a if os.path.isabs(a) else os.path.join(geom.FILES, a)
        ts = read(p)
        print(f"{_tag(p)}: {len(ts)} 表")
        for i, t in enumerate(ts):
            print(f"  t{i} {t['n_rows']}×{t['n_cols']} spans={len(t['spans'])} bbox={t['bbox']}")
            for r in t["cells"][:3]:
                print("     ", r)


if __name__ == "__main__":
    main()
