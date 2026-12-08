# -*- coding: utf-8 -*-
"""回归门禁纯函数测试：只构造快照，不跑管线、不写答案。"""
import importlib.util
import pathlib
import os
import sys
import unittest

ROOT = pathlib.Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location("regression_gate", ROOT / "bench" / "regression_gate.py")
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)


def rec(qid, answer, status="ok"):
    return {"id": str(qid), "status": status, "answer": answer}


class RegressionGateTest(unittest.TestCase):
    def test_lost_is_failure(self):
        gold = {"1": "A", "2": "B", "3": "C"}
        base = [rec(1, "A"), rec(2, "B"), rec(3, "C")]
        cand = [rec(1, "A"), rec(2, "B"), rec(3, "wrong")]
        out = rg.compare_snapshots(base, cand, gold)
        self.assertFalse(out["pass"])
        self.assertEqual([x["id"] for x in out["lost"]], ["3"])
        self.assertEqual(out["lost"][0]["candidate_diff"], "string_diff")

    def test_format_only_is_not_lost(self):
        gold = {"1": "A"}
        base = [rec(1, "A")]
        cand = [rec(1, "A ")]
        out = rg.compare_snapshots(base, cand, gold)
        self.assertTrue(out["pass"])
        self.assertEqual(out["lost_count"], 0)
        self.assertEqual(out["changed_correct_count"], 1)

    def test_missing_candidate_record_is_lost(self):
        gold = {"1": "A", "2": "B"}
        base = [rec(1, "A"), rec(2, "B")]
        cand = [rec(1, "A")]
        out = rg.compare_snapshots(base, cand, gold)
        self.assertFalse(out["pass"])
        self.assertEqual([x["id"] for x in out["lost"]], ["2"])
        self.assertEqual(out["lost"][0]["candidate_status"], "missing_record")

    def test_gain_is_reported(self):
        gold = {"1": "A", "2": "B"}
        base = [rec(1, "A")]
        cand = [rec(1, "A"), rec(2, "B")]
        out = rg.compare_snapshots(base, cand, gold)
        self.assertTrue(out["pass"])
        self.assertEqual([x["id"] for x in out["gain"]], ["2"])
        self.assertEqual(out["net"], 1)

    def test_family_loss_is_attributed(self):
        gold = {"1": "A", "2": "B"}
        base = [rec(1, "A"), rec(2, "B")]
        cand = [rec(1, "wrong"), rec(2, "B")]
        items = {"1": {"file": "a.pdf", "family": "meta"},
                 "2": {"file": "b.pdf", "family": "calc"}}
        out = rg.compare_snapshots(base, cand, gold, items)
        fam = {x["key"]: x for x in out["by_family"]}
        self.assertEqual(fam["meta"]["lost"], 1)
        self.assertEqual(fam["meta"]["delta"], -1)
        self.assertEqual(fam["calc"]["lost"], 0)


if __name__ == "__main__":
    unittest.main()
