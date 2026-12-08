# -*- coding: utf-8 -*-
"""取表结果的统一评分与择优（rank 层）。

评分只回答一个问题：这组 Grid 里，哪一组最可能是一张能用的表。
三条判据全部由代码算，不问模型：
  1. 结构分：有没有表头、列有没有错位、行标签是否唯一、宽度是否合理
  2. 列名可信度：像列名的加分，像数据（金额 / 日期 / 长句）的扣分
  3. 覆盖分：列名被填上的比例

从 resolve._struct_score、pipeline_v2._named_rate、bands._named 三处收拢而来。
本模块只依赖 grid 和 model，不依赖任何 reader，也不做 IO。
"""
import re

from .model import build_model

_MONEY = re.compile(r"[¥$€£]\s*\d|\d{1,3}(,\d{3})+(\.\d+)?")
_DATE = re.compile(r"^\d{4}[-/年]\d{1,2}")
_LONG = 22


def named_rate(model):
    """列名覆盖率：非空列名 / 总列数。"""
    names = [(model.header_of(c) or "").strip() for c in range(model.width)]
    return sum(1 for n in names if n) / max(1, len(names))


def col_trust(model):
    """列名可信度，落在 [-1, 1]。像列名的加分，像数据的扣分。"""
    names = [(model.header_of(c) or "").strip() for c in range(model.width)]
    names = [n for n in names if n]
    if not names:
        return -1.0
    total = 0.0
    for n in names:
        if _MONEY.search(n):
            s = -1.0
        elif _DATE.match(n):
            s = -0.3
        elif n.isdigit():
            s = -0.8
        elif len(n) > _LONG:
            s = -0.4
        elif "\n" in n:
            s = 0.0
        else:
            s = 0.6
        total += s
    return max(-1.0, min(1.0, total / len(names)))


def struct_score_one(grid):
    """单张表的结构分。"""
    try:
        m = build_model(grid)
    except Exception:
        return -9.0
    s = 3.0 if not getattr(m, "no_header", False) else 0.0
    s -= 1.2 * min(3, int(getattr(m, "col_gap", 0) or 0))
    start = max(0, m.he + 1)
    labels = [m.row_label(r) for r in range(start, len(m.rows))]
    labels = [x for x in labels if x]
    uniq = len(set(labels)) / max(1, len(labels)) if labels else 0.0
    s += 2.0 * uniq
    if m.width < 2:
        s -= 3.0
    s += min(1.0, len(m.rows) / 8.0)
    return s


def score(grids):
    """一组 Grid 的综合分：既奖励“有一张好表”，也惩罚“一堆烂表”。"""
    if not grids:
        return -99.0
    one = []
    for g in grids:
        base = struct_score_one(g)
        try:
            m = build_model(g)
            base += 0.8 * col_trust(m) + 0.5 * named_rate(m)
        except Exception:
            pass
        one.append(base)
    return 0.7 * max(one) + 0.3 * (sum(one) / len(one))


def board(cands):
    """候选打分板。cands: [(tag, grids, info)] → 按分数降序的列表。"""
    out = []
    for tag, grids, info in cands:
        out.append({"tag": tag, "score": round(score(grids), 3),
                    "n": len(grids) if grids else 0, "info": info or {}})
    out.sort(key=lambda x: -x["score"])
    return out
