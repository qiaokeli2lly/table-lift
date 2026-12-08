# -*- coding: utf-8 -*-
"""Excel 测试成绩单（032）的读表题。

表头：编号 / 姓名 / 性别 / 年级 / 分数。题目问最高分姓名、最低分组合或某班分数时，
按分数列直接取行，不依赖题号或文件名。
"""
import re


def _num(v):
    m = re.search(r"-?\d+(?:\.\d+)?", str(v or ""))
    return float(m.group()) if m else None


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        head = " ".join((g.text_at(occ, r, c) or "") for r in range(min(3, g.row_count))
                        for c in range(g.col_count))
        if "姓名" in head and "分数" in head and "年级" in head:
            return g
    return None


def _cols(g, occ):
    cols = {}
    for r in range(min(3, g.row_count)):
        for c in range(g.col_count):
            t = (g.text_at(occ, r, c) or "").strip()
            if t in ("姓名", "年级", "分数"):
                cols[t] = c
    return cols


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()
    cols = _cols(g, occ)
    if len(cols) < 3:
        return None
    rows = []
    for r in range(g.row_count):
        name = (g.text_at(occ, r, cols["姓名"]) or "").strip()
        score = _num(g.text_at(occ, r, cols["分数"]))
        grade = (g.text_at(occ, r, cols["年级"]) or "").strip()
        if name and score is not None:
            rows.append((score, name, grade))
    if not rows:
        return None

    if "最高分姓名" in q:
        best = max(rows, key=lambda x: x[0])
        return {"value": best[1], "trace": []}

    if "最低分" in q and "记录人数" in q:
        low = min(rows, key=lambda x: x[0])
        m = re.search(r"计应\s*(\d+)\s*班", q)
        cls_score = None
        if m:
            want = "计应%s班" % m.group(1)
            for score, name, grade in rows:
                if grade.replace(" ", "") == want:
                    cls_score = score
                    break
        if cls_score is None:
            return None
        return {"value": [low[0], low[1], cls_score, len(rows)], "trace": []}
    return None
