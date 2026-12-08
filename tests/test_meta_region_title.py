# -*- coding: utf-8 -*-
"""B1 标题/区域/侧表头新增判据的单测。"""
import unittest
from unittest.mock import patch

from core.chain_table import meta


class _M:
    def __init__(self, rows, width=4, caption=""):
        self.rows = rows
        self.width = width
        self.caption = caption
        self.grid = object()

    def text(self, r, c):
        try:
            return self.rows[r][c]
        except Exception:
            return ""


class TestMetaRegionTitle(unittest.TestCase):
    def test_flat_header_text(self):
        self.assertEqual(meta._flat_header_text("2015-16\nForward year 3"),
                         "2015-16 Forward year 3")

    def test_section_code_title(self):
        m = _M([["复用", "", "", ""],
                ["1.1 Straight sewing machine", "", "Qty", "200"]])
        with patch("core.chain_table.regions.profile",
                   return_value={"region": {"r0": 1, "header_start": 1}}):
            self.assertEqual(meta._region_title_candidate(m),
                             "1.1 Straight sewing machine")

    def test_item_name_title(self):
        m = _M([["Item No", "2.1", "Item Name", "Air condition 2 ton"]])
        with patch("core.chain_table.regions.profile",
                   return_value={"region": {"r0": 0, "header_start": 0}}):
            self.assertEqual(meta._region_title_candidate(m), "Air condition 2 ton")

    def test_uppercase_banner_above_region(self):
        m = _M([["", "", "", ""],
                ["ART. 03.- DATOS DE CONSUMO ESTIMADOS", "ART. 03.- DATOS DE CONSUMO ESTIMADOS", "", ""],
                ["Partida", "Servicio", "Consumo", ""]])
        with patch("core.chain_table.regions.profile",
                   return_value={"region": {"r0": 2, "header_start": 2}}):
            self.assertEqual(meta._region_title_candidate(m), "DATOS DE CONSUMO ESTIMADOS")

    def test_region_header_row_rejects_numeric_row(self):
        m = _M([["A", "B", "C", "D"],
                ["x", "90.1", "90.2", ""]])
        with patch("core.chain_table.regions.profile",
                   return_value={"region": {"r0": 1, "header_start": 1}}):
            self.assertEqual(meta._region_header_row(m, 0), 0)


if __name__ == "__main__":
    unittest.main()
