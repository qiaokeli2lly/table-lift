# -*- coding: utf-8 -*-
"""table_ops 公共访问层测试：缓存优先、缺失回退、空 item 不炸。"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.chain_table import table_ops  # noqa: E402


class GridsForTest(unittest.TestCase):
    def test_cache_hit_does_not_rebuild(self):
        with mock.patch("core.chain_table.pipe_cache.load", return_value=(["cached"], {})) as load:
            with mock.patch("core.chain_table.pipeline_v2.ensure_grids") as build:
                self.assertEqual(table_ops.grids_for({"file": "x.png"}), ["cached"])
                load.assert_called_once_with("x.png")
                build.assert_not_called()

    def test_cache_miss_rebuilds(self):
        with mock.patch("core.chain_table.pipe_cache.load", return_value=([], {})):
            with mock.patch("core.chain_table.pipeline_v2.ensure_grids", return_value=(["built"], {})) as build:
                self.assertEqual(table_ops.grids_for({"file": "x.png"}), ["built"])
                build.assert_called_once_with("x.png")

    def test_empty_item_uses_empty_name(self):
        with mock.patch("core.chain_table.pipe_cache.load", return_value=([], {})) as load:
            with mock.patch("core.chain_table.pipeline_v2.ensure_grids", return_value=([], {})):
                table_ops.grids_for({})
                load.assert_called_once_with("")


if __name__ == "__main__":
    unittest.main()
