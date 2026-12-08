# -*- coding: utf-8 -*-
"""离线读数链（chain_layout.pipe）的 pipe.json → Grid 适配器。

这是一层防腐层（anti-corruption layer）：
pipe 的 sections 是「逻辑表」（二维数组 + 列路径），
求解链的 Grid 是「几何表」（cells + rowspan/colspan）。
本模块只做单向转换，不改任何一方的既有约定。

两条硬限制，写在这里当契约：
1. sections 没有合并格信息，转出的 Grid 全部 rowspan=colspan=1。
   所以结构题（structure）不能走这条路，必须留在 Grid 原路。
2. columns / paths 与 rows 宽度对不上的 section 一律跳过并记账，绝不猜。
"""
import glob
import io
import json
import os
import functools

from .grid import Cell, Grid
from ..shared.paths import PROJ

READ_DIR = os.path.join(PROJ, "cache", "read")


def _quality(fp):
    """同一页的多个读数版本，按“非空列名数量/宽度”打分，选表头最完整的一份。"""
    try:
        d = json.load(io.open(fp, encoding="utf-8"))
    except Exception:
        return -1
    score = 0.0
    for s in d.get("sections") or []:
        if not isinstance(s, dict):
            continue
        rows = [r for r in (s.get("rows") or []) if isinstance(r, list)]
        if not rows:
            continue
        width = max(len(r) for r in rows)
        cols = []
        for c in s.get("columns") or []:
            p = c.get("path") if isinstance(c, dict) else [c]
            name = " / ".join(str(x).strip() for x in (p or []) if str(x).strip())
            if name:
                cols.append(name)
        score += len(cols) - 0.25 * max(0, width - len(cols))
    return score


def _page_key(fp):
    b = os.path.basename(fp)
    for suf in (".pre.pipe.json", ".pipe.json", ".raw.json"):
        if b.endswith(suf):
            return b[:-len(suf)]
    return b


def pipe_paths(fname):
    """文件 → pipe.json 路径列表。006.pdf 可能是 006.p1 / 006.p2 多页。

    同一页可能有 .pipe / .pre.pipe / .raw 三种读数版本；按表头完整度选最好的一份，
    避免 pipe 阶段把列名写成空串（058 的典型）时丢掉模型列。
    """
    stem = os.path.splitext(str(fname or ""))[0]
    groups = {}
    for p in glob.glob(os.path.join(READ_DIR, stem + "*.json")):
        b = os.path.basename(p)
        if ".outline." in b or b.endswith(".raw.raw.json"):
            continue
        if not (b.endswith(".pipe.json") or b.endswith(".pre.pipe.json") or b.endswith(".raw.json")):
            continue
        groups.setdefault(_page_key(p), []).append(p)
    out = []
    for key in sorted(groups):
        cands = groups[key]
        cands.sort(key=lambda p: (-_quality(p), 0 if p.endswith(".pipe.json") else 1))
        out.append(cands[0])
    return out



def _align(paths, width):
    """把列路径对齐到 rows 的宽度；返回 (paths, 是否可用)。

    read 链的不同阶段对“标签列/尾部空列”是否计入 paths 并不一致：
      058 的 pipe 是 6 列，但 columns 只有 4 个模型列（缺标签列和尾部空列）；
      006 的 pre 是 3 列，但 columns 只有 2 个（缺标签列）。
    这里按宽度补齐标签列/尾部空列，不做任何列名猜测。
    """
    if not isinstance(paths, list) or not paths:
        return [], False
    paths = [str(p or "").strip() for p in paths]
    if len(paths) == width:
        return paths, True
    if len(paths) == width - 1:
        return [""] + paths, True
    if len(paths) == width - 2:
        return [""] + paths + [""], True
    return [], False


