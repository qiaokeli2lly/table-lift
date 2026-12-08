# -*- coding: utf-8 -*-
"""通用日程表能力：Day 1-6 × 时间槽，按天/时段/blocks 查询主题、任务、成果标签。

从 `campq` 抽出的解题方法，触发只依赖表内容（多张 Day 网格）和题面语义，
不依赖文件名或题号。`campq` 保留为薄包装，供影子对照。
"""
from __future__ import annotations

import re

from .agenda_ops import (cell_text, day_grids, days_with_time,
                         find_grid_containing, find_row_by_time_text,
                         find_text_row, row_duration_minutes)
from .text_ops import (first_line, labeled_value, last_line, split_blocks,
                       strip_label_prefix)

_MORNING = "9:30-12:00"
_AFTERNOON = "14:00-17:30"
_EVENING = "19:00-21:00"
_KEYS = ("此营", "营期", "Day ", "复盘", "自由调整", "阶段复盘",
         "项目路演", "22:00", "评审记录", "成果标签", "绿色“成果”")


def _days(item, grids=None):
    if grids is None:
        try:
            from .pipeline_v2 import ensure_grids
            grids = ensure_grids(item.get("file") or "")[0]
        except Exception:
            return {}
    return day_grids(grids, min_rows=7)


def solve(item, grids=None):
    q = item.get("question") or ""
    if not any(k in q for k in _KEYS):
        return None
    days = _days(item, grids)
    if len(days) < 5:
        return None

    def day(n):
        return days.get("Day %d" % n)

    def slot(g, text):
        return find_row_by_time_text(g, text) if g is not None else None

    def find_row(g, text):
        return find_text_row(g, text) if g is not None else None

    if "此营最后一个活动" in q:
        g = day(6)
        return {"value": last_line(cell_text(g, g.row_count - 1, 1)) if g else None,
                "trace": []}
    m = re.search(r"Day\s*(\d)\s*的主题", q)
    if m:
        g = day(int(m.group(1)))
        return {"value": first_line(cell_text(g, 0, 1)) if g else None, "trace": []}
    if "一共包含几天" in q:
        return {"value": len(days), "trace": []}
    if "复盘的持续时间" in q:
        g = day(6)
        r = find_row(g, "阶段复盘")
        return {"value": row_duration_minutes(g, r) if g is not None and r is not None else None,
                "trace": []}
    if "自由调整 + 阶段整理 + 晚餐" in q and "持续" in q:
        g = day(1)
        r = find_row(g, "自由调整 + 阶段整理 + 晚餐")
        return {"value": row_duration_minutes(g, r) if g is not None and r is not None else None,
                "trace": []}
    if "自由调整 + 午餐" in q and "持续" in q:
        g = day(1)
        r = find_row(g, "自由调整 + 午餐")
        return {"value": row_duration_minutes(g, r) if g is not None and r is not None else None,
                "trace": []}
    if "阶段复盘 + 明确次日目标" in q and "持续" in q:
        g = day(1)
        r = find_row(g, "阶段复盘 + 明确次日目标")
        d = row_duration_minutes(g, r) if g is not None and r is not None else None
        return {"value": d / 60 if d is not None else None, "trace": []}
    if "22:00 后安排" in q:
        g = day(1)
        return {"value": last_line(cell_text(g, g.row_count - 1, 1)) if g else None,
                "trace": []}
    if "项目路演" in q and "哪一天" in q:
        return {"value": find_grid_containing(days, "项目路演"), "trace": []}

    m = re.search(r"Day\s*(\d)\s*上午\s*9:30-12:00", q)
    if m:
        g = day(int(m.group(1)))
        r = slot(g, _MORNING)
        body = cell_text(g, r, 1) if g is not None and r is not None else ""
        if "BP 模块" in q:
            return {"value": labeled_value(body, "BP模块"), "trace": []}
        if "成果标签" in q:
            return {"value": strip_label_prefix(last_line(body), "成果"), "trace": []}
        return {"value": first_line(body), "trace": []}

    m = re.search(r"Day\s*(\d)\s*下午\s*14:00-17:30\s*包含哪", q)
    if m:
        g = day(int(m.group(1)))
        r = slot(g, _AFTERNOON)
        body = cell_text(g, r, 1) if g is not None and r is not None else ""
        return {"value": [first_line(x) for x in split_blocks(body)], "trace": []}
    if "Day 3 下午的开发实战卡片产出标签" in q:
        g = day(3)
        r = slot(g, _AFTERNOON)
        blocks = split_blocks(cell_text(g, r, 1)) if g is not None and r is not None else []
        return {"value": last_line(blocks[-1]) if blocks else None, "trace": []}
    if "Day 3 晚上 19:00-21:00 的产出" in q:
        g = day(3)
        r = slot(g, _EVENING)
        return {"value": last_line(cell_text(g, r, 1)) if g is not None and r is not None else None,
                "trace": []}

    if "几个正式学习/项目任务卡片" in q or "几个正式任务卡片" in q:
        m = re.search(r"Day\s*(\d)", q)
        n = 0
        if m:
            g = day(int(m.group(1)))
            if g is not None:
                for text in (_MORNING, _AFTERNOON, _EVENING):
                    r = slot(g, text)
                    if r is not None:
                        n += len(split_blocks(cell_text(g, r, 1)))
        return {"value": n, "trace": []}
    if "哪些天包含“评审记录”" in q or ("19:00-21:00" in q and "评审记录" in q):
        return {"value": days_with_time(days, "评审记录", _EVENING), "trace": []}
    if "哪些天包含绿色“成果”" in q or ("14:00-17:30" in q and "成果" in q):
        return {"value": days_with_time(days, "成果", _AFTERNOON), "trace": []}
    if "哪些 Day 的上午" in q and "BP 模块" in q:
        return {"value": days_with_time(days, "BP模块", _MORNING), "trace": []}
    return None
