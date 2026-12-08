# -*- coding: utf-8 -*-
"""新增结构适配器的纯几何/契约测试；不读金标、不按题目分支。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.chain_table.grid import Cell, Grid
from core.chain_table import cross_page, html_native, image_header, native_pdf


class NativePdfTest(unittest.TestCase):
    def test_narrow_spacer_columns_are_dropped_and_spans_remapped(self):
        g = Grid(cells=[
            Cell("类别", 0, 0, 2, 3),
            Cell("期末余额", 0, 3, 1, 2),
            Cell("账面价值", 1, 5, 1, 1),
        ], rows_hint=6, cols_hint=6)
        g._col_widths = [5.0, 100.0, 5.0, 80.0, 5.0, 70.0]
        out = native_pdf._drop_narrow_columns(g)
        self.assertEqual(out.col_count, 3)
        self.assertEqual((out.cells[0].col, out.cells[0].colspan), (0, 1))
        self.assertEqual((out.cells[1].col, out.cells[1].colspan), (1, 1))


class HtmlNativeTest(unittest.TestCase):
    def test_real_rowspan_builds_occupancy(self):
        gs = html_native.grids_from_dom(
            '<table><tr><td rowspan="2">a</td><td>b</td></tr><tr><td>c</td></tr></table>',
            "source.html")
        self.assertEqual((gs[0].row_count, gs[0].col_count), (2, 2))
        got = {(c.text, c.row, c.col, c.rowspan, c.colspan) for c in gs[0].cells}
        self.assertEqual(got, {("a", 0, 0, 2, 1), ("b", 0, 1, 1, 1), ("c", 1, 1, 1, 1)})

    def test_vlm_pseudo_html_is_rejected(self):
        text = '<table><tr><td>Row Span="3"</td><td>Column Span="2"</td></tr></table>'
        self.assertFalse(html_native.is_native_html(text, "cache/090.png.qwen3-vl-plus.html"))
        with self.assertRaises(html_native.NotNativeHTML):
            html_native.grids_from_dom(text, "090.png")


class CrossPageTest(unittest.TestCase):
    def test_missing_section_heading_is_inserted(self):
        prev = ["一、账面原值", "1. 期初余额", "2. 本期增加金额", "3. 本期减少金额"]
        nxt = ["1. 期初余额", "2. 本期增加金额", "3. 本期减少金额",
               "二、累计折旧", "1. 期初余额"]
        merged = cross_page.merge_section_headings(prev, nxt)
        self.assertEqual(merged[0], "一、账面原值")
        self.assertIn("二、累计折旧", merged)


class ImageHeaderTest(unittest.TestCase):
    def test_span_text_normalization(self):
        self.assertEqual(
            image_header._norm_span_text('RowSpan="5"\nColumnSpan="2"'),
            'RowSpan="5" ColumnSpan="2"')
        self.assertEqual(
            image_header._norm_span_text('RowSpan="3"\nColumnSpan="2"'),
            'RowSpan="3" ColumnSpan="2"')
        self.assertEqual(image_header._norm_span_text('RowSpan="5"'), 'RowSpan="5"')


if __name__ == "__main__":
    unittest.main()
