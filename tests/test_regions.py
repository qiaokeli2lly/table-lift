# -*- coding: utf-8 -*-
"""regions 只读层：区域切分、逻辑列折叠、单位列与双面板。"""
import unittest

from core.chain_table.grid import Cell, Grid
from core.chain_table import regions


class TestRegions(unittest.TestCase):
    def test_banner_rows_split_and_keep_banner_in_next_region(self):
        cells = [
            Cell("Part A", 0, 0, colspan=3),
            Cell("Name", 1, 0), Cell("Qty", 1, 1), Cell("Unit", 1, 2),
            Cell("A", 2, 0), Cell("1", 2, 1), Cell("kg", 2, 2),
            Cell("Part B", 3, 0, colspan=3),
            Cell("Name", 4, 0), Cell("Qty", 4, 1), Cell("Unit", 4, 2),
            Cell("B", 5, 0), Cell("2", 5, 1), Cell("kg", 5, 2),
        ]
        g = Grid(cells=cells, cols_hint=3)
        self.assertEqual(sorted(regions.banner_rows(g)), [0, 3])
        self.assertEqual(regions.split_regions(g), [(0, 2), (3, 5)])

    def test_repeated_header_columns_collapse_to_one_group(self):
        cells = [
            Cell("Activity", 0, 0, colspan=3), Cell("Proof", 0, 3),
            Cell("Reading", 1, 0, colspan=3), Cell("Yes", 1, 3),
            Cell("Reading", 2, 0, colspan=3), Cell("Yes", 2, 3),
            Cell("Reading", 3, 0, colspan=3), Cell("Yes", 3, 3),
        ]
        g = Grid(cells=cells, cols_hint=4)
        r = regions.region_profile(g, 0, 3)
        self.assertEqual(r.n_cols, 2)
        self.assertEqual(r.confidence, 0.85)

    def test_unit_column_attaches_to_value_column(self):
        cells = [
            Cell("Item", 0, 0), Cell("Capacity", 0, 1, colspan=2),
            Cell("A", 1, 0), Cell("10", 1, 1), Cell("litros", 1, 2),
            Cell("B", 2, 0), Cell("20", 2, 1), Cell("litros", 2, 2),
        ]
        g = Grid(cells=cells, cols_hint=3)
        r = regions.region_profile(g, 0, 2)
        self.assertEqual(r.n_cols, 2)

    def test_repeated_panel_keeps_first_panel(self):
        cells = [
            Cell("Nr", 0, 0), Cell("Name", 0, 1), Cell("Flow", 0, 2),
            Cell("Nr", 0, 3), Cell("Name", 0, 4), Cell("Flow", 0, 5),
            Cell("1", 1, 0), Cell("A", 1, 1), Cell("7", 1, 2),
            Cell("1", 1, 3), Cell("B", 1, 4), Cell("8", 1, 5),
            Cell("2", 2, 0), Cell("C", 2, 1), Cell("9", 2, 2),
            Cell("2", 2, 3), Cell("D", 2, 4), Cell("6", 2, 5),
        ]
        g = Grid(cells=cells, cols_hint=6)
        r = regions.region_profile(g, 0, 2)
        self.assertEqual(r.n_cols, 3)
        self.assertIn("repeated_panel", r.reasons)


if __name__ == "__main__":
    unittest.main()
