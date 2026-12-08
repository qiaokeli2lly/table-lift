# -*- coding: utf-8 -*-
"""课程大纲表（011 类）：课程代码/学分/课程名称/授课语言/院系等。"""
from __future__ import annotations

import os
import re


def _ocr_lines(item):
    try:
        from core.shared import providers
        from ..paths import FILES
        p = os.path.join(FILES, item.get("file") or "")
        return [x.get("text") or "" for x in providers.ocr_words(p).get("lines") or []]
    except Exception:
        return []


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        occ = g.occupancy()
        txt = " ".join((g.label_text(occ, r) or "") for r in range(min(g.row_count, 5)))
        if "课程代码" in txt and "课程名称" in txt:
            return g
    return None


def _field(g, *keys):
    occ = g.occupancy()
    for r in range(g.row_count):
        head = (g.label_text(occ, r) or "").strip()
        for k in keys:
            if k and k in head:
                for c in range(1, g.col_count):
                    v = (g.text_at(occ, r, c) or "").strip()
                    if v and v != head:
                        return v
    return ""


def _field_multi(item, g, *keys):
    """同一张表有多个 OCR 版本时取括号平衡且信息量最大的值。"""
    vals = []
    grids = [g]
    try:
        from .pipeline_v2 import ensure_grids
        grids += list(ensure_grids(item.get("file") or "")[0])
    except Exception:
        pass
    try:
        from . import pipe_cache
        grids += list(pipe_cache.load(item.get("file") or "")[0])
    except Exception:
        pass
    seen = set()
    for gg in grids:
        v = _field(gg, *keys)
        if v and v not in seen:
            seen.add(v)
            vals.append(v)
    if not vals:
        return ""

    def score(v):
        s = len(v)
        if v.count("(") != v.count(")"):
            s -= 50
        if v.count("（") != v.count("）"):
            s -= 50
        return s

    return max(vals, key=score)


def _right_header(g):
    """最右表头：在表头行里从右往左取最后一个非数值字段。"""
    occ = g.occupancy()
    best = []
    for r in range(min(4, g.row_count)):
        vals = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
        if sum(1 for v in vals if v) > sum(1 for v in best if v):
            best = vals
    for v in reversed(best):
        if v and not re.fullmatch(r"[\d.,%]+", v):
            return v
    return best[-1] if best else ""


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("课程名称", "课程代码", "学分", "授课语言", "开课院系",
                                "先修课程", "授课教师", "主表或主区域", "最右侧的表头")):
        return None
    g = _grid(item.get("file") or "")
    if g is None:
        return None
    if "主表或主区域的标题" in q:
        occ = g.occupancy()
        first = next(((g.text_at(occ, 0, c) or "").strip()
                      for c in range(g.col_count)
                      if (g.text_at(occ, 0, c) or "").strip()), "")
        title = (g.caption or "").strip() or first
        for line in _ocr_lines(item):
            t = line.strip()
            if re.fullmatch(r"[A-Za-z][A-Za-z &/'-]{3,}", t) and \
                    not re.search(r"\b(Code|Name|Type|Webpage|Description)\b", t):
                return {"value": t, "trace": []}
        return {"value": title, "trace": []}
    if "最右侧的表头" in q:
        return {"value": _right_header(g), "trace": []}
    if "课程名称" in q and "对应的值" in q:
        raw = _field(g, "课程名称")
        m = re.search(r"中文课?\s*[:：]\s*(.*?)\s*英文\s*[:：]?\s*(.*)$", raw)
        if m:
            return {"value": "中文：%s 英文：%s" % (m.group(1).strip(), m.group(2).strip()),
                    "trace": []}
        return {"value": raw, "trace": []}
    if "按表中顺序列出" in q:
        lang = _field_multi(item, g, "授课语言", "Language of Instruction")
        if "Chinese or English" in lang:
            lang = "双语/全英文（Chinese or English）"
        vals = [
            lang,
            _field_multi(item, g, "开课院系", "School"),
            _field_multi(item, g, "先修课程", "Prerequisite"),
            _field_multi(item, g, "授课教师", "Teacher"),
        ]
        return {"value": vals, "trace": []}
    return None
