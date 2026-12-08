# -*- coding: utf-8 -*-
"""ocrcells.py —— 用 OCR 的“行 + 框”去填几何骨架。

为什么这么干：
  让多模态模型“照着骨架填字”，它一定会顺手把空列删掉、把两列并成一列（012 实测 11→10）。
  但 qwen-vl-ocr 给的是逐行文字 + 归一化坐标（cx,cy,h,w,angle ∈ 0..1000），
  格子在哪由 geom 决定，文字落在哪个格子里由坐标决定 —— 谁都不许改结构。

对外：
  ocr_lines(img)            -> [{cx,cy,h,w,ang,text}]  坐标已换算成像素
  assign(lines, skel, W, H) -> matrix                  行×列，合并格只留左上角
  read(path)                -> [{caption,bbox,n_rows,n_cols,cells,spans}]
"""
from ..paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)
import os
import re
import json
import bisect

from PIL import Image

from . import cjktext
from . import gcells
from ..shared import geom
from ..shared import providers
from . import votefix

CACHE = os.path.join(_CACHE_DIR, "ocrcells")

PROMPT = "读出图中所有文字，按从上到下顺序，逐条给出文字和它的四角坐标。"

# 提示词换一个字，qwen-vl-ocr 的行为就变：要它“给字段名”会退化成整页并成一行；
# 要它“给四角坐标”才会老老实实一行一条。这段提示词是实测出来的，别随手改。"""

LINE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,"
                  r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(.*\S)\s*$")


def _tag(path):
    return os.path.splitext(os.path.basename(path))[0]


def ocr_lines(img, model=None, max_tokens=4096):
    """一张图 → 行列表（该图像素坐标）。

    优先走官方「高精识别」内置任务（ocr_options.task=advanced_recognition）：
    返回 words_info，每行一个绝对像素框，稳定、不重复、不编造。
    拿不到才退回提示词模式（提示词模式注意：qwen-vl-ocr 的 max_tokens 上限就是 4096）。
    """
    r = providers.ocr_words(img)
    if r.get("ok") and r.get("lines"):
        return r["lines"], {"reason": "advanced_recognition", "n": r["n"],
                            "ms": r.get("ms"), "usage": r.get("usage")}
    fallback = r.get("reason")
    r2 = providers.vl_call(img, model=model or providers.MODEL_OCR,
                           prompt=PROMPT, max_tokens=min(4096, max_tokens))
    if not r2.get("ok"):
        return [], r2
    W, H = Image.open(img).size
    out = []
    for raw in (r2.get("text") or "").splitlines():
        m = LINE.match(raw)
        if not m:
            continue
        cx, cy, h, w, ang = (float(m.group(i)) for i in range(1, 6))
        out.append({"cx": cx / 1000.0 * W, "cy": cy / 1000.0 * H,
                    "h": h / 1000.0 * H, "w": w / 1000.0 * W,
                    "ang": ang, "text": m.group(6).strip()})
    return out, {"reason": f"prompt_fallback({fallback})", "n": len(out),
                 "ms": r2.get("ms"), "usage": r2.get("usage")}


def _slot(edges, v):
    """v 落在第几个区间；落在边界上归左/上，越界贴边。"""
    i = bisect.bisect_right(edges, v) - 1
    return max(0, min(i, len(edges) - 2))


def _dedupe(text):
    """OCR 会把同一个词读两遍（"of of"、"Total marks Total marks"），相邻重复只留一份。"""
    t = text.split()
    n = len(t)
    for size in (3, 2, 1):
        i = 0
        while i + 2 * size <= len(t):
            if t[i:i + size] == t[i + size:i + 2 * size]:
                del t[i + size:i + 2 * size]
            else:
                i += 1
    return " ".join(t)


