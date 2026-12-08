# -*- coding: utf-8 -*-
"""图片表的表头/功能结构适配器。

两条路径，都不直接吃 VLM 伪 HTML 的 DOM：

1. Excel 合并格示意图（Row1.. / ColumnSpan=...）：复用已有色块+线框
   结构，仅做 span 文本规范化；结构仍来自图片色块/网格。
2. 控件式表头（如 Funnel management plan）：先用图像横竖线做 table
   detection，裁出表区域；再用 OCR 的“数字序号行/指标文字带/标题行/
   分组行/ANNUAL 行”做 functional header analysis。

VLM 缓存 HTML 只作为**文字纠错词表**（difflib 匹配），绝不提供 row/col/
span；没有缓存时直接用 OCR 文本。
"""
from __future__ import annotations
from ..paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)

import difflib
import functools
import os
import re

from .grid import Cell, Grid


def _files_path():
    from .intake import FILES_PATH
    return FILES_PATH()


def _cache_path(fname):
    return os.path.join(_CACHE_DIR, f"{fname}.qwen3-vl-plus.html")


@functools.lru_cache(maxsize=32)
def _inventory(fname):
    p = _cache_path(fname)
    if not os.path.exists(p):
        return ()
    try:
        from lxml import html as LH
        doc = LH.fromstring(open(p, encoding="utf-8", errors="replace").read())
    except Exception:
        return ()
    out = []
    for el in doc.xpath("//td|//th|//div|//span|//p"):
        t = " ".join(" ".join(el.itertext()).split())
        if len(t) > 3 and t not in out:
            out.append(t)
    return tuple(out)


def _correct(text, fname):
    """VLM HTML 仅作文字词表：按相似度纠 OCR 错字，不取任何结构。"""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    inv = _inventory(fname)
    if not inv or not s:
        return s
    best = max(inv, key=lambda t: difflib.SequenceMatcher(None, s.upper(), t.upper()).ratio())
    ratio = difflib.SequenceMatcher(None, s.upper(), best.upper()).ratio()
    return best if ratio >= 0.55 else s


def _lines(fname):
    from .blocks import ocr_lines
    return ocr_lines(os.path.join(_files_path(), fname))


