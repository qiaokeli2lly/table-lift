# -*- coding: utf-8 -*-
"""过拟合审计 v2 的回归测试：高风险固定坐标/表型配方必须为 0。"""
import csv
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools import audit_overfit_v2 as audit  # noqa: E402


class OverfitAuditV2Test(unittest.TestCase):
    def _scan(self):
        coords, titles = [], []
        for p in sorted(audit.CORE.glob("*.py")):
            c, t = audit.scan_module(p)
            coords += [(p.name, *x) for x in c]
            titles += [(p.name, *x) for x in t]
        return coords, titles

    def test_no_high_risk_coord_or_table_recipe(self):
        coords, titles = self._scan()
        high = [x for x in coords if x[1] == "high_risk_fixed_coord"]
        recipe = [x for x in titles if x[1] == "table_type_recipe"]
        self.assertEqual(high, [])
        self.assertEqual(recipe, [])

    def test_review_has_no_open_item(self):
        with (ROOT / "out" / "overfit_review_v2.csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 325)
        self.assertEqual([r for r in rows if r.get("v2_status") == "open"], [])

    def test_high_risk_csv_is_empty(self):
        with (ROOT / "out" / "overfit_high_risk_v2.csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