def _fold_vspans(mat, vspans):
    """纵向合并的格子：把下面几行的字并回最上面那一格。

    012 的表头 "Course of\\nStudy" 是一格跨两行，OCR 会读成两行两条；
    金标的记法是“字写在上格、下面留空”，所以这里要把下格并上去。
    """
    parent = {}
    for (r, c, rs, _cs) in vspans:
        for i in range(1, rs):
            if r + i < len(mat) and c < len(mat[r + i]):
                parent[(r + i, c)] = (r, c)

    def root(k):
        seen = 0
        while k in parent and seen < 20:
            k = parent[k]
            seen += 1
        return k

    groups = {}
    for k in list(parent) + list(parent.values()):
        groups.setdefault(root(k), []).append(k)
    for rt, members in groups.items():
        r0, c0 = rt
        parts = [mat[r0][c0]] if mat[r0][c0] else []
        for (r, c) in sorted(set(members)):
            if (r, c) == rt or r < r0:
                continue
            if mat[r][c]:
                parts.append(mat[r][c])
                mat[r][c] = ""
        if parts:
            mat[r0][c0] = _dedupe(" ".join(parts))
    return mat


def assign(lines, skel):
    """把 OCR 行按中心点落进格子。

    同一格里的多行按 y 再按 x 排序，用空格连起来。
    """
    xs, ys = skel["edges"], skel["y_edges"]
    mat = [[""] * skel["n_cols"] for _ in range(skel["n_rows"])]
    bucket = {}
    stray = []
    for ln in lines:
        c = _slot(xs, ln["cx"])
        r = _slot(ys, ln["cy"])
        bucket.setdefault((r, c), []).append(ln)
    for (r, c), items in bucket.items():
        items.sort(key=lambda t: (round(t["cy"], 1), t["cx"]))
        mat[r][c] = cjktext.tidy(_dedupe(" ".join(t["text"] for t in items).strip()))
    mat = _fold_vspans(mat, skel.get("vspans") or [])
    return _blank_spans(mat, skel["spans"]), stray


def _blank_spans(matrix, spans):
    for r, c, rs, cs in spans:
        for i in range(rs):
            for j in range(cs):
                if i == 0 and j == 0:
                    continue
                if 0 <= r + i < len(matrix) and 0 <= c + j < len(matrix[r + i]):
                    matrix[r + i][c + j] = ""
    return matrix


def _crop(path, bbox, pad=4, min_w=1000):
    """裁一块，返回 (png, ox, oy, k)；px = ox + x_ocr / k。"""
    im = Image.open(path).convert("RGB")
    x0, y0, x1, y1 = bbox
    x0, y0 = max(0, x0 - pad), max(0, y0 - pad)
    x1, y1 = min(im.width, x1 + pad), min(im.height, y1 + pad)
    c = im.crop((int(x0), int(y0), int(x1), int(y1)))
    k = 1.0
    if c.width < min_w:
        k = min(3.0, min_w / c.width)
        c = c.resize((int(c.width * k), int(c.height * k)), Image.LANCZOS)
    os.makedirs(os.path.join(CACHE, "img"), exist_ok=True)
    p = os.path.join(CACHE, "img", f"{_tag(path)}_{int(x0)}_{int(y0)}_{x1}_{y1}.png")
    if not os.path.exists(p):
        c.save(p)
    return p, x0, y0, k


CAPTION = re.compile(r"^\s*(?:[A-Za-z][.、)]|（[一二三四五六七八九十]+）|\([0-9]+\)|[0-9]+\.[0-9]+)\s*\S")


def _split_caption(matrix, spans):
    """一张块里塞了两张表时（012 的 A+B 外框连在一起），按“只有一格有字的标题行”切开。

    标题行本身不是任何一张表的行，直接丢掉；行号变了，合并记录也跟着平移。
    """
    cuts = []
    for i, row in enumerate(matrix):
        ne = [x for x in row if x.strip()]
        if len(ne) == 1 and len(ne[0]) <= 60 and CAPTION.match(ne[0]) and i > 0:
            cuts.append(i)
    if not cuts:
        return [{"cells": matrix, "spans": spans}]
    bounds = [0] + cuts + [len(matrix)]
    parts = []
    for a, b in zip(bounds, bounds[1:]):
        a2 = a + 1 if a in cuts else a
        if a2 >= b:
            continue
        body = matrix[a2:b]
        sp = [[r - a2, c, rs, cs] for (r, c, rs, cs) in spans if a2 <= r < b]
        parts.append({"cells": body, "spans": sp})
    return parts or [{"cells": matrix, "spans": spans}]


