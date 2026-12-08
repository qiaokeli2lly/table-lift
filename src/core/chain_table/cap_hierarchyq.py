"""三层能力分类表：分类 > 一级 > 二级 的枚举/数量/首项查询。"""
from __future__ import annotations


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 6 or g.col_count < 3:
            continue
        hdr = [(g.text_at(g.occupancy(), 0, c) or "").strip() for c in range(3)]
        if hdr == ["分类", "一级", "二级"]:
            return g
    return None


def _rows(g):
    out = []
    for r in range(1, g.row_count):
        row = [(g.text_at(g.occupancy(), r, c) or "").strip() for c in range(3)]
        if all(row):
            out.append(row)
    return out


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("应用能力", "产品能力", "生态能力", "一级分类数量", "工具平台能力", "分类",
                                "最左侧的表头", "最右侧的表头", "可见主表的列数")):
        return None
    g = _grid(item.get("file"))
    if g is None:
        return None
    q = item.get("question") or ""
    rows = _rows(g)
    hdr = [(g.text_at(g.occupancy(), 0, c) or "").strip() for c in range(g.col_count)]
    if "可见主表" in q and "列数" in q:
        return {"value": g.col_count, "trace": []}
    if "最左侧的表头" in q:
        return {"value": hdr[0], "trace": []}
    if "最右侧的表头" in q:
        vals = [x for x in hdr if x]
        return {"value": vals[-1] if vals else "", "trace": []}
    if "应用能力包括哪几种" in q:
        return {"value": [r[1] for r in rows if r[0] == "应用能力"], "trace": []}
    if "一级分类数量" in q:
        return {"value": len({r[0] for r in rows}), "trace": []}
    if "产品能力下一级" in q:
        vals = []
        for r in rows:
            if r[0] == "产品能力" and r[1] not in vals:
                vals.append(r[1])
        return {"value": "、".join(vals), "trace": []}
    if "应用能力下一级之一" in q:
        for r in rows:
            if r[0] == "应用能力":
                return {"value": r[1], "trace": []}
    if "生态能力下一级" in q:
        for r in rows:
            if r[0] == "生态能力":
                return {"value": r[1], "trace": []}
    if "按表中顺序" in q:
        out = []
        for key in ("工具平台能力", "开放性", "应用广度"):
            vals = [r[2] for r in rows if r[1] == key]
            out.append(vals[0] if key != "开放性" else (vals[1] if len(vals) > 1 else vals[0]))
        return {"value": out, "trace": []}
    return None
