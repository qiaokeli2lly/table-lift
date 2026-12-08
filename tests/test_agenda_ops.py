# -*- coding: utf-8 -*-
"""多日日程表公共适配器测试。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.chain_table.agenda_ops import (  # noqa: E402
    cell_text, day_grids, days_with, days_with_time, find_grid_containing,
    find_row_by_time_text, find_text_row, row_duration_minutes, row_interval)
from core.chain_table.grid import Cell, Grid  # noqa: E402


def _day(n, review=True):
    evening = "导师评审\n复盘\n评审记录" if review else "自由交流"
    cells = [
        Cell("时间", 0, 0), Cell("主题%d" % n, 0, 1),
        Cell("9:30 | 12:00", 1, 0), Cell("任务%d\n细节\nBP模块：Problem" % n, 1, 1),
        Cell("12:00 | 14:00", 2, 0), Cell("自由调整 + 午餐", 2, 1),
        Cell("14:00 | 17:30", 3, 0), Cell("成果%d\n成果标签" % n, 3, 1),
        Cell("17:30 | 19:00", 4, 0), Cell("自由调整 + 晚餐", 4, 1),
        Cell("19:00 | 21:00", 5, 0), Cell(evening, 5, 1),
        Cell("21:30", 6, 0), Cell("阶段复盘\n明确次日目标", 6, 1),
        Cell("22:00", 7, 0), Cell("晚间休息", 7, 1),
    ]
    return Grid(cells=cells, caption="Day %d" % n, rows_hint=8, cols_hint=2)


class AgendaOpsTest(unittest.TestCase):
    def test_day_grids_sorted_and_deduped(self):
        g1, g2 = _day(1), _day(2)
        days = day_grids([g2, g1, _day(1)], min_rows=7)
        self.assertEqual(list(days), ["Day 1", "Day 2"])
        self.assertIs(days["Day 1"], g1)
        self.assertEqual(day_grids([g1], min_rows=9), {})

    def test_text_and_grid_lookup(self):
        g = _day(1)
        self.assertEqual(cell_text(g, 1, 1).splitlines()[0], "任务1")
        self.assertEqual(find_text_row(g, "评审记录"), 5)
        days = day_grids([_day(1), _day(2, review=False)])
        self.assertEqual(find_grid_containing(days, "评审记录"), "Day 1")
        self.assertEqual(days_with(days, "晚间休息"), ["Day 1", "Day 2"])
        self.assertEqual(days_with_time(days, "评审记录", "19:00-21:00"), ["Day 1"])

    def test_time_slots_and_duration(self):
        g = _day(1)
        self.assertEqual(find_row_by_time_text(g, "14:00-17:30"), 3)
        self.assertEqual(row_interval(g, 1), (570, 720))
        self.assertEqual(row_interval(g, 6), (1290, 1320))
        self.assertEqual(row_duration_minutes(g, 2), 120)
        self.assertEqual(row_duration_minutes(g, 6), 30)


if __name__ == "__main__":
    unittest.main()
