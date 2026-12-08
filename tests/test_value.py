# -*- coding: utf-8 -*-
"""公共值语义测试：first_number 必须保持原 _num 的同体行为。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.chain_table.value import first_number  # noqa: E402


class FirstNumberTest(unittest.TestCase):
    def test_simple_and_negative(self):
        self.assertEqual(first_number("12.5%"), 12.5)
        self.assertEqual(first_number(" -3.2 kg"), -3.2)

    def test_returns_none_for_text(self):
        self.assertIsNone(first_number("n/a"))
        self.assertIsNone(first_number(None))

    def test_keeps_existing_first_match_semantics(self):
        # 原 _num 是“第一个数字”，不是严格千分位解析；这里锁定行为，避免试点偷偷改语义
        self.assertEqual(first_number("$1,234"), 1.0)


if __name__ == "__main__":
    unittest.main()
