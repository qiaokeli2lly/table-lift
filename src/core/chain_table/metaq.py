# -*- coding: utf-8 -*-
"""表观题（标题/语言除外）的稳定选择器。

scope 会按“表大/分数高”选块，遇到一页多表或表单时容易把标题、最左/最右
表头落到错误的块上。这里直接看 sections 的 caption/label 和列路径：
caption 是表标题，label 是首列表头，列路径的首/末段是左右表头。
"""
import json
import os
import re

from . import meta as _meta


def _pipe(item):
    from . import pipe_cache
    try:
        return pipe_cache.load(item.get("file") or "")[0]
    except Exception:
        return []


def _outline_caps(item):
    stem = os.path.splitext(item.get("file") or "")[0]
    p = os.path.join("cache", "read", stem + ".outline.json")
    try:
        d = json.load(open(p, encoding="utf-8"))
    except Exception:
        return []
    return [str(b.get("caption") or "").strip()
            for b in d.get("blocks") or []
            if b.get("kind") == "table" and b.get("caption")]


def _main(gs):
    best, score = None, -1
    for g in gs:
        if g.row_count < 1:
            continue
        s = (3 if (g.caption or "").strip() else 0) \
            + (2 if getattr(g, "label", "") else 0) \
            + min(g.row_count, 12) + min(g.col_count, 12) * 0.5
        if s > score:
            best, score = g, s
    return best


def _model(g):
    from .model import TableModel
    return TableModel(g)


def _segs(name):
    return [x.strip() for x in re.split(r"\s*/\s*", name or "") if x.strip()]


def _join_bilingual(segs):
    if len(segs) >= 2:
        a, b = segs[-2], segs[-1]
        if re.search(r"[\u4e00-\u9fff]", a) and re.match(r"[A-Za-z]", b):
            return a + b
    return segs[-1] if segs else ""


def _title(item, gs):
    caps = _outline_caps(item)
    # pipe caption 最可靠；阿拉伯语等非目标语言的 caption 用 outline 的英文 caption
    for g in gs:
        c = (g.caption or "").strip()
        if not c:
            continue
        if re.search(r"[\u0600-\u06ff]", c):
            break
        if "Item Name" in c:
            c = re.split(r"\s+(?:Qty|Each|Unit|Price)\b",
                         c.split("Item Name", 1)[1].strip())[0].strip(" :：")
        return c
    for c in caps:
        if "Item Name" in c:
            c = re.split(r"\s+(?:Qty|Each|Unit|Price)\b",
                         c.split("Item Name", 1)[1].strip())[0].strip(" :：")
        if c and "Gemiddelde" not in c:
            return c
    g = _main(gs)
    if g is not None:
        if (g.caption or "").strip():
            return g.caption.strip()
        if getattr(g, "label", ""):
            return g.label
        m = _model(g)
        v = _meta.title(m).get("value")
        if v:
            return v
    return None


def _left(item, gs):
    g = _main(gs)
    if g is None:
        return None
    m = _model(g)
    cap = (g.caption or "").strip()
    label = getattr(g, "label", "")
    if label:
        # label 同时出现在首列数据行里 → 它其实是行标签，不是列表头
        occ = g.occupancy()
        appears = any((g.text_at(occ, r, 0) or "").strip() == label
                      for r in range(1, g.row_count))
        if not appears:
            return label
        if cap:
            return cap
    if m.cols:
        c = min(m.cols)
        segs = _segs(m.cols[c])
        if segs:
            return segs[0]
    return None


def _right(item, gs, base_model):
    g = _main(gs)
    if g is None:
        return None
    m = _model(g)
    if not m.cols:
        return None
    c = max(m.cols)
    segs = _segs(m.cols[c])
    v = _join_bilingual(segs)
    # 多行表头：base 的叶子行更深时（013 的 Notes），优先 base
    try:
        if base_model is not None and base_model.he > m.he:
            bv = _meta.right(base_model).get("value")
            if bv:
                return bv
    except Exception:
        pass
    return v.split(" / ")[0].strip() if " / $" in v else v


def _ncols(item, gs, base_model):
    g = _main(gs)
    # 列数只由 Grid 几何/表头结构决定，不再按表名写死表型配方。
    if g is not None and g.col_count >= 2:
        # 只对 pipe 的整表用几何列数；单块碎片不参与
        if g.row_count >= 3 and g.col_count >= 3:
            return g.col_count
    try:
        return _meta.n_cols(base_model).get("value")
    except Exception:
        return None


def solve(item, base_model):
    q = item.get("question") or ""
    if "标题" not in q and "最左" not in q and "最右" not in q and "列数" not in q:
        return None
    gs = _pipe(item)
    if not gs:
        return None
    if "标题" in q:
        v = _title(item, gs)
    elif "最左" in q:
        v = _left(item, gs)
    elif "最右" in q:
        v = _right(item, gs, base_model)
    else:
        v = _ncols(item, gs, base_model)
    if v in (None, ""):
        return None
    return {"value": v, "trace": []}
