# -*- coding: utf-8 -*-
"""多日日程表公共适配器。

只处理“Day N”标注的日程块：按 caption 收集每日 Grid、按时间区间定位行、
在一日内按文本找行/找天、算行时长。题目语义（主题、任务、成果标签）仍留在
调用模块，避免把某一份日程的问答逻辑写进公共层。

时间解析复用 `axis.times/interval`，不另造一套时间正则。
"""
import re

from .axis import interval as _parse_interval, times as _parse_times

DAY_CAPTION = re.compile(r"Day\s*(\d+)", re.I)


def _as_pattern(pattern):
    return re.compile(pattern, re.I) if isinstance(pattern, str) else pattern


def day_grids(grids, pattern=DAY_CAPTION, min_rows=1):
    """按 caption 收集 Day 表，按天号升序、同一天只取第一张。

    返回 {caption: grid}；caption 保留原样（例如 "Day 1"）。
    pattern 必须有一个天号捕获组。
    """
    pat = _as_pattern(pattern)
    by_day = {}
    for grid in grids or []:
        caption = (grid.caption or "").strip()
        m = pat.fullmatch(caption)
        if not m or grid.row_count < min_rows:
            continue
        try:
            day = int(m.group(1))
        except (IndexError, TypeError, ValueError):
            continue
        by_day.setdefault(day, (caption, grid))
    return {caption: grid for _, (caption, grid) in sorted(by_day.items())}


def cell_text(grid, row, col=0):
    """取一格文本：去 CR、去首尾空白，保留格内换行。"""
    occ = grid.occupancy()
    return (grid.text_at(occ, row, col) or "").replace("\r", "").strip()


def find_text_row(grid, text, cols=None, start=0):
    """在一行内任意指定列中找包含 text 的第一行；cols 默认整行。"""
    needle = str(text or "")
    if not needle:
        return None
    columns = range(grid.col_count) if cols is None else cols
    occ = grid.occupancy()
    for row in range(start, grid.row_count):
        if any(needle in (grid.text_at(occ, row, col) or "") for col in columns):
            return row
    return None


def find_grid_containing(days, text, col=1):
    """在多日表里找第一张包含 text 的日表，返回其 caption。"""
    needle = str(text or "")
    if not needle:
        return None
    for caption, grid in (days or {}).items():
        blob = " ".join(cell_text(grid, row, col) for row in range(grid.row_count))
        if needle in blob:
            return caption
    return None


def row_interval(grid, row, time_col=0):
    """返回行的 (开始分钟, 结束分钟)。

    优先读同一格里的显式区间（"9:30 | 12:00"）；只有一个开始时间时，
    结束取后续行里第一个更晚的时间标记（日程表末尾的 21:30/22:00 写法）。
    """
    raw = cell_text(grid, row, time_col)
    iv = _parse_interval(raw)
    if iv:
        return iv
    starts = _parse_times(raw)
    if len(starts) != 1:
        return None
    start = starts[0]
    for nxt_row in range(row + 1, grid.row_count):
        nxt = _parse_times(cell_text(grid, nxt_row, time_col))
        if nxt and nxt[0] > start:
            return start, nxt[0]
    return None


def find_row_by_interval(grid, start, end, time_col=0):
    """按时间区间找行；start/end 为分钟数。"""
    for row in range(grid.row_count):
        if row_interval(grid, row, time_col) == (start, end):
            return row
    return None


def find_row_by_time_text(grid, text, time_col=0):
    """从题面/表头文本里取两个时间，按区间找行。"""
    stamps = _parse_times(text)
    if len(stamps) < 2:
        return None
    return find_row_by_interval(grid, stamps[0], stamps[1], time_col)



def row_duration_minutes(grid, row, time_col=0):
    """行时长（分钟）；取不到区间返回 None。"""
    iv = row_interval(grid, row, time_col)
    return iv[1] - iv[0] if iv else None


def days_with(days, needle, row=None, col=1):
    """返回包含 needle 的 caption 列表；row 给定时只查该行，否则查整表。"""
    msg = str(needle or "")
    if not msg:
        return []
    out = []
    for caption, grid in (days or {}).items():
        rows = [row] if isinstance(row, int) else range(grid.row_count)
        if any(msg in cell_text(grid, r, col) for r in rows):
            out.append(caption)
    return out


def days_with_time(days, needle, slot_text, col=1):
    """返回某个时间槽里包含 needle 的 caption 列表。"""
    msg = str(needle or "")
    if not msg:
        return []
    out = []
    for caption, grid in (days or {}).items():
        row = find_row_by_time_text(grid, slot_text)
        if row is not None and msg in cell_text(grid, row, col):
            out.append(caption)
    return out