def _dedupe_lines(lines):
    """同一行被念两遍（位置几乎不变）只留一份。"""
    out, seen = [], set()
    for ln in lines:
        key = (re.sub(r"\s+", "", ln["text"]).lower(), round(ln["cx"] / 6), round(ln["cy"] / 6))
        if key in seen:
            continue
        seen.add(key)
        out.append(ln)
    return out


def _covered_cells(skel):
    """被合并覆盖、本来就该留空的格子，不能去补读。"""
    bad = set()
    for r, c, rs, cs in (skel.get("spans") or []):
        for i in range(rs):
            for j in range(cs):
                if i or j:
                    bad.add((r + i, c + j))
    for r, c, rs, cs in (skel.get("vspans") or []):
        for i in range(1, rs):
            bad.add((r + i, c))
    return bad


def _box(ln):
    """OCR 行的外接框。官方 rotate_rect 的 w/h 是「旋转后」的轴：
    angle≈90 时 w 其实是竖直高度、h 才是水平宽度（012 实测：Attach copy of certificate w=21 h=249）。"""
    w, h = ln.get("w", 0), ln.get("h", 0)
    if abs(ln.get("ang", 0)) >= 45:
        w, h = h, w
    return (ln["cx"] - w / 2.0, ln["cx"] + w / 2.0,
            ln["cy"] - h / 2.0, ln["cy"] + h / 2.0)


def refine(path, skel, mat, lines=(), min_ink=0.012, max_cells=60):
    """几何说有格子、像素里也有墨、但**没有任何 OCR 行覆盖过它** → 单独裁出来再读一次。

    这是「补读」，不是「猜」：只有像素证据支持才发起，读回来什么就是什么。
    必须加「无 OCR 覆盖」这一条：跨列的标题、跨格的长词，它的墨会压到邻格上，
    只看墨会把 "Ist Year" 的尾巴读成邻格的 "ear"（012 实测）。
    """
    try:
        m, _g, (w, _h) = geom._load(path)
        k = w / float(max(1, Image.open(path).width))
    except Exception:
        return mat, 0
    bad = _covered_cells(skel)
    boxes = [_box(l) for l in lines]
    ys, xs = skel["y_edges"], skel["edges"]
    done = 0
    for r in range(skel["n_rows"]):
        for c in range(skel["n_cols"]):
            if mat[r][c] or (r, c) in bad or done >= max_cells:
                continue
            cx0, cx1, cy0, cy1 = xs[c], xs[c + 1], ys[r], ys[r + 1]
            hit = any(min(bx1, cx1) - max(bx0, cx0) > 2 and
                      min(by1, cy1) - max(by0, cy0) > 2
                      for bx0, bx1, by0, by1 in boxes)
            if hit:
                continue
            y0, y1 = int(cy0 * k), int(cy1 * k)
            x0, x1 = int(cx0 * k), int(cx1 * k)
            inner = m[y0 + 3:max(y0 + 4, y1 - 3), x0 + 3:max(x0 + 4, x1 - 3)]
            if inner.size == 0 or float(inner.mean()) < min_ink:
                continue
            box = [cx0 + 1, cy0 + 1, cx1 - 1, cy1 - 1]
            if box[2] - box[0] < 6 or box[3] - box[1] < 6:
                continue
            img, _ox, _oy, _k = _crop(path, box, pad=1, min_w=260)
            got, _meta = ocr_lines(img)
            txt = _dedupe(" ".join(t["text"] for t in got).strip())
            if txt and len(txt) <= 120:
                mat[r][c] = txt
                done += 1
    return mat, done


