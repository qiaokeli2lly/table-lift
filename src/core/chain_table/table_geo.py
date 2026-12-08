# -*- coding: utf-8 -*-
"""通用表区/表头/行标签工具。

这里只做几何与语义定位，不写死任何表名、行号或答案。结构题仍从 Grid 的
真实 row/col/rowspan/colspan 生成；表型模块应通过这些函数找表头、找列、找行。
"""
import re

from .grid import Cell
from .grid_sem import (normalize_text, normalize_header_text, parse_value,
                       span_from_grid, visible_columns)


_FOOTER_RE = re.compile(
    r"(打印日期|打印时间|页码|第\s*\d+\s*页|page\s*\d+|单位\s*[:：]|注\s*[:：])",
    re.I)


def _anchors(grid, occ, r):
    out = []
    for c in grid.cells:
        if c.row != r or c.col >= grid.col_count:
            continue
        if (c.text or "").strip():
            out.append(c)
    return sorted(out, key=lambda x: x.col)


def _numish(text):
    return parse_value(text).kind in (
        "number", "percent", "money", "range", "range_list", "compare", "date")


def _title_row(grid, anchors, r):
    if not anchors:
        return False
    if r in grid.caption_rows():
        return True
    if len(anchors) == 1:
        c = anchors[0]
        return int(c.colspan or 1) >= max(2, int(grid.col_count * 0.6)) \
            and len((c.text or "").strip()) >= 6
    return False


def header_region(grid):
    """定位表头区：返回 header_rows / header_end / data_start。

    判据：
    - 先跳过跨大半张表的标题行；
    - 再找第一条“有行标签 + 至少两个数值”的数据行；
    - 找不到时退回 Grid.guess_header_rows()，不按表名分支。
    """
    nrow, ncol = grid.row_count, grid.col_count
    if not grid.cells or nrow <= 0 or ncol <= 0:
        return {"header_rows": 0, "header_start": 0, "header_end": 0,
                "data_start": 0, "title_end": 0, "reason": "empty"}

    occ = grid.occupancy()
    title_end = 0
    for r in range(min(6, nrow)):
        anchors = _anchors(grid, occ, r)
        if not anchors:
            if r == 0:
                title_end = 1
            continue
        if _title_row(grid, anchors, r):
            title_end = r + 1
            continue
        break

    data_start = None
    for r in range(title_end, min(nrow, title_end + 10)):
        anchors = _anchors(grid, occ, r)
        if len(anchors) < 2:
            continue
        nums = sum(1 for c in anchors if _numish(c.text))
        first = min(anchors, key=lambda x: x.col)
        first_num = _numish(first.text)
        has_label = (not first_num) and len(normalize_text(first.text)) >= 1
        if nums >= 2 and has_label:
            data_start = r
            break
        # 多层表头的最后一行有时整行都是短词/年份，给一个保守兜底：
        if nums >= max(2, int(len(anchors) * 0.6)) and r > title_end:
            data_start = r
            break

    if data_start is None:
        data_start = min(nrow, title_end + max(1, grid.guess_header_rows()))
        reason = "guess_header_rows"
    else:
        reason = "first_data_row"
    data_start = max(1, data_start)
    return {"header_rows": data_start, "header_start": 0,
            "header_end": data_start, "data_start": data_start,
            "title_end": title_end, "reason": reason}


def _shift_cells(cells, drow=0, dcol=0):
    return [Cell(c.text, c.row - drow, c.col - dcol,
                 c.rowspan, c.colspan) for c in cells]


