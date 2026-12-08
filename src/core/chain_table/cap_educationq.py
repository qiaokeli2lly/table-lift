# -*- coding: utf-8 -*-
"""印度教师资格档案中的 Co-Scholastic Achievement 表（012）的代码解。

上半张是 1–9 项活动，右侧统一要求“Attach copy of certificate”；
下半张按 A/B/C 分数学、科学、社会科学三组课程成绩。题面只取主表标题、
列数、最左/最右表头、第一个体育项目、证书要求、NCC 项目、文化活动。
"""
import re

from .grid_sem import visible_columns


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        txt = " ".join((g.text_at(occ, r, c) or "")
                       for r in range(g.row_count) for c in range(g.col_count))
        # 按表内字段识别教师资格档案表，不依赖标题。
        if ("Subject Offered" in txt
                and ("Attach copy" in txt or "B.Sc" in txt or "B.A" in txt)):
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

    from .table_geo import find_col, find_row

    def header_row():
        r = find_row(g, ["Attach copy of certificate", "Attach copy"],
                     cols=tuple(range(g.col_count)), header_rows=0)
        return r if r is not None else 1

    def first_row_text():
        for c in range(g.col_count):
            t = at(0, c)
            if t:
                return t
        return ""

    if "数学表的阶段数" in q:
        # 数学表在 A 段，阶段列名是 1st/IInd/IIIrd Year；科学、社会科学
        # 分别取 B/C 段每行的 Subject Offered 列。
        def section(start_pat, end_pat):
            rs = []
            on = False
            for r in range(g.row_count):
                a = at(r, 0)
                if a.startswith(start_pat):
                    on = True
                    continue
                if on and end_pat and a.startswith(end_pat):
                    break
                if on:
                    rs.append(r)
            return rs

        math_rows = section("A. Only", "B. Only")
        stages = set()
        for r in math_rows:
            for c in range(g.col_count):
                t = at(r, c)
                m = re.match(r"^(1st|IInd|IIIrd|IVth|Vth)\s+Year", t, re.I)
                if m:
                    stages.add(m.group(1).lower())
        subj_hdr = None
        for rr in range(g.row_count):
            for cc in range(g.col_count):
                if "Subject Offered" in (g.text_at(g.occupancy(), rr, cc) or ""):
                    subj_hdr = cc
                    break
            if subj_hdr is not None:
                break
        subj_col = (subj_hdr + 1) if subj_hdr is not None else None
        sci = []
        for r in section("B. Only", "C. Only"):
            if not (at(r, 0).startswith("B.Sc") or at(r, 0).startswith("B.A")):
                continue
            t = at(r, subj_col) if subj_col is not None else ""
            if t and not re.fullmatch(r"[\d.%\s]+", t) and t not in sci:
                sci.append(t)
        soc = []
        for r in section("C. Only", ""):
            if not (at(r, 0).startswith("B.Sc") or at(r, 0).startswith("B.A")):
                continue
            t = at(r, subj_col) if subj_col is not None else ""
            if t and not re.fullmatch(r"[\d.%\s]+", t) and t not in soc:
                soc.append(t)
        cert_col = find_col(g, ["Attach copy of certificate", "Attach copy"],
                            header_rows=g.row_count)
        cert = "是" if cert_col is not None and at(1, cert_col) else "否"
        return {"value": [len(stages), *sci, *soc, cert], "trace": []}

    if ("主表" in q or "主区域" in q) and "标题" in q:
        t = first_row_text()
        t = re.sub(r"\s*:\s*$", "", t)
        t = t.replace("Co- Scholastic", "Co-Scholastic")
        return {"value": t, "trace": []}
    if "列数" in q:
        return {"value": visible_columns(g)["col_count"], "trace": []}
    if "最左侧的表头" in q:
        return {"value": at(header_row(), 0), "trace": []}
    if "最右侧的表头" in q:
        hr = header_row()
        for c in range(g.col_count - 1, -1, -1):
            if at(hr, c):
                return {"value": at(hr, c), "trace": []}
    if "证书要求" in q:
        cert_col = find_col(g, ["Attach copy of certificate", "Attach copy"],
                            header_rows=g.row_count)
        return {"value": (at(1, cert_col) if cert_col is not None else ""),
                "trace": []}
    if "第一个体育项目" in q:
        r = find_row(g, ["Representing National"], header_rows=0)
        if r is None:
            return None
        return {"value": at(r, 1), "trace": []}
    if "NCC" in q:
        for r in range(g.row_count):
            if "NCC" in at(r, 1):
                return {"value": at(r, 1), "trace": []}
    if "文化活动" in q:
        for r in range(g.row_count):
            if "Certificate of performance" in at(r, 1):
                return {"value": at(r, 1), "trace": []}
    return None