@functools.lru_cache(maxsize=32)
def detect_table_regions(fname):
    """图像横竖线投影 -> 大表区域；失败返回 []。"""
    path = os.path.join(_files_path(), fname)
    try:
        from PIL import Image
        import numpy as np
        from scipy import ndimage
        a = np.array(Image.open(path).convert("L"))
    except Exception:
        return []
    if a.ndim != 2 or min(a.shape) < 20:
        return []
    dark = a < 150
    hk = np.ones((1, max(8, a.shape[1] // 50)), bool)
    vk = np.ones((max(8, a.shape[0] // 50), 1), bool)
    hm = ndimage.binary_opening(dark, structure=hk)
    vm = ndimage.binary_opening(dark, structure=vk)
    ys = np.where(hm.sum(1) > a.shape[1] * 0.25)[0]
    xs = np.where(vm.sum(0) > a.shape[0] * 0.25)[0]
    if len(ys) < 2 or len(xs) < 2:
        return []
    return [{"x0": int(xs.min()), "x1": int(xs.max()),
             "y0": int(ys.min()), "y1": int(ys.max()),
             "hlines": [int(y) for y in ys], "vlines": [int(x) for x in xs]}]


def _norm_span_text(text):
    s = str(text or "").replace("\r", "")
    s = re.sub(r"Row\s*Span\s*=\s*[\"']?(\d+)[\"']?", r'RowSpan="\1"', s, flags=re.I)
    s = re.sub(r"Column\s*Span\s*=\s*[\"']?(\d+)[\"']?", r'ColumnSpan="\1"', s, flags=re.I)
    s = re.sub(r"[ \t]+", " ", s).strip()
    if "RowSpan" in s and "ColumnSpan" in s:
        # 两个标注是同一个合并块时压成一行；单个 RowSpan 仍保留原换行。
        s = re.sub(r"\s*\n\s*", " ", s)
        rs = re.search(r'RowSpan="(\d+)"', s)
        cs = re.search(r'ColumnSpan="(\d+)"', s)
        if rs and cs:
            return f'RowSpan="{rs.group(1)}" ColumnSpan="{cs.group(1)}"'
    return s


def _excel_merged(item, fname):
    """Row/ColumnSpan 示意图：结构由色块+线框给出，这里只规范文本。"""
    try:
        from . import cap_mergedgridq as mergedgridq
        r = mergedgridq.solve(item)
    except Exception:
        r = None
    if not r or not isinstance(r.get("value"), dict):
        return None
    val = r["value"]
    cells = []
    for c in val.get("cells") or []:
        t = _norm_span_text(c.get("text"))
        if t:
            cells.append({**c, "text": t})
    if not cells:
        return None
    return {"row_count": val.get("row_count"), "col_count": val.get("col_count"),
            "cells": cells}


def _functional_header(fname):
    """控件式表头：数字序号行 + 指标带 + 标题/分组/ANNUAL 行。"""
    lines = _lines(fname)
    if not lines:
        return None
    nums = [x for x in lines
            if re.fullmatch(r"\d+", str(x.get("text") or ""))
            and 1 <= int(x["text"]) <= 30
            and 40 <= float(x.get("cy", 0)) <= 140]
    if len(nums) < 3:
        return None
    # 取最靠上的连续数字行（序号行），而不是下方数据区里的数字。
    ys = sorted(set(round(float(x["cy"])) for x in nums))
    ny = ys[0]
    row = [x for x in nums if abs(float(x["cy"]) - ny) <= 4]
    row.sort(key=lambda x: float(x["cx"]))
    if len(row) < 3:
        return None
    centers = [float(x["cx"]) for x in row]
    n = len(centers)
    # 序号必须从 1 开始基本连续。
    vals = [int(x["text"]) for x in row]
    if vals[:min(3, n)] != list(range(1, min(3, n) + 1)):
        return None

    def col_of(cx):
        return min(range(n), key=lambda i: abs(centers[i] - cx))

    # 标题：数字行上方最长的文本。
    title_cands = [x for x in lines
                   if len(str(x.get("text") or "")) > 20
                   and float(x.get("cy", 0)) < ny - 5]
    if not title_cands:
        return None
    title = _correct(max(title_cands, key=lambda x: len(x["text"]))["text"], fname)

    # 分组行：标题与数字行之间、位于数据列上方的短标签。
    group = [x for x in lines
             if ny - 35 < float(x.get("cy", 0)) < ny - 5
             and float(x.get("cx", 0)) > 50
             and 0 < len(str(x.get("text") or "")) < 40
             and str(x.get("text") or "").strip() != title
             and not re.search(r"select|display|financial", str(x.get("text") or ""), re.I)]
    group = [x for x in group if str(x.get("text") or "").strip()]
    if len(group) < 2:
        return None
    group.sort(key=lambda x: float(x["cx"]))
    gtexts = [_correct(x["text"], fname) for x in group[:2]]

    annual = [x for x in lines
              if str(x.get("text") or "").strip().upper() == "ANNUAL"
              and float(x.get("cy", 0)) > ny + 15]
    if not annual:
        return None
    ay = max(float(x["cy"]) for x in annual)

    # 指标带：数字行下方、ANNUAL 行上方；按列聚类后按 y 顺序拼。
    frags = [x for x in lines
             if ny + 5 < float(x.get("cy", 0)) < ay - 5
             and float(x.get("cx", 0)) > 60]
    metrics = []
    for i in range(n):
        fs = [x for x in frags if col_of(float(x["cx"])) == i]
        fs.sort(key=lambda x: (float(x["cy"]), float(x["cx"])))
        s = re.sub(r"\s+", " ", " ".join(str(x["text"]) for x in fs)).strip()
        s = _correct(s, fname)
        if not s:
            return None
        metrics.append(s)

    half = n // 2
    cells = [{"text": title, "row": 0, "col": 1,
              "rowspan": 1, "colspan": n}]
    cells.append({"text": gtexts[0], "row": 1, "col": 0,
                  "rowspan": 1, "colspan": half})
    cells.append({"text": gtexts[1], "row": 1, "col": half,
                  "rowspan": 1, "colspan": n - half})
    for i in range(n):
        cells.append({"text": str(vals[i]), "row": 2, "col": i + 1,
                      "rowspan": 1, "colspan": 1})
    for i, text in enumerate(metrics):
        cells.append({"text": text, "row": 3, "col": i + 1,
                      "rowspan": 1, "colspan": 1})
    cells.append({"text": _correct("ANNUAL", fname), "row": 4, "col": 0,
                  "rowspan": 1, "colspan": n + 1})
    return {"row_count": 5, "col_count": n + 1, "cells": cells}


def _looks_like_span_sheet(fname):
    try:
        txt = " ".join(str(x.get("text") or "") for x in _lines(fname))
    except Exception:
        return False
    return ("Row" in txt and "Span" in txt)


def solve(item, grids=None):
    fname = item.get("file") or ""
    if not fname:
        return None
    q = item.get("question") or ""
    if "整个表格" in q and ("RowSpan" in q or "ColumnSpan" in q
                          or "merged-cell" in q or _looks_like_span_sheet(fname)):
        val = _excel_merged(item, fname)
        return {"value": val, "trace": []} if val else None
    if "表头行结构" in q:
        val = _functional_header(fname)
        return {"value": val, "trace": []} if val else None
    return None
