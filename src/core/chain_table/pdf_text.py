# -*- coding: utf-8 -*-
"""PDF 页面级读取工具：标准号、竖排表名、表号标签。

数据来源按优先级：
1. PDF 文字层（fitz）——标准号常被拆成多行，先去空白再拼；
2. cache/read/<stem>.ocrlines.json——整页 OCR 行，含 ang≈±90 的竖排文字。
本模块只读页面，不写任何题级答案。
"""
from __future__ import annotations
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR

import json
import os
import re

ROOT = _FILES
CACHE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "cache", "read"))


def _path(file):
    return os.path.join(ROOT, file or "")


def page_text(file, page=0):
    import fitz
    p = _path(file)
    if not os.path.exists(p):
        return ""
    doc = fitz.open(p)
    try:
        if page < 0 or page >= doc.page_count:
            return ""
        return doc[page].get_text() or ""
    finally:
        doc.close()


def standard_number(file, page=0):
    """从 PDF 文字层读 `GB/T 3620.1—2016` 这类标准号。

    PDF 常把 `GB/T3620.` 和 `1—2016` 分成两行，先把整页空白去掉再匹配。
    """
    t = re.sub(r"\s+", "", page_text(file, page))
    m = re.search(r"(GB/T)(\d+(?:\.\d+)?)[—\-–](\d{4})", t, re.I)
    if not m:
        return None
    return f"{m.group(1)} {m.group(2)}—{m.group(3)}"


def ocr_lines(file):
    stem = os.path.splitext(file or "")[0]
    p = os.path.join(CACHE, stem + ".ocrlines.json")
    if not os.path.exists(p):
        return []
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return []


def _is_vertical(x):
    return abs(float(x.get("ang") or 0)) >= 80


def table_labels(file):
    """页面上所有“表1/表2/表1(续)”标签，按出现位置排序。"""
    out = []
    for x in ocr_lines(file):
        t = str(x.get("text") or "").strip()
        if re.fullmatch(r"表\s*\d+\s*(?:[（(]续[）)])?", t):
            t = re.sub(r"\s+", "", t).replace("(", "（").replace(")", "）")
            if t not in [o["text"] for o in out]:
                out.append({"text": t, "x": float(x.get("cx") or 0),
                            "y": float(x.get("cy") or 0)})
    return sorted(out, key=lambda z: (z["y"], z["x"]))


def vertical_texts(file, min_height=60):
    """竖排长文本（表名/栏目名），按 x 从大到小。"""
    out = []
    for x in ocr_lines(file):
        if not _is_vertical(x):
            continue
        t = re.sub(r"\s+", " ", str(x.get("text") or "")).strip()
        if not t or float(x.get("h") or 0) < min_height:
            continue
        out.append({"text": t, "x": float(x.get("cx") or 0),
                    "y": float(x.get("cy") or 0), "h": float(x.get("h") or 0)})
    return sorted(out, key=lambda z: -z["x"])


def vertical_title(file, side="left"):
    """读左侧/右侧竖排表名；有“表N”标签时拼成完整表名。

    071/072 的 PDF 横放，x 大的在视觉左侧，因此 left 取 x 最大的一侧。
    多表页（072）左侧只取“表N（续）”标签，右侧取“表2 + 竖排表名”。
    """
    labels = table_labels(file)
    verts = []
    for v in vertical_texts(file):
        t = v["text"]
        cjk = len(re.findall(r"[\u4e00-\u9fff]", t))
        if cjk < 4 or len(t) < 8 or t.startswith("注") or "注：" in t \
                or not re.search(r"(?:型|纯钛).{0,12}牌号|牌号.{0,8}(?:及|和)化学成分", t):
            continue
        verts.append(v)
    if not verts:
        return labels[0]["text"] if labels else None
    verts = sorted(verts, key=lambda z: -z["x"] if side == "left" else z["x"])
    main = verts[0]
    if len(labels) >= 2:
        if side == "left":
            return max(labels, key=lambda z: z["x"])["text"]
        lab = min(labels, key=lambda z: z["x"])
        return f"{lab['text']} {main['text']}".strip()
    lab = min(labels, key=lambda z: abs(z["x"] - main["x"])) if labels else None
    return f"{lab['text']} {main['text']}".strip() if lab else main["text"]


def has_table_label(file, pattern):
    return any(re.search(pattern, x["text"]) for x in table_labels(file))
