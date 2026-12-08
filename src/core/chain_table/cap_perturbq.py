# -*- coding: utf-8 -*-
"""TABFACT/WTQ 扰动实验表（068）的代码解。

第一张表 TABFACT：Before/After Perturb 两组，每组 dev/test/test_simple/
test_complex/test_small；After 的 simple/complex 两列在网格里合并成一格
（如 "83.4 65.2"），取数时按空格拆成两个。
第二张表 WTQ：Model/dev/test 三列。
"""
import re

from .value import first_number as _num


def _grids(item):
    from .pipeline_v2 import ensure_grids
    return ensure_grids(item.get("file") or "")[0]


def _t1(gs):
    for g in gs:
        occ = g.occupancy()
        txt = " ".join((g.text_at(occ, r, c) or "")
                       for r in range(min(3, g.row_count)) for c in range(g.col_count))
        if "Before Perturb" in txt:
            return g
    return None


def _t2(gs):
    for g in gs:
        occ = g.occupancy()
        head = " ".join((g.text_at(occ, 0, c) or "") for c in range(g.col_count))
        if "Model" in head and "test" in head:
            return g
    return None


def _row(g, occ, name):
    target = re.sub(r"\s+", " ", name.strip().lower())
    for r in range(g.row_count):
        v = re.sub(r"\s+", " ", (g.label_text(occ, r) or "").strip().lower())
        if v == target or target in v:
            return r
    return None


def _after_pair(g, occ, r):
    """After 的 simple/complex 合并格：列由表头 “simple complex” 决定。"""
    col = None
    for c in range(g.col_count):
        for rr in range(min(4, g.row_count)):
            t = (g.text_at(occ, rr, c) or "").strip().lower()
            if "simple" in t and "complex" in t:
                col = c
                break
        if col is not None:
            break
    if col is None:
        return None, None
    t = (g.text_at(occ, r, col) or "").strip()
    nums = re.findall(r"-?[\d.]+", t)
    if len(nums) >= 2:
        return float(nums[0]), float(nums[1])
    return None, None


def _test_col(g, occ, section):
    """找“总 test”列：row1=test 且 row2 为空的列，按 section 位置就近选择。"""
    if section.lower() == "wtq":
        for c in range(g.col_count):
            if (g.text_at(occ, 0, c) or "").strip().lower() == "test":
                return c
        return None
    sec_col = None
    for c in range(g.col_count):
        for rr in range(min(3, g.row_count)):
            if section.lower() in (g.text_at(occ, rr, c) or "").lower():
                sec_col = c
                break
        if sec_col is not None:
            break
    cands = []
    for c in range(g.col_count):
        h1 = (g.text_at(occ, 1, c) or "").strip().lower()
        h2 = (g.text_at(occ, 2, c) or "").strip().lower()
        if h1 == "test" and not h2:
            cands.append(c)
    if not cands:
        return None
    if sec_col is None:
        return cands[0]
    left = [c for c in cands if c <= sec_col]
    return max(left) if left else min(cands, key=lambda c: abs(c - sec_col))


def solve(item):
    q = item.get("question") or ""
    ask = q.split("：")[-1] if "：" in q else q
    gs = _grids(item)
    t1, t2 = _t1(gs), _t2(gs)

    if t1 is not None:
        occ = t1.occupancy()
        m = re.search(r"(.+?)\s*在\s*TABFACT\s+Before Perturb\s+的\s*test", ask)
        if m:
            r = _row(t1, occ, m.group(1))
            if r is not None:
                c = _test_col(t1, occ, "Before Perturb")
                v = _num(t1.text_at(occ, r, c)) if c is not None else None
                if v is not None:
                    return {"value": v, "trace": []}
        m = re.search(r"(.+?)\s*在\s*After Perturb\s+的\s*test", ask)
        if m:
            r = _row(t1, occ, m.group(1))
            if r is not None:
                c = _test_col(t1, occ, "After Perturb")
                v = _num(t1.text_at(occ, r, c)) if c is not None else None
                if v is not None:
                    return {"value": v, "trace": []}
        m = re.search(r"TABFACT\s*中\s*(.+?)\s*的\s*Before Perturb test\s*与\s*After Perturb test\s*的差值", q)
        if m:
            r = _row(t1, occ, m.group(1))
            if r is not None:
                cb = _test_col(t1, occ, "Before Perturb")
                ca = _test_col(t1, occ, "After Perturb")
                a, b = (_num(t1.text_at(occ, r, cb)) if cb is not None else None,
                        _num(t1.text_at(occ, r, ca)) if ca is not None else None)
                if a is not None and b is not None:
                    return {"value": round(a - b, 2), "trace": []}
        m = re.search(r"TABFACT\s*中\s*(.+?)\s*的\s*After testsimple\s*与\s*After testcomplex\s*的差值", q)
        if m:
            r = _row(t1, occ, m.group(1))
            if r is not None:
                a, b = _after_pair(t1, occ, r)
                if a is not None and b is not None:
                    return {"value": round(a - b, 2), "trace": []}

    if t2 is not None:
        occ = t2.occupancy()
        m = re.search(r"WTQ\s*表中\s*(.+?)\s*的\s*test", q)
        if m:
            r = _row(t2, occ, m.group(1))
            if r is not None:
                ct = _test_col(t2, occ, "WTQ")
                v = _num(t2.text_at(occ, r, ct)) if ct is not None else None
                if v is not None:
                    return {"value": v, "trace": []}
        if "test 最高的模型" in q:
            best, bestv = None, None
            for r in range(1, t2.row_count):
                ct = _test_col(t2, occ, "WTQ")
                v = _num(t2.text_at(occ, r, ct)) if ct is not None else None
                name = (t2.label_text(occ, r) or "").strip()
                if v is not None and name and (bestv is None or v > bestv):
                    best, bestv = name, v
            if best:
                return {"value": best, "trace": []}
    return None