def _root_map(skel):
    """被合并覆盖的格子 → 它真正所属的那一格（左上角）。"""
    rm = {}
    for r, c, rs, cs in (skel.get("spans") or []):
        for i in range(rs):
            for j in range(cs):
                if i or j:
                    rm[(r + i, c + j)] = (r, c)
    for r, c, rs, cs in (skel.get("vspans") or []):
        for i in range(1, rs):
            rm.setdefault((r + i, c), (r, c))
    return rm


def refine_runs(path, skel, mat, lines=(), min_ink=0.012, max_runs=40):
    """补读：把一行里「连续的空格 + 有墨 + 没被任何 OCR 行覆盖」合成一段再读。

    三条判据，缺一不可：
      1) 有墨（像素证据）——真空格不发起；
      2) 没有任何 OCR 行框覆盖过它——已经读到过的不重复读；
      3) 左右边缘不是「邻格文字续过来」——012 实测 `Ist Year` 的尾巴压进下一格，
         c2 右缘墨 0.33、c3 左缘墨 0.32，逐格补读就会读出一个 "ear"。
    被合并覆盖的格子不跳过，而是把读到的字追加到它所属的那一格：
    表头 `Course / of / Study` 分三行，OCR 偶尔只给第一行，剩下的要能补回上格。
    """
    try:
        m, _g, (w, _h) = geom._load(path)
        k = w / float(max(1, Image.open(path).width))
    except Exception:
        return mat, 0
    rm = _root_map(skel)
    boxes = [_box(l) for l in lines]
    ys, xs = skel["y_edges"], skel["edges"]

    def inner_of(r, c):
        y0, y1 = int(ys[r] * k), int(ys[r + 1] * k)
        x0, x1 = int(xs[c] * k), int(xs[c + 1] * k)
        return m[y0 + 3:max(y0 + 4, y1 - 3), x0 + 3:max(x0 + 4, x1 - 3)]

    def want(r, c):
        if mat[r][c]:
            return False
        cx0, cx1, cy0, cy1 = xs[c], xs[c + 1], ys[r], ys[r + 1]
        if any(min(bx1, cx1) - max(bx0, cx0) > 2 and
               min(by1, cy1) - max(by0, cy0) > 2
               for bx0, bx1, by0, by1 in boxes):
            return False
        inner = inner_of(r, c)
        if inner.size == 0 or float(inner.mean()) < min_ink:
            return False
        if c > 0 and mat[r][c - 1] and float(inner[:, :4].mean()) > 0.05:
            return False
        if c + 1 < skel["n_cols"] and mat[r][c + 1] and float(inner[:, -4:].mean()) > 0.05:
            return False
        return True

    done = 0
    for r in range(skel["n_rows"]):
        c = 0
        while c < skel["n_cols"] and done < max_runs:
            if not want(r, c):
                c += 1
                continue
            e = c
            while e + 1 < skel["n_cols"] and want(r, e + 1):
                e += 1
            box = [xs[c] + 1, ys[r] + 1, xs[e + 1] - 1, ys[r + 1] - 1]
            if box[2] - box[0] >= 6 and box[3] - box[1] >= 6:
                img, ox, oy, kk = _crop(path, box, pad=1, min_w=300)
                got, _meta = ocr_lines(img)
                per = {}
                for ln in got:
                    gx = ox + ln["cx"] / kk
                    gy = oy + ln["cy"] / kk
                    cc = _slot(xs, gx)
                    if c <= cc <= e:
                        per.setdefault(cc, []).append((gy, gx, ln["text"]))
                for cc, items in per.items():
                    items.sort()
                    txt = _dedupe(" ".join(t for _, _, t in items))
                    rr, rc = rm.get((r, cc), (r, cc))
                    old = mat[rr][rc]
                    mat[rr][rc] = _dedupe((old + " " + txt).strip()) if old else txt
                    boxes.append((xs[cc], xs[cc + 1], ys[r], ys[r + 1]))
                done += 1
            c = e + 1
    return mat, done


