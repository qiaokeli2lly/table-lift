# -*- coding: utf-8 -*-
"""statement 通用财报工具的回归测试。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.chain_table.grid import Cell, Grid
from core.chain_table import statement as st


def make_grid(rows):
    cells = []
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if str(v).strip():
                cells.append(Cell(text=str(v), row=r, col=c))
    return Grid(cells=cells, caption="test", source="test")


class StatementTest(unittest.TestCase):
    def test_period_columns_and_sections(self):
        g = make_grid([
            ["项目", "附注", "本期金额", "上期金额"],
            ["流动资产：", "", "", ""],
            ["货币资金", "", "100", "90"],
            ["应收票据", "", "", "8"],
            ["应收账款", "", "30", "20"],
            ["流动资产合计", "", "130", "118"],
            ["非流动资产：", "", "", ""],
            ["固定资产", "", "500", "480"],
            ["长期股权投资", "", "40", "35"],
            ["非流动资产合计", "", "540", "515"],
        ])
        cols = st.period_columns(g)
        self.assertEqual((cols["current"], cols["prior"]), (2, 3))
        self.assertEqual(st.count_items(g, "流动资产"), 2)   # 本期和上期都非空
        self.assertEqual(st.count_items(g, "非流动资产"), 2)
        self.assertEqual(st.section_values(g, "流动资产", "prior"), [90, 8, 20])
        self.assertEqual(st.section_values(g, "非流动资产", "current"), [500, 40])
        self.assertEqual(st.section_bounds(g, "流动资产"), (1, 5))

    def test_row_value_blank_zero_and_alias(self):
        g = make_grid([
            ["项目", "附注", "期末余额", "上期期末余额"],
            ["应收账款", "", "10", "12"],
            ["应收票据", "", "", ""],
            ["其他应收款", "", "3", "4"],
        ])
        self.assertEqual(st.row_value(g, "应收账款", "prior"), 12)
        self.assertEqual(st.row_value(g, "应收票据", "current", blank_zero=True), 0)
        self.assertEqual(st.row_value(g, "其他应收款项", "current"), 3)
        self.assertEqual(st.fmt_amount(161613200), "161,613,200.00")

    def test_minority_interest_when_ocr_drops_parent_row(self):
        g = make_grid([
            ["项目", "附注", "期末余额", "上期期末余额"],
            ["股东权益：", "", "", ""],
            ["未分配利润", "", "85", "80"],
            ["归属于母公司股东权益合计", "", "15", "12"],
            ["少数股东权益", "", "100", "92"],
            ["股东权益合计", "", "", ""],
            ["负债合计", "", "0", "0"],
            ["负债和股东权益总计", "", "100", "92"],
        ])
        # OCR 把“少数股东权益”的值贴成股东权益合计；上一行 15 才是少数股东权益
        self.assertEqual(st.minority_interest(g), 15)

    def test_management_expense_back_calculation(self):
        g = make_grid([
            ["项目", "附注", "本期金额", "上期金额"],
            ["一、营业总收入", "", "1000", "900"],
            ["减：营业成本", "", "600", "500"],
            ["税金及附加", "", "10", "9"],
            ["销售费用", "", "20", "18"],
            ["管理费用", "", "0", "0"],
            ["研发费用", "", "10", "8"],
            ["财务费用", "", "-5", "-4"],
            ["加：其他收益", "", "2", "1"],
            ["投资收益", "", "8", "7"],
            ["公允价值变动收益", "", "3", "2"],
            ["信用减值损失", "", "-4", "-3"],
            ["资产减值损失", "", "-6", "-5"],
            ["资产处置收益", "", "1", "1"],
            ["二、营业利润", "", "299", "269"],
        ])
        # 其他项带符号合计 369，营业利润 299，管理费用应为 70
        self.assertEqual(round(st._profit_value(g, "管理费用", "current"), 2), 70)
        # 上期同式：372-269=103
        self.assertEqual(round(st._profit_value(g, "管理费用", "prior"), 2), 103)


if __name__ == "__main__":
    unittest.main()
