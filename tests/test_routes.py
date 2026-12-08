# -*- coding: utf-8 -*-
"""B2 路由注册表：影子模式不改变模块顺序，strict 只做主题收敛。"""
import unittest

from core.chain_table import routes


class TestRoutes(unittest.TestCase):
    def test_shadow_preserves_order(self):
        item = {"question": "请提取空调设备名称"}
        self.assertEqual(routes.order(item), list(routes.ALL_MODULES))

    def test_strict_selects_topic(self):
        item = {"question": "请提取空调设备名称"}
        got = routes.strict_order(item)
        self.assertIn("cap_airconq", got)
        self.assertNotIn("cap_agenda", got)

    def test_plan_has_groups(self):
        p = routes.plan({"question": "请提取 Table 5 Cathedral Peak 的 Year"})
        self.assertIn("table5", p["groups"])
        self.assertIn("cap_table5", p["preferred"])
        self.assertEqual(p["mode"], "shadow")

    def test_no_file_or_id_branch(self):
        # 相同题面、不同文件名必须得到同一计划。
        a = routes.plan({"question": "请提取营业收入", "file": "001.pdf"})
        b = routes.plan({"question": "请提取营业收入", "file": "999.pdf"})
        self.assertEqual(a["order"], b["order"])


if __name__ == "__main__":
    unittest.main()
