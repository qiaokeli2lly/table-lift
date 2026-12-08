# -*- coding: utf-8 -*-
"""text_ops 公共文本归一测试。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.chain_table.text_ops import (  # noqa: E402
    first_line, labeled_value, last_line, norm_key, split_blocks,
    strip_label_prefix)


class NormKeyTest(unittest.TestCase):
    def test_keeps_chinese_and_lowercases(self):
        self.assertEqual(norm_key(" Total 总计 "), "total总计")

    def test_drops_punctuation(self):
        self.assertEqual(norm_key("A-1 (x)"), "a1x")

    def test_none_is_empty(self):
        self.assertEqual(norm_key(None), "")


class TextBlockTest(unittest.TestCase):
    def test_split_and_lines(self):
        text = "第一行\r\n第二行\r\n\r\n卡片二\r\n末行\r\n"
        self.assertEqual(split_blocks(text), ["第一行\n第二行", "卡片二\n末行"])
        self.assertEqual(first_line(text), "第一行")
        self.assertEqual(last_line(text), "末行")
        self.assertEqual(first_line("  \n"), "")
        self.assertEqual(last_line(""), "")

    def test_label_value_and_prefix(self):
        self.assertEqual(labeled_value("任务\nBP模块：Problem\n下一页", "BP模块"), "Problem")
        self.assertIsNone(labeled_value("无标签", "BP模块"))
        self.assertEqual(strip_label_prefix("成果：产品原型v2.0", "成果"),
                         "产品原型v2.0")
        self.assertEqual(strip_label_prefix("产品原型v2.0", "成果"),
                         "产品原型v2.0")


if __name__ == "__main__":
    unittest.main()
