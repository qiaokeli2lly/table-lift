# -*- coding: utf-8 -*-
"""提交契约：不会就空字符串，禁止任何类型占位。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools.submit import build_rows  # noqa: E402

ITEMS = [
    {"id": "1", "af": "json_array"},
    {"id": "2", "af": "number"},
    {"id": "3", "af": "string"},
    {"id": "4", "af": "json"},
]


class SubmitContractTest(unittest.TestCase):
    def test_missing_is_empty_string(self):
        rows, miss = build_rows(ITEMS, {})
        self.assertEqual(miss, 4)
        self.assertTrue(all(r["answer"] == "" for r in rows))
        self.assertTrue(all(r["status"] == "missing" for r in rows))

    def test_fallback_status_is_not_emitted(self):
        raw = {
            "1": {"status": "fallback", "answer": []},
            "2": {"status": "fallback", "answer": 0},
            "3": {"status": "fallback", "answer": "未识别"},
            "4": {"status": "fallback", "answer": {"row_count": 0, "col_count": 0, "cells": []}},
        }
        rows, miss = build_rows(ITEMS, raw)
        self.assertEqual(miss, 4)
        self.assertEqual([r["answer"] for r in rows], ["", "", "", ""])

    def test_unresolved_with_stale_answer_is_empty(self):
        rows, miss = build_rows(ITEMS[:1], {
            "1": {"status": "unresolved", "answer": [1, 2, 3]},
        })
        self.assertEqual(miss, 1)
        self.assertEqual(rows[0]["answer"], "")

    def test_ok_answer_is_kept(self):
        rows, miss = build_rows(ITEMS[2:3], {
            "3": {"status": "ok", "answer": "全场景低代码平台"},
        })
        self.assertEqual(miss, 0)
        self.assertEqual(rows[0]["answer"], "全场景低代码平台")


if __name__ == "__main__":
    unittest.main()
