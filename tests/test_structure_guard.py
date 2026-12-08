# -*- coding: utf-8 -*-
"""结构不变量：局部范围、越界裁剪、合并冲突。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.chain_table.structure_guard import sanitize, check  # noqa: E402


class StructureGuardTest(unittest.TestCase):
    def test_partial_scope_is_union(self):
        payload = {"row_count": 5, "col_count": 4, "cells": [
            {"text": "a", "row": 0, "col": 0, "rowspan": 1, "colspan": 1},
            {"text": "b", "row": 1, "col": 1, "rowspan": 1, "colspan": 1},
            {"text": "c", "row": 3, "col": 0, "rowspan": 1, "colspan": 1},
            {"text": "d", "row": 3, "col": 2, "rowspan": 1, "colspan": 1},
        ]}
        out = sanitize(payload, "恢复前两行和第一列")
        self.assertEqual([(c["row"], c["col"]) for c in out["cells"]],
                         [(0, 0), (1, 1), (3, 0)])
        self.assertEqual(check(out, "恢复前两行和第一列"), [])

    def test_overlap_is_removed(self):
        payload = {"row_count": 3, "col_count": 6, "cells": [
            {"text": "wide", "row": 0, "col": 1, "rowspan": 1, "colspan": 4},
            {"text": "inner", "row": 0, "col": 2, "rowspan": 1, "colspan": 2},
            {"text": "row", "row": 1, "col": 0, "rowspan": 1, "colspan": 1},
        ]}
        out = sanitize(payload)
        self.assertEqual([c["text"] for c in out["cells"]], ["wide", "row"])
        self.assertEqual(check(out), [])

    def test_out_of_bounds_is_clipped_or_dropped(self):
        payload = {"row_count": 2, "col_count": 2, "cells": [
            {"text": "edge", "row": 1, "col": 1, "rowspan": 3, "colspan": 3},
            {"text": "bad", "row": 5, "col": 5, "rowspan": 1, "colspan": 1},
        ]}
        out = sanitize(payload)
        self.assertEqual(len(out["cells"]), 1)
        self.assertEqual((out["cells"][0]["rowspan"], out["cells"][0]["colspan"]), (1, 1))
        self.assertEqual(check(out), [])


if __name__ == "__main__":
    unittest.main()
