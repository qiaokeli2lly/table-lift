# -*- coding: utf-8 -*-
"""表头行识别：找"明明在表体里、其实是表头"的那一行。

人读时的判据（074/081/084 都是这么看出来的）：
  1. 它不在第一行（第一行就是表头的情况由列名负责）；
  2. 这一行每格都是**短词**（无数字、不超 24 字），至少 2 格有字；
  3. 这一行**下面**至少有 2 行、在同一列位置出现数字 —— 说明它是"数据的起跑线"；
  4. 它不是整行只有一格的段标题行。

只回答"是不是、在第几行、内容是什么"，不擅自改数据。接线由 pipe 决定。
"""


def _has_digit(s):
    return any(ch.isdigit() for ch in str(s))


def _clean(r):
    return [str(x).strip() for x in (r or [])]


def header_row(sec, strict=False, start=1, need_digit=True):
    """strict=True 时候选行必须覆盖全部列（表头总是横跨整表，块标签不会）。
    start=0 允许认第一行是表头（081 这种"表头就在最上面、被当成了数据行"）。
    need_digit=False 用于纯文字表（081 全表无数字），改为只要求下方还有非空行。"""
    rows = sec.get("rows") or []
    if len(rows) < 3:
        return None
    width = max(len(r) for r in rows)
    for i in range(start, len(rows)):
        r = _clean(rows[i])
        filled = [k for k, v in enumerate(r) if v]
        if len(filled) < 2:
            continue                      # 整行一格 = 段标题/分组行
        if strict and len(filled) != width:
            continue
        if any(_has_digit(r[k]) or len(r[k]) > 24 for k in filled):
            continue                      # 带数字或长句 = 数据/正文
        # 紧邻下一行必须能看出是"数据"：一般是数字；纯文字表只要求非空
        below = rows[i + 1:]
        if len(below) < 2:
            continue
        nxt = _clean(below[0])
        if need_digit:
            if not any(k < len(nxt) and _has_digit(nxt[k]) for k in filled):
                continue
            hit = 0
            for r2 in below:
                r2 = _clean(r2)
                if any(k < len(r2) and _has_digit(r2[k]) for k in filled):
                    hit += 1
            if hit < 2:
                continue
        else:
            if not any(nxt):
                continue
        # 该行与现有列名的重合度：低才说明现有列名是错的、这行才是表头
        names = []
        for c in sec.get("columns") or []:
            p = (c.get("path") or []) if isinstance(c, dict) else []
            names.append(str(p[-1] if p else "").strip().lower())
        same = sum(1 for k in filled if names and k < len(names) and names[k] and names[k] in r[k].lower())
        if same >= max(2, len(filled) // 2):
            continue                      # 现有列名已经就是这行 → 只是重复，不用改
        if not need_digit and same > 0:
            continue                      # 纯文字表只在完全对不上时才认，免得误伤
        return {"row": i, "cells": r, "filled": len(filled)}
    return None


def fix(sec):
    """受控接线：只有现有列名本身不可信（有空名 / 以冒号结尾的块标签）才动手。

    返回 {"row": i, "names": [...]} 或 None。调用方负责真正改数据。
    """
    cols = sec.get("columns") or []
    texts = []
    for c in cols:
        p = (c.get("path") or []) if isinstance(c, dict) else []
        texts.append(str(p[-1] if p else "").strip())
    bad = sum(1 for t in texts if (not t) or t.endswith(":"))
    if bad == 0:
        return None
    # 先按惯例从第 2 行起找；找不到再允许第一行本身是表头（081）。
    # 第一行必须严格横跨全表、且下方有数据，否则不动。
    h = header_row(sec, strict=True) or header_row(sec, strict=True, start=0, need_digit=False)
    if not h:
        return None
    names = [c for c in h["cells"]]
    return {"row": h["row"], "names": names}
