# -*- coding: utf-8 -*-
"""meta 标题互证：auto_caption 只有在列路径中逐字出现时才可覆盖短标题。"""
import unittest

from core.chain_table.grid import Cell, Grid
from core.chain_table import meta


class _FakeModel:
    def __init__(self, grid, rows, cols):
        self.grid = grid
        self.caption = ""
        self.rows = rows
        self.cols = cols
        self.width = len(rows[0]) if rows else 0

    def text(self, r, c):
        try:
            return self.rows[r][c]
        except Exception:
            return ""


class TestMetaAutoCaption(unittest.TestCase):
    def test_short_field_title_is_replaced_by_corroborated_caption(self):
        grid = Grid(cells=[Cell("员工信息表", 0, 0, colspan=2)])
        model = _FakeModel(grid, [["联系方式", "值"]], {0: "员工信息表/姓名"})
        self.assertEqual(meta._auto_caption(model), "员工信息表")

    def test_long_product_title_is_kept(self):
        grid = Grid(cells=[Cell("Component & Specification", 0, 0, colspan=2)])
        model = _FakeModel(grid, [["Circular Coil", "值"]], {0: "Component & Specification/Name"})
        self.assertEqual(meta._auto_caption(model), "")


if __name__ == "__main__":
    unittest.main()
