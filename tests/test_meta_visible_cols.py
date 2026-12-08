# -*- coding: utf-8 -*-
"""meta.n_cols 的可见列判据：只依赖 Grid，不依赖文件名/题号。"""
import unittest

from core.chain_table.grid import Cell, Grid
from core.chain_table import meta
from core.chain_table.model import TableModel


class TestMetaVisibleCols(unittest.TestCase):
    def test_serial_first_col_uses_visible_width(self):
        cells = [
            Cell("No.", 0, 0), Cell("Activity", 0, 1, colspan=3), Cell("Proof", 0, 4),
            Cell("1", 1, 0), Cell("Reading", 1, 1, colspan=3), Cell("Yes", 1, 4),
            Cell("2", 2, 0), Cell("Writing", 2, 1, colspan=3), Cell("Yes", 2, 4),
            Cell("3", 3, 0), Cell("Math", 3, 1, colspan=3), Cell("No", 3, 4),
        ]
        model = TableModel(Grid(cells=cells, cols_hint=5))
        got = meta.n_cols(model)
        self.assertEqual(got["value"], 3)

    def test_footer_column_is_trimmed(self):
        cells = [
            Cell("Item", 0, 0), Cell("Qty", 0, 1), Cell("Page 1 of 3", 0, 2),
            Cell("A", 1, 0), Cell("10", 1, 1), Cell("Page 1 of 3", 1, 2),
            Cell("B", 2, 0), Cell("20", 2, 1), Cell("Page 1 of 3", 2, 2),
        ]
        model = TableModel(Grid(cells=cells, cols_hint=3))
        got = meta.n_cols(model)
        self.assertEqual(got["value"], 2)


if __name__ == "__main__":
    unittest.main()
