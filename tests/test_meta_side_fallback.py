# -*- coding: utf-8 -*-
"""侧表头数值/符号回退：只在当前值明显不是列名时启用。"""
import unittest
from unittest.mock import patch

from core.chain_table.grid import Cell, Grid
from core.chain_table import meta


class _M:
    def __init__(self, grid):
        self.grid = grid


class TestMetaSideFallback(unittest.TestCase):
    def test_symbol_right_header_falls_back(self):
        cells = [
            Cell("Nr", 0, 0), Cell("Name", 0, 1), Cell("Miestas", 0, 2),
            Cell("Plotas", 0, 3), Cell("Kambariai", 0, 4),
            Cell("Vandens srautas [l/min.]", 0, 5), Cell("·", 0, 6),
        ]
        vc = {"columns": list(range(7)), "header_row": 0}
        with patch("core.chain_table.grid_sem.visible_columns", return_value=vc):
            got = meta._raw_side_header(_M(Grid(cells=cells, cols_hint=7)),
                                        "right", "·")
        self.assertEqual(got, "Vandens srautas [l/min.]")

    def test_numeric_right_header_falls_back(self):
        cells = [
            Cell("Gender", 0, 0), Cell("Control", 0, 1), Cell("Case", 0, 2),
            Cell("%", 0, 3), Cell("P", 0, 4),
        ]
        vc = {"columns": list(range(5)), "header_row": 0}
        with patch("core.chain_table.grid_sem.visible_columns", return_value=vc):
            got = meta._raw_side_header(_M(Grid(cells=cells, cols_hint=5)),
                                        "right", "701.8414/40,198")
            keep = meta._raw_side_header(_M(Grid(cells=cells, cols_hint=5)),
                                         "right", "Gender")
        self.assertEqual(got, "P")
        self.assertEqual(keep, "Gender")


if __name__ == "__main__":
    unittest.main()
