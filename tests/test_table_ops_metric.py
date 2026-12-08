# -*- coding: utf-8 -*-
"""对象 × 指标公共适配器测试。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.chain_table.grid import Cell, Grid  # noqa: E402
from core.chain_table.table_ops import (  # noqa: E402
    find_col_by_header, find_row_by_label, metric_columns, pick_metric_grid)


def _grid():
    return Grid(cells=[
        Cell("Model", 0, 0), Cell("Data1-Precision", 0, 1),
        Cell("Data2-Recall", 0, 2), Cell("Data3-F1", 0, 3),
        Cell("Alpha", 1, 0), Cell("0.9", 1, 1),
        Cell("0.8", 1, 2), Cell("0.85", 1, 3),
        Cell("Beta", 2, 0), Cell("0.7", 2, 1),
        Cell("0.6", 2, 2), Cell("0.65", 2, 3),
    ], rows_hint=3, cols_hint=4)


class ObjectMetricOpsTest(unittest.TestCase):
    def test_metric_columns(self):
        cols = metric_columns(_grid())
        self.assertEqual(list(cols), [1, 2, 3])
        self.assertIn("Precision", cols[1])

    def test_pick_metric_grid(self):
        small = Grid(cells=[Cell("Model", 0, 0), Cell("Score", 0, 1),
                            Cell("A", 1, 0), Cell("1", 1, 1)],
                     rows_hint=2, cols_hint=2)
        g = _grid()
        self.assertIs(pick_metric_grid([small, g]), g)
        self.assertIsNone(pick_metric_grid([small]))

    def test_find_row_and_col(self):
        g = _grid()
        self.assertEqual(find_row_by_label(g, "Alpha"), 1)
        self.assertEqual(find_row_by_label(g, "Bet"), 2)
        cols = metric_columns(g)
        self.assertEqual(find_col_by_header(cols, "Data2-Recall"), 2)
        self.assertEqual(find_col_by_header(cols, "F1"), 3)
        self.assertIsNone(find_col_by_header(cols, "不存在"))


if __name__ == "__main__":
    unittest.main()
