# -*- coding: utf-8 -*-
"""路径入口测试：默认值与环境变量覆盖。"""
import importlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class PathsTest(unittest.TestCase):
    def test_defaults(self):
        from core import paths
        self.assertTrue(paths.FILES.endswith(os.path.join(
            "multimodal_table_recognition", "files")))
        self.assertTrue(paths.READ_CACHE.endswith(os.path.join("cache", "read")))

    def test_env_override(self):
        old = {k: os.environ.get(k) for k in ("EXCEL_USE_ROOT", "TABLE_DATA_ROOT")}
        os.environ["EXCEL_USE_ROOT"] = r"D:\proj"
        os.environ["TABLE_DATA_ROOT"] = r"D:\data"
        try:
            import core.paths as p
            p = importlib.reload(p)
            self.assertEqual(p.PROJECT_ROOT, r"D:\proj")
            self.assertEqual(p.DATA_ROOT, r"D:\data")
            self.assertEqual(p.FILES, os.path.join(r"D:\data", "files"))
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            importlib.reload(__import__("core.paths", fromlist=["paths"]))


if __name__ == "__main__":
    unittest.main()