MAX_COLS = 40


def plausible(skel, lines):
    """这套「几何定骨架 + OCR 落格」只对有框线的表成立。

    回归实测：033.jpg 被读成 1×87、028.jpg 被读成 19×1 —— 都是几何在这种版式上失效，
    此时必须弃权（交给别的读法），不能把荒唐结构当答案交出去。
    """
    if skel["n_rows"] < 2 or skel["n_cols"] < 2 or skel["n_cols"] > MAX_COLS:
        return False
    if skel["n_rows"] * skel["n_cols"] > 4000:
        return False
    if not lines:
        return False
    # 行高得像个行：最矮的一行不能比中位行高小一个数量级
    ys = skel["y_edges"]
    hs = sorted(ys[i + 1] - ys[i] for i in range(len(ys) - 1))
    if hs and hs[0] * 6 < hs[len(hs) // 2]:
        return False
    return True


def read(path, use_cache=True, pad=4, debug=False, fold=True):
    """每块裁一张 → OCR 出「行 + 框」 → 按骨架落格。

    fold=False 关掉“纵向合并折叠”。折叠依赖横线判据，扫描件横线常丢，
    关掉时表头上下两行会分别保留（更忠实、但和金标的记法不同）。
    """
    os.makedirs(CACHE, exist_ok=True)
    cp = os.path.join(CACHE, _tag(path) + ".json")
    if use_cache and os.path.exists(cp):
        return json.load(open(cp, encoding="utf-8"))

    tables = []
    for bbox in gcells.blocks(path):
        skel = gcells.skeleton(path, bbox, pad=pad)
        if not fold:
            skel["vspans"] = []
        if skel["n_rows"] < 1 or skel["n_cols"] < 1:
            continue
        img, ox, oy, k = _crop(path, bbox, pad=pad)
        # 这里原来有个「行数超过 4×行数×2 就重跑」的保险，已删。
        # 它是为了绕开 max_tokens>4096 被截断导致的重复念表；根因修掉后，
        # 这个保险反而会把「一块里两张表」的正常长结果丢掉（012 的 98 行被换成缺 caption 的 93 行）。
        lines, meta = ocr_lines(img)
        lines = _dedupe_lines(lines)
        if not plausible(skel, lines):
            if debug:
                print(f"  block {bbox} 弃权：{skel['n_rows']}x{skel['n_cols']} ocr={meta.get('n')}")
            continue
        for ln in lines:
            ln["cx"] = ox + ln["cx"] / k
            ln["cy"] = oy + ln["cy"] / k
            ln["w"] /= k
            ln["h"] /= k
        if debug:
            print(f"  block {bbox} {skel['n_rows']}x{skel['n_cols']} ocr={meta['n']} "
                  f"y_edges={skel['y_edges']}")
        mat, stray = assign(lines, skel)
        mat, nref = refine_runs(path, skel, mat, lines)
        if debug and nref:
            print(f"    补读 {nref} 格")
        for part in _split_caption(mat, skel["spans"]):
            body, fx = votefix.fix(part["cells"])
            # 最后再洗一遍中文空格：refine_runs 补读和 votefix 纠正都会重新拼接文字，
            # 只洗 assign 那一处会漏（044 的「12月31 日」「施 工」就是补读拼出来的）。
            body = [[cjktext.tidy(v) if v else v for v in row] for row in body]
            tables.append({"caption": "", "bbox": bbox,
                           "n_rows": len(body), "n_cols": skel["n_cols"],
                           "cells": body, "spans": part["spans"],
                           "_ocr": {"n": meta.get("n"), "stray": stray[:10]},
                           "_fix": fx})
    json.dump(tables, open(cp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return tables
