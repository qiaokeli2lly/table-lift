# -*- coding: utf-8 -*-
"""meta 区域列数门控：双面板可用，漏掉空行号列时拒绝。"""
import unittest

from core.chain_table.grid import Cell, Grid
from core.chain_table import meta


class _M:
    c0 = 0

    def __init__(self, grid):
        self.grid = grid


class TestMetaRegionGate(unittest.TestCase):
    def test_repeated_panel_is_used(self):
        cells = [
            Cell("Nr", 0, 0), Cell("Name", 0, 1), Cell("Flow", 0, 2),
            Cell("Nr", 0, 3), Cell("Name", 0, 4), Cell("Flow", 0, 5),
            Cell("1", 1, 0), Cell("A", 1, 1), Cell("7", 1, 2),
            Cell("1", 1, 3), Cell("B", 1, 4), Cell("8", 1, 5),
            Cell("2", 2, 0), Cell("C", 2, 1), Cell("9", 2, 2),
            Cell("2", 2, 3), Cell("D", 2, 4), Cell("6", 2, 5),
        ]
        got = meta._region_col_count(_M(Grid(cells=cells, cols_hint=6)), 6)
        self.assertEqual(got, 3)

    def test_leading_inactive_column_is_rejected(self):
        cells = [
            Cell("", 0, 0), Cell("Name", 0, 1), Cell("Qty", 0, 2),
            Cell("", 0, 3), Cell("Unit", 0, 4),
            Cell("", 1, 0), Cell("A", 1, 1), Cell("1", 1, 2),
            Cell("", 1, 3), Cell("kg", 1, 4),
            Cell("", 2, 0), Cell("B", 2, 1), Cell("2", 2, 2),
            Cell("", 2, 3), Cell("kg", 2, 4),
        ]
        got = meta._region_col_count(_M(Grid(cells=cells, cols_hint=5)), 5)
        self.assertIsNone(got)


if __name__ == "__main__":
    unittest.main()
