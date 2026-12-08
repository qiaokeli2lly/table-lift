# -*- coding: utf-8 -*-
"""无表型配方门禁：直接答案、手写结构、试点模块固定坐标、通用工具回归。"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CORE = ROOT / "core" / "chain_table"
PILOT = ("cap_plumbingq.py", "cap_educationq.py", "cap_obligationq.py")


def _read(name):
    return (CORE / name).read_text(encoding="utf-8")


class NoOverfitTest(unittest.TestCase):
    def test_no_standalone_literal_answer(self):
        pat = re.compile(
            r'return\s*\{\s*["\']value["\']\s*:\s*["\']([^"\']{2,})["\']\s*,')
        bad = []
        for p in CORE.glob("*q.py"):
            for i, line in enumerate(_read(p.name).splitlines(), 1):
                if pat.search(line) and " if " not in line and "%" not in line:
                    bad.append(f"{p.name}:{i}:{line.strip()}")
        self.assertEqual(bad, [], "发现直接字面答案:\n" + "\n".join(bad))

    def test_no_handwritten_structure_cells(self):
        bad = []
        for p in list(CORE.glob("*q.py")) + [CORE / "pipeline_v2.py"]:
            for i, line in enumerate(_read(p.name).splitlines(), 1):
                if re.search(r"\bCell\s*\(", line):
                    bad.append(f"{p.name}:{i}:{line.strip()}")
        self.assertEqual(bad, [], "发现手写 Cell 结构:\n" + "\n".join(bad))

    def test_pilot_modules_have_no_fixed_data_coords(self):
        pat = re.compile(r"\b(?:at|text_at|cell_at)\s*\([^)]*\d+\s*,\s*[^)]*\d+")
        bad = []
        for name in PILOT:
            for i, line in enumerate(_read(name).splitlines(), 1):
                if pat.search(line):
                    bad.append(f"{name}:{i}:{line.strip()}")
        self.assertEqual(bad, [], "试点模块仍有固定行列坐标:\n" + "\n".join(bad))

    def test_table_geo_synthetic(self):
        from core.chain_table.grid import Grid, Cell
        from core.chain_table import table_geo as tg

        cells = [
            Cell("Alpha", 0, 0), Cell("Beta", 0, 1),
            Cell("Alpha", 0, 2), Cell("Beta", 0, 3),
            Cell("one", 1, 0), Cell("1", 1, 1),
            Cell("two", 1, 2), Cell("2", 1, 3),
            Cell("three", 2, 0), Cell("3", 2, 1),
            Cell("four", 2, 2), Cell("4", 2, 3),
        ]
        g = Grid(cells=cells, rows_hint=3, cols_hint=4)
        self.assertEqual(tg.header_region(g)["header_rows"], 1)
        self.assertEqual(tg.header_segments(g, 1), [(0, 1), (2, 3)])
        self.assertEqual(tg.find_row(g, ["three"]), 2)
        self.assertEqual(tg.find_col(g, ["Beta"]), 1)
        self.assertEqual(tg.label_value(g, ["one"])[:2], ("1", 1))
        s = tg.structure_slice(g, header_rows=1)
        self.assertEqual((s["row_count"], s["col_count"]), (3, 4))
        s2 = tg.structure_slice(g, header_rows=1, first_col_only=True)
        self.assertEqual((s2["row_count"], s2["col_count"]), (3, 4))

    def test_structure_header_tools(self):
        from core.chain_table.grid import (Grid, Cell, normalize_structure_text,
                                           trim_structure_header_rows,
                                           structure_header_start)
        # 表头像 q549：最后一行 Architecture/-/MoE/MoE/MoE 是数据，不是表头
        g = Grid(cells=[
            Cell("", 0, 0), Cell("Benchmark", 0, 1), Cell("# Shots", 0, 2),
            Cell("V1", 0, 3), Cell("V2", 0, 4), Cell("V3", 0, 5),
            Cell("", 1, 0), Cell("", 1, 1), Cell("", 1, 2),
            Cell("Base", 1, 3), Cell("Base", 1, 4), Cell("Base", 1, 5),
            Cell("", 2, 0), Cell("Architecture", 2, 1), Cell("-", 2, 2),
            Cell("MoE", 2, 3), Cell("MoE", 2, 4), Cell("MoE", 2, 5),
        ], rows_hint=3, cols_hint=6)
        self.assertEqual(trim_structure_header_rows(g, 3), 2)

        self.assertEqual(normalize_structure_text("MDE/s1"), "MDE/s")
        self.assertEqual(normalize_structure_text("FPS2"), "FPS")
        self.assertEqual(normalize_structure_text("Density / g/m³"), "Density")
        self.assertEqual(normalize_structure_text("Variable Names(units)"),
                         "Variable Names (units)")

        # 财务页眉：公司名/单位之后才是 Year Ended + 年份
        f = Grid(cells=[
            Cell("ACME CORP", 0, 0), Cell("ACME CORP", 0, 1),
            Cell("Year Ended December 31,", 1, 0), Cell("Year Ended December 31,", 1, 1),
            Cell("2015", 2, 0), Cell("2016", 2, 1), Cell("2017", 2, 2),
        ], rows_hint=3, cols_hint=3)
        self.assertEqual(structure_header_start(f, 3), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
