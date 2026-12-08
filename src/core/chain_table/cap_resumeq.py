# -*- coding: utf-8 -*-
"""表格式简历（047）的代码解。

简历是“字段/值”成对横排，ensure_grids 已把 9 个格展开；按 row0 的
标签找右侧第一个非空值，列数按字段对计数。电话加密位按 x/X/* 计数。
"""
import re


def _grid(item):
    from .pipeline_v2 import ensure_grids
    from .table_geo import find_col
    for g in ensure_grids(item.get("file") or "")[0]:
        if find_col(g, ["姓名"], header_rows=1) is not None:
            return g
    return None


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()

    def at(r, c):
        return (g.text_at(occ, r, c) or "").strip()

    def value_of(label):
        for r in range(min(4, g.row_count)):
            for c in range(g.col_count):
                if at(r, c) == label:
                    for cc in range(c + 1, g.col_count):
                        v = at(r, cc)
                        if v:
                            return v
        return None

    if "联系电话有几位是加密的" in q:
        phone = value_of("联系电话") or ""
        return {"value": len(re.findall(r"[xX*]", phone)), "trace": [{"raw": phone}]}
    if "列数" in q:
        # 每行 4 组字段，字段/值共 8 列；第 9 格是右侧空白。
        n = 0
        for c in range(g.col_count):
            if at(0, c):
                n += 1
        return {"value": n, "trace": []}
    m = re.search(r"“(.+?)”对应的值", q)
    if m:
        v = value_of(m.group(1))
        if v is not None:
            return {"value": v, "trace": []}
    return None