def structure_slice(grid, header_rows=None, max_rows=None, first_col_only=False,
                    project_cols=None, include_caption=False,
                    normalize_spans=True):
    """从真实 Grid 投影结构，不手写 Cell。

    - header_rows：保留表头行；None 时由 header_region 推。
    - max_rows：只保留前 N 行（与 header_rows 取更小值）。
    - first_col_only：表头全保留 + 数据区只保留第 0 列（“前两行+第一列”）。
    - project_cols：只保留这些列（表头仍可跨列覆盖）。
    - include_caption：把 Grid.caption 作为标题行加入（Grid 没把它放进 cells 时）。
    """
    if not grid.cells:
        return {"row_count": 0, "col_count": 0, "cells": []}
    if header_rows is None:
        header_rows = header_region(grid)["header_rows"]
    header_rows = max(1, int(header_rows))
    limit = grid.row_count
    if max_rows is not None:
        limit = min(limit, max(1, int(max_rows)))

    g = grid
    if normalize_spans:
        g, _ = span_from_grid(grid)

    cells = [c for c in g.cells if (c.text or "").strip()]
    if include_caption:
        cap = normalize_text(g.caption)
        if cap and not any(normalize_text(c.text) == cap and c.row == 0 for c in cells):
            cells = [Cell(cap, c.row + 1, c.col, c.rowspan, c.colspan) for c in cells]
            cells.insert(0, Cell(cap, 0, 0, 1, max(1, g.col_count)))
            limit += 1

    keep_cols = set(project_cols) if project_cols is not None else None
    out = []
    for c in cells:
        if c.row >= limit:
            continue
        if first_col_only and c.row >= header_rows and c.col != 0:
            continue
        if keep_cols is not None and c.col not in keep_cols:
            # 表头里跨到保留列的组名保留，但下面会 clamp colspan
            if not (c.row < header_rows and any(
                    cc in keep_cols for cc in range(c.col, c.right + 1))):
                continue
        rs = max(1, int(c.rowspan or 1))
        cs = max(1, int(c.colspan or 1))
        rs = max(1, min(rs, limit - c.row))
        if keep_cols is not None:
            end = c.col + cs
            keep = [cc for cc in range(c.col, end) if cc in keep_cols]
            if not keep and c.row >= header_rows:
                continue
            if keep:
                cs = max(keep) - c.col + 1
        out.append({"text": (c.text or "").strip(), "row": int(c.row),
                    "col": int(c.col), "rowspan": rs, "colspan": cs})

    if not out:
        return {"row_count": 0, "col_count": 0, "cells": []}
    min_r = min(d["row"] for d in out)
    min_c = min(d["col"] for d in out)
    if min_r or min_c:
        for d in out:
            d["row"] -= min_r
            d["col"] -= min_c
    rows = max(d["row"] + d["rowspan"] for d in out)
    cols = max(d["col"] + d["colspan"] for d in out)
    out.sort(key=lambda d: (d["row"], d["col"]))
    return {"row_count": rows, "col_count": cols, "cells": out}


def select_table(grids, hint=""):
    """多表页按标题/前几行文字重合度选表；不按文件名/精确表名分支。"""
    hs = normalize_text(hint).lower()
    best, best_score = None, -1.0
    for i, g in enumerate(grids or []):
        text = normalize_text(" ".join(
            [g.caption or ""] +
            [(c.text or "") for c in g.cells if c.row < 3]))
        low = text.lower()
        score = 0.0
        if hs and hs in low:
            score += 10.0
        # 字符重合 + 词重合，避免只认完整标题
        if hs:
            chars = [ch for ch in set(hs) if ch.strip()]
            score += sum(1 for ch in chars if ch in low) / max(1, len(chars))
            for tok in re.split(r"[\s,，。:：;；()（）]+", hs):
                if len(tok) >= 2 and tok in low:
                    score += 1.5
        score += min(len(g.cells), 200) / 1000.0
        if score > best_score:
            best, best_score = g, score
    return best


def table_bounds(grid):
    """主表边界：去掉尾部页脚行/页脚列，返回 row/col 范围。"""
    nrow, ncol = grid.row_count, grid.col_count
    if not nrow or not ncol:
        return {"row_start": 0, "row_end": 0, "col_start": 0, "col_end": 0,
                "footer_rows": [], "footer_cols": [], "header_rows": 0}
    occ = grid.occupancy()
    footer_rows = []
    for r in range(nrow):
        vals = [(c.text or "").strip() for c in _anchors(grid, occ, r)]
        if vals and all(_FOOTER_RE.search(v) for v in vals):
            footer_rows.append(r)
    footer_cols = []
    for c in range(ncol):
        vals = [(grid.text_at(occ, r, c) or "").strip()
                for r in range(nrow) if (grid.text_at(occ, r, c) or "").strip()]
        if vals and all(_FOOTER_RE.search(v) for v in vals):
            footer_cols.append(c)
    row_end = nrow - 1
    while row_end in footer_rows and row_end > 0:
        row_end -= 1
    col_end = ncol - 1
    while col_end in footer_cols and col_end > 0:
        col_end -= 1
    hr = header_region(grid)
    return {"row_start": 0, "row_end": row_end,
            "col_start": 0, "col_end": col_end,
            "footer_rows": footer_rows, "footer_cols": footer_cols,
            "header_rows": hr["header_rows"]}


