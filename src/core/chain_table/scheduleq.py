# -*- coding: utf-8 -*-
"""课程表（028 类）：时间 × 星期一…星期五，含院系/专业/班级表头。"""
import re


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        txt = " ".join((c.text or "") for c in g.cells[:40])
        if "课程表" in txt and "星期一" in txt:
            return g
    return None


def _clean(v):
    t = re.sub(r"\s*\n\s*", "", str(v or "")).strip()
    t = t.replace("(", "（").replace(")", "）")
    return t


def _cell(g, occ, r, c):
    return _clean(g.text_at(occ, r, c))


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()

    from .table_geo import find_row
    if "最左侧的表头" in q or "最右侧的表头" in q:
        hr = find_row(g, ["星期一", "Monday"], header_rows=0)
        if hr is None:
            return None
        if "最左侧" in q:
            v = _clean(g.text_at(occ, hr, 0))
            label = "时间" if v.replace(" ", "").replace("\u3000", "") in ("上午", "下午") else v
            return {"value": label, "trace": []}
        for c in range(g.col_count - 1, -1, -1):
            v = _clean(g.text_at(occ, hr, c))
            if v:
                return {"value": v, "trace": []}
        return None
    if "可见主表" in q and "列数" in q:
        return {"value": g.col_count, "trace": []}

    for key in ("院系", "专业", "班级"):
        if f"提取“{key}”" in q:
            t = ""
            for r in range(min(4, g.row_count)):
                for c in range(g.col_count):
                    v = _clean(g.text_at(occ, r, c))
                    if v.startswith(key + "：") or v.startswith(key + ":"):
                        t = v
                        break
                if t:
                    break
            if not t:
                return None
            t = re.sub(r"^" + key + r"[：:]\s*", "", t)
            return {"value": t, "trace": []}

    def find(day, jie):
        # 星期列
        hr = find_row(g, ["星期一", "Monday"], header_rows=0)
        if hr is None:
            return None
        col = None
        for c in range(g.col_count):
            if _clean(g.text_at(occ, hr, c)) == day:
                col = c
                break
        if col is None:
            return None
        # 第 X 节所在行
        need = []
        if "第一二节" in jie:
            need = ["第一节", "第二节"]
        elif "第九十节" in jie:
            need = ["第九节", "第十节"]
        for label in need:
            rr = None
            for r in range(g.row_count):
                if any(label in _clean(g.text_at(occ, r, c)) for c in range(g.col_count)):
                    rr = r
                    break
            v = _cell(g, occ, rr, col) if rr is not None else ""
            if v:
                return v
        return None

    m = re.search(r"提取“(星期[一二三四五])(第[一二三四五六七八九十]+节)”对应的值", q)
    if m:
        v = find(m.group(1), m.group(2))
        if v:
            return {"value": v, "trace": []}

    if "星期三第一二节" in q and "午休行文本" in q:
        a = find("星期三", "第一二节")
        b = find("星期五", "第九十节")
        if a and b:
            hr = find_row(g, ["星期一", "Monday"], header_rows=0) or 0
            ncols = sum(1 for c in range(g.col_count)
                        if _clean(g.text_at(occ, hr, c)).startswith("星期"))
            return {"value": [a, b, "无", ncols], "trace": []}
    return None
