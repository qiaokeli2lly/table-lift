# -*- coding: utf-8 -*-
"""取表结果的挂载层：把离线产物（结构互检 / 表级语义 / 表头提案）挂到 Grid 上。

分工已经拆开，这里不再承担入口职责：
  取表入口   → intake.ensure_grids
  HTML 读法  → readers/html_vl
  评分择优   → rank
本模块只做「Grid 拿到之后」的事，不解析、不做路由决策。
"""
import json
import os

# re-export：旧调用点（bands 等）仍然从这里拿
from .readers.html_vl import CACHE, grids_from_html, quality, tables_of  # noqa: F401
from . import rank


def _merge(grids):
    """同一文件的候选表先做碎片合并（表头单独成块 / 表头重复切块）。"""
    try:
        from .fragments import absorb
    except Exception:
        return grids
    try:
        return absorb(grids)
    except Exception:
        return grids


def _attach_struct(fname, grids):
    """挂离线结构互检结论（cache/{文件}.struct_check.json），只用于写 notes。"""
    fp = os.path.join(CACHE, f"{fname}.struct_check.json")
    if not os.path.exists(fp) or not grids:
        return
    try:
        d = json.load(open(fp, encoding="utf-8"))
    except Exception:
        return
    gi = int(d.get("grid") or 0)
    if 0 <= gi < len(grids):
        grids[gi].struct_check = {"status": d.get("status") or "unknown",
                                  "diffs": d.get("diffs") or []}


def _attach_table_sem(fname, grids):
    """把离线表级语义挂到 grid 上（cache/{文件}.sem.json）。缓存没有就什么都不做。"""
    if not grids:
        return grids
    try:
        from . import table_sem
        d = table_sem.load(fname)
    except Exception:
        return grids
    if not d:
        return grids
    gi = int(d.get("grid") or 0)
    if 0 <= gi < len(grids):
        grids[gi].sem = d
    return grids


def _attach_header_trees(fname, grids):
    """把离线生成的表头提案挂到 grid 上（cache/{文件}.header.json）。"""
    _attach_struct(fname, grids)
    grids = _attach_table_sem(fname, grids)
    fp = os.path.join(CACHE, f"{fname}.header.json")
    if not os.path.exists(fp) or not grids:
        return grids
    try:
        d = json.load(open(fp, encoding="utf-8"))
    except Exception:
        return grids
    gi = int(d.get("grid") or 0)
    if not (0 <= gi < len(grids)):
        return grids
    cols = {}
    for k, v in (d.get("cols") or {}).items():
        try:
            cols[int(k)] = str(v or "")
        except (TypeError, ValueError):
            continue
    if not cols or not any(v.strip() for v in cols.values()):
        return grids
    grids[gi].header_tree = {"status": d.get("status") or "llm",
                             "rows": int(d.get("rows") or 1),
                             "cols": cols}
    return grids


def _struct_score(gs):
    """结构可用性打分。实现已收拢到 rank.score，这里保留函数名给旧调用点。"""
    return rank.score(gs)


def pick_table(grids, field, prefer=None):
    """按字段与'首列 + 表头'的重合度选表，不依赖表名。"""
    from .matching import overlap
    if not grids:
        return None
    if len(grids) == 1:
        return grids[0]
    if prefer is not None and prefer in grids:
        base = prefer
    else:
        base = grids[0]
    best, best_s = base, -1.0
    for g in grids:
        occ = g.occupancy()
        lab = " ".join(g.text_at(occ, r, 0) for r in range(min(g.row_count, 40)))
        s = overlap(field, lab)
        if s > best_s:
            best, best_s = g, s
    return best