def header_edges(grid, header_rows=None):
    """多行表头合并后取最左/最右叶子表头文字。"""
    hr = header_region(grid)
    rows = hr["header_rows"] if header_rows is None else max(1, int(header_rows))
    occ = grid.occupancy()
    left = right = ""
    for r in range(min(rows, grid.row_count)):
        for c in _anchors(grid, occ, r):
            t = normalize_header_text(c.text)
            if not t or _FOOTER_RE.search(t):
                continue
            if not left:
                left = t
            right = t
    # 用最深一行覆盖：最右列优先取该列的表头路径
    if grid.col_count:
        for c in range(grid.col_count - 1, -1, -1):
            vals = []
            for r in range(min(rows, grid.row_count)):
                v = normalize_header_text(grid.text_at(occ, r, c))
                if v and v not in vals:
                    vals.append(v)
            if vals:
                right = " / ".join(vals)
                break
    return {"left": left, "right": right, "header_rows": rows}


def find_row(grid, labels, cols=(0, 1, 2), header_rows=None, exact=False):
    """按行标签文字找行；labels 可以是字符串或列表。"""
    if isinstance(labels, str):
        labels = [labels]
    want = [normalize_text(x).lower() for x in labels if normalize_text(x)]
    if not want:
        return None
    hr = header_region(grid)["header_rows"] if header_rows is None else int(header_rows)
    occ = grid.occupancy()
    for r in range(max(0, hr), grid.row_count):
        for c in cols:
            if c >= grid.col_count:
                continue
            t = normalize_text(grid.text_at(occ, r, c)).lower()
            if not t:
                continue
            if exact:
                hit = any(t == w for w in want)
            else:
                # 短行号（"1." / "2."）不能靠子串互相命中，否则会跳过章节标题。
                hit = any((len(t) >= 3 and t in w) or (len(w) >= 3 and w in t)
                          for w in want)
            if hit:
                return r
    return None


def find_col(grid, labels, header_rows=None, exact=False):
    """按表头文字找列；返回列号。"""
    cols = find_cols(grid, labels, header_rows=header_rows, exact=exact)
    return cols[0] if cols else None


def find_cols(grid, labels, header_rows=None, exact=False):
    """按表头文字找所有匹配列，按从左到右返回。"""
    if isinstance(labels, str):
        labels = [labels]
    want = [normalize_text(x).lower() for x in labels if normalize_text(x)]
    if not want:
        return []
    hr = header_region(grid)["header_rows"] if header_rows is None else int(header_rows)
    occ = grid.occupancy()
    hits = []
    for r in range(min(hr, grid.row_count)):
        for c in range(grid.col_count):
            t = normalize_text(grid.text_at(occ, r, c)).lower()
            if not t:
                continue
            if any((t == w if exact else (w in t or t in w)) for w in want):
                if c not in hits:
                    hits.append(c)
    return sorted(hits)


