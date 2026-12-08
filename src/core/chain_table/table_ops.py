# -*- coding: utf-8 -*-
"""表格对象公共访问层。

收拢两类可复用的“表格形状”操作：
1. 取当前文件的 Grid 列表（缓存优先）；
2. 对象 × 指标表的表头/行/列定位。

单表解析、答案语义仍留在各模块，避免把不同表型硬合并。
"""
import re

DEFAULT_METRIC_PATTERN = re.compile(
    r"(Data\d|Precision|Recall|F1|Accuracy|Score)", re.I)


def grids_for(item):
    """返回 item 对应文件的 Grid 列表；缓存优先，缺失时重建。"""
    from . import pipe_cache
    from .pipeline_v2 import ensure_grids

    gs = pipe_cache.load(item.get("file") or "")[0]
    return gs or ensure_grids(item.get("file") or "")[0]


def _match_key(value):
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def metric_columns(grid, pattern=None, header_row=0):
    """返回 {列号: 指标表头}；只认表头行里匹配 pattern 的列。

    默认 pattern 与 heatmapq 原实现一致（Data1/Precision/Recall/F1/Accuracy/Score）。
    """
    pat = pattern or DEFAULT_METRIC_PATTERN
    if isinstance(pat, str):
        pat = re.compile(pat, re.I)
    occ = grid.occupancy()
    out = {}
    for c in range(grid.col_count):
        text = (grid.text_at(occ, header_row, c) or "").strip()
        if text and pat.search(text):
            out[c] = text
    return out


def pick_metric_grid(grids, pattern=None, min_columns=3):
    """从多张表里选指标列最多的一张；不足 min_columns 返回 None。"""
    best, best_n = None, -1
    for grid in grids or []:
        n = len(metric_columns(grid, pattern))
        if n > best_n:
            best, best_n = grid, n
    return best if best_n >= min_columns else None


def find_row_by_label(grid, label, header_rows=1):
    """按首列/标签列找行；先精确、再包含。"""
    occ = grid.occupancy()
    target = _match_key(label)
    for r in range(header_rows, grid.row_count):
        value = _match_key(grid.label_text(occ, r))
        if value == target or target in value:
            return r
    return None


def find_col_by_header(headers, name):
    """在 {列号: 表头} 里找列；先精确、再双向包含。"""
    target = _match_key(name)
    for c, header in headers.items():
        if _match_key(header) == target:
            return c
    for c, header in headers.items():
        key = _match_key(header)
        if target in key or key in target:
            return c
    return None

