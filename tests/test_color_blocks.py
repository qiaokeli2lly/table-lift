# -*- coding: utf-8 -*-
"""通用彩色块/块跨度工具的最小回归。

不依赖题号、文件名或金标；用合成图验证颜色块、细线合组和 Span 归一。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.chain_table.blocks import (color_blocks, merge_regions,
                                     normalize_span_text, canonical_span_text,
                                     layout_blocks, block_text, ocr_lines)

DATA = Path(os.path.join(os.environ.get("TABLE_DATA_ROOT", "data"), "files"))


class ColorBlockTest(unittest.TestCase):
    def test_color_blocks_and_thin_line_merge(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "synthetic.png"
            im = Image.new("RGB", (240, 120), "white")
            dr = ImageDraw.Draw(im)
            dr.rectangle((10, 10, 80, 50), fill=(255, 0, 0))
            dr.rectangle((84, 10, 154, 50), fill=(255, 0, 0))
            dr.rectangle((10, 70, 80, 110), fill=(0, 176, 80))
            # 两块红色之间只有一条细黑线：应保留两个原始块，但可合成一个大块。
            dr.line((81, 10, 83, 50), fill=(0, 0, 0), width=3)
            im.save(p)
            bs = color_blocks(str(p), min_area=100)
            reds = [b for b in bs if b.color == "red"]
            self.assertEqual(len(reds), 2)
            self.assertEqual([b.color for b in bs].count("green"), 1)
            regs = merge_regions(bs)
            self.assertEqual(len([r for r in regs if r["color"] == "red"]), 1)

    def test_span_normalization(self):
        self.assertEqual(normalize_span_text('Column Span="2"'), 'ColumnSpan="2"')
        self.assertEqual(normalize_span_text('ColumnSpan=2"'), 'ColumnSpan="2"')
        self.assertEqual(canonical_span_text('ColumnSpan="2" RowSpan="3" ColumnSpan="2"'),
                         'RowSpan="3"\nColumnSpan="2"')

    def test_layout_blocks_row_col_span(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "grid.png"
            im = Image.new("RGB", (240, 160), "white")
            dr = ImageDraw.Draw(im)
            # 三行三列的色块，中间一块跨两行两列。
            for r, y in enumerate((10, 60, 110)):
                for c, x in enumerate((10, 90, 170)):
                    color = (255, 0, 0) if (r, c) == (1, 1) else (0, 176, 80)
                    dr.rectangle((x, y, x + 60, y + 40), fill=color)
            im.save(p)
            bs = color_blocks(str(p), min_area=100)
            lines = [
                {"text": "A", "cx": 40, "cy": 5},
                {"text": "B", "cx": 120, "cy": 5},
                {"text": "C", "cx": 200, "cy": 5},
                {"text": "Row 1", "cx": 40, "cy": 30},
                {"text": "Row 2", "cx": 40, "cy": 80},
                {"text": "Row 3", "cx": 40, "cy": 130},
            ]
            rows = [30, 80, 130]
            cols = [40, 120, 200]
            ds = layout_blocks(bs, lines, row_centers=rows, col_centers=cols)
            red = [d for d in ds if d["block"].color == "red"][0]
            self.assertEqual((red["row"], red["col"]), (1, 1))
            self.assertEqual((red["rowspan"], red["colspan"]), (1, 1))

    @unittest.skipUnless((DATA / "089.png").exists(), "缺少 089.png")
    def test_089_red_block_count_and_label(self):
        p = str(DATA / "089.png")
        bs = color_blocks(p)
        lines = ocr_lines(p)
        reds = [b for b in bs if b.color == "red"]
        self.assertEqual(len(reds), 10)
        labels = []
        for b in reds:
            t = block_text(b, lines)
            if t.isdigit():
                labels.append(int(t))
        self.assertIn(8, labels)

    @unittest.skipUnless((DATA / "090.png").exists(), "缺少 090.png")
    def test_090_span_block_text(self):
        p = str(DATA / "090.png")
        bs = color_blocks(p, include_gray=True)
        lines = ocr_lines(p)
        texts = [block_text(b, lines) for b in bs]
        self.assertIn('RowSpan="3"\nColumnSpan="2"', texts)
        self.assertIn('RowSpan="5"', texts)
        self.assertIn('ColumnSpan="2"', texts)


if __name__ == "__main__":
    unittest.main()