def header_segments(grid, header_rows=None):
    """按表头重复模式切左右并排子表，返回 [(col_start,col_end)]。

    只看表头文字签名；例如 `Nr|Gaminys|Srautas|Nr|Gaminys|Srautas`
    会在第 3 列切成两个 3 列段。没有重复模式时返回整表一段。
    """
    ncol = grid.col_count
    if ncol <= 1:
        return [(0, max(0, ncol - 1))] if ncol else []
    hr = header_region(grid)["header_rows"] if header_rows is None else max(1, int(header_rows))
    occ = grid.occupancy()
    sig = []
    for c in range(ncol):
        vals = []
        for r in range(min(hr, grid.row_count)):
            v = normalize_header_text(grid.text_at(occ, r, c))
            if v and v not in vals:
                vals.append(v)
        sig.append(" / ".join(vals).lower())
    nonempty = [i for i, s in enumerate(sig) if s]
    if len(nonempty) < 4:
        return [(0, ncol - 1)]
    # 尝试周期 p：至少 2 段，且重复段表头签名覆盖率 >= 60%
    for p in range(2, ncol // 2 + 1):
        pairs = [(i, i + p) for i in range(ncol - p) if sig[i] and sig[i + p]]
        if len(pairs) < max(2, p):
            continue
        same = sum(1 for i, j in pairs if sig[i] == sig[j])
        if same / len(pairs) >= 0.6:
            return [(i, min(ncol - 1, i + p - 1))
                    for i in range(0, ncol, p)]
    return [(0, ncol - 1)]



def label_value(grid, labels, direction="right", numeric=False, header_rows=None):
    """标签→右/下第一个非空值；返回 (text, row, col) 或 None。"""
    if isinstance(labels, str):
        labels = [labels]
    want = [normalize_text(x).lower() for x in labels if normalize_text(x)]
    if not want:
        return None
    hr = header_region(grid)["header_rows"] if header_rows is None else int(header_rows)
    occ = grid.occupancy()
    for r in range(grid.row_count):
        for c in range(grid.col_count):
            t = normalize_text(grid.text_at(occ, r, c)).lower()
            if not t or not any(w in t or t in w for w in want):
                continue
            candidates = []
            if direction in ("right", "both"):
                candidates += [(r, cc) for cc in range(c + 1, grid.col_count)]
            if direction in ("down", "both"):
                candidates += [(rr, c) for rr in range(r + 1, grid.row_count)]
            for rr, cc in candidates:
                v = normalize_text(grid.text_at(occ, rr, cc))
                if not v:
                    continue
                if numeric and not _numish(v):
                    continue
                return v, rr, cc
    return None


def first_text(grid, row=None):
    """阅读顺序第一个非空单元格文本；row 给定时只扫该行。"""
    occ = grid.occupancy()
    rows = [int(row)] if row is not None else range(grid.row_count)
    for r in rows:
        for c in range(grid.col_count):
            v = normalize_text(grid.text_at(occ, r, c))
            if v:
                return v
    return ""


def label_column(grid, header_rows=None):
    """数据区里最像“行标签”的非空列；不按固定列号。

    评分：文本单元格数 - 数值单元格数×0.5；同分取更左列。
    """
    hr = header_region(grid)["header_rows"] if header_rows is None else int(header_rows)
    occ = grid.occupancy()
    best = (None, -1.0)
    for c in range(grid.col_count):
        text_n = num_n = 0
        for r in range(hr, grid.row_count):
            v = normalize_text(grid.text_at(occ, r, c))
            if not v:
                continue
            if _numish(v):
                num_n += 1
            else:
                text_n += 1
        score = text_n - num_n * 0.5
        if text_n and score > best[1]:
            best = (c, score)
    return best[0]


def value_column(grid, label_col=None, header_rows=None):
    """找标签列右侧最像“值列”的列：非空最多，数值优先。"""
    hr = header_region(grid)["header_rows"] if header_rows is None else int(header_rows)
    occ = grid.occupancy()
    start = (int(label_col) + 1) if label_col is not None else 0
    best = (None, -1.0)
    for c in range(start, grid.col_count):
        nonempty = num = 0
        for r in range(hr, grid.row_count):
            v = normalize_text(grid.text_at(occ, r, c))
            if v:
                nonempty += 1
                if _numish(v):
                    num += 1
        score = nonempty + num * 0.2
        if nonempty and score > best[1]:
            best = (c, score)
    return best[0]


def section_data_row(grid, section_label, header_rows=None):
    """找“章节标题”后的第一条数据行；跳过表头/空行。"""
    # 章节标题可能出现在表中间（左右并排表），所以扫所有列。
    r0 = find_row(grid, [section_label], cols=tuple(range(grid.col_count)),
                  header_rows=0)
    if r0 is None:
        return None
    occ = grid.occupancy()
    for r in range(r0 + 1, grid.row_count):
        anchors = _anchors(grid, occ, r)
        if len(anchors) < 2:
            continue
        nums = sum(1 for c in anchors if _numish(c.text))
        if nums >= 1:
            return r
    return None