def _cols_of(sec):
    """取列路径。返回 (paths, came_from_paths)。

    同时评估 `paths` 与 `columns[].path` 两个来源：按“非空列名数量”选更完整的一份。
    pipe 阶段有时会把 `paths` 写成大量空串（058 就是典型），此时回退 columns。
    """
    width = max((len(r) for r in (sec.get("rows") or []) if isinstance(r, list)), default=0)
    cands = []
    raw_paths = sec.get("paths")
    if isinstance(raw_paths, list) and raw_paths:
        p, ok = _align(raw_paths, width)
        if ok:
            cands.append((sum(1 for x in p if x), p, True))
    ps = []
    for c in sec.get("columns") or []:
        p = c.get("path") if isinstance(c, dict) else [c]
        ps.append(" / ".join(str(x).strip() for x in (p or []) if str(x).strip()))
    p2, ok2 = _align(ps, width)
    if ok2:
        cands.append((sum(1 for x in p2 if x), p2, False))
    if not cands:
        return [], False
    cands.sort(key=lambda z: (-z[0], not z[2]))
    return cands[0][1], cands[0][2]



def sections_to_grids(sections, source=""):
    """一个 pipe.json 的 sections → ([Grid], [跳过原因])。"""
    out = []
    skipped = []
    for i, s in enumerate(sections or []):
        if not isinstance(s, dict):
            continue
        sec_type = str(s.get("type") or "")
        if sec_type not in ("matrix", "kv", ""):
            skipped.append((i, "type=" + sec_type))
            continue
        rows = [r for r in (s.get("rows") or []) if isinstance(r, list)]
        if not rows:
            skipped.append((i, "no_rows"))
            continue
        width = max(len(r) for r in rows)
        if width < 2:
            skipped.append((i, "width=%d" % width))
            continue

        paths, from_paths = _cols_of(s)
        if from_paths and len(paths) == width - 1:
            paths = [""] + paths          # 补回标签列
        if paths and len(paths) != width:
            skipped.append((i, "paths=%d vs width=%d" % (len(paths), width)))
            continue

        cells = []
        label = str(s.get("label") or "").strip()
        if paths:
            for c, name in enumerate(paths):
                if name:
                    cells.append(Cell(text=name, row=0, col=c))
        # 行头列名：sections 的 label 是首列表头（如 031 的 Agremiação、
        # 051 的项号）。paths 常不含首列，补成 (0,0) 的表头格，
        # 否则“最左侧表头/列数/结构题”都会把首列当数据。
        if label and not any(c.row == 0 and c.col == 0 for c in cells):
            cells.append(Cell(text=label, row=0, col=0))
        he = 1 if (paths or label) else 0
        for r, row in enumerate(rows):
            for c in range(len(row)):
                t = str(row[c] if row[c] is not None else "")
                if t.strip():
                    cells.append(Cell(text=t, row=r + he, col=c))
        gg = Grid(cells=cells,
                  caption=str(s.get("caption") or ""),
                  source=source or "",
                  rows_hint=len(rows) + he,
                  cols_hint=max(width, len(paths) if paths else width))
        gg.label = label
        out.append(gg)
    return out, skipped


@functools.lru_cache(maxsize=256)
def load(fname):
    """文件 → (grids, info)。没有缓存就返回空，不报错。"""
    info = {"file": fname, "route": None, "from": "pipe_cache", "skipped": []}
    fps = pipe_paths(fname)
    if not fps:
        return [], {**info, "route": "pipe_missing"}

    grids = []
    for fp in fps:
        try:
            d = json.load(io.open(fp, encoding="utf-8"))
        except Exception as e:
            info["skipped"].append((os.path.basename(fp), "json:" + str(e)[:40]))
            continue
        gs, sk = sections_to_grids(d.get("sections") or [], source=fname)
        grids.extend(gs)
        for i, why in sk:
            info["skipped"].append((os.path.basename(fp), i, why))

    info["route"] = "pipe_cache" if grids else "pipe_empty"
    info["sections_ok"] = len(grids)
    info["skipped"] = info["skipped"][:10]
    return grids, info
