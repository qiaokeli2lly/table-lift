# -*- coding: utf-8 -*-
"""跨表碎片合并：只处理能由文字直接判定的两种情形。

情形 A：大表自带表头，另有一小块只是把同一批表头又切了一遍 → 丢小块。
情形 B：大表没有表头带，而小块正是它的表头 → 把小块的行接到大表上方。

第三种（一行被切断成两半）需要判断内容是否续行，规则判不准，不做。

约束：只在同一文件的候选表之间做；小块最多 3 行；只比文字，不看文件名与页码。
"""
from .grid import Cell, Grid, norm

MAX_HEAD_ROWS = 3
MIN_BODY_ROWS = 5


def _row_sig(g, r):
    occ = g.occupancy()
    out = []
    for c in range(g.col_count):
        cell = occ.get((r, c))
        if cell is None or cell.row != r:
            continue
        t = (cell.text or "").strip()
        if t:
            out.append(norm(t))
    return tuple(out)


def _texts(g, rows):
    out = set()
    for r in rows:
        out |= set(_row_sig(g, r))
    return out


def _stack(top, bottom):
    """把 top 的行放到 bottom 上方，行坐标整体下移。"""
    cells = [Cell(c.text, c.row, c.col, c.rowspan, c.colspan) for c in top.cells]
    off = top.row_count
    for c in bottom.cells:
        cells.append(Cell(c.text, c.row + off, c.col, c.rowspan, c.colspan))
    g = Grid(cells=cells, caption=bottom.caption or top.caption,
             page=bottom.page or top.page, source=bottom.source or top.source,
             rows_hint=top.row_count + bottom.row_count,
             cols_hint=max(top.col_count, bottom.col_count))
    g._area = max(getattr(top, "_area", 0), getattr(bottom, "_area", 0))
    return g


def _header_only(g):
    """小块是否只有表头：行少、最多一个数字格（年份不算数字）、至少两格文字。"""
    import re
    from .flat import flatten, parse_num
    if g.row_count > MAX_HEAD_ROWS:
        return False
    rows, _ = flatten(g)
    texts = [t for r in rows for t in r.cells.values() if t]
    if len(texts) < 2:
        return False
    nums = 0
    for t in texts:
        if parse_num(t) is None:
            continue
        if re.fullmatch(r"(19|20)\d{2}", str(t).strip()):
            continue
        nums += 1
    return nums <= 1


def absorb(grids):
    """返回新的表列表：表头碎片被去掉，或补到没有表头的大表上。"""
    if not grids or len(grids) < 2:
        return grids
    bigs = [g for g in grids if g.row_count >= MIN_BODY_ROWS]
    if not bigs:
        return grids

    dropped = {}        # id(小表) -> True
    replaced = {}       # id(大表) -> 新表
    for s in grids:
        if s in bigs or not _header_only(s):
            continue
        st = _texts(s, range(s.row_count))
        if not st:
            continue
        for g in sorted(bigs, key=lambda x: -x.row_count):
            if id(g) in dropped or abs(g.col_count - s.col_count) > 1:
                continue
            head = _texts(g, range(min(MAX_HEAD_ROWS + 1, g.row_count)))
            hit = len(st & head) / max(1, len(st))
            if hit >= 0.8:
                dropped[id(s)] = True
                break
            bare = len(_texts(g, range(min(2, g.row_count)))) == 0
            if hit <= 0.2 and bare:
                replaced[id(g)] = _stack(s, replaced.get(id(g), g))
                dropped[id(s)] = True
                break

    out = []
    for g in grids:
        if id(g) in dropped:
            continue
        out.append(replaced.get(id(g), g))
    return out
