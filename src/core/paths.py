# -*- coding: utf-8 -*-
"""项目路径唯一入口（开源版）。

所有目录都从仓库位置推导，可用环境变量覆盖：
  TABLE_DATA_ROOT   赛题数据目录（默认 <repo>/data，内含 files/ 与 tests.xlsx）
  EXCEL_USE_ROOT    产物目录（默认 <repo>）
"""
import os

_SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # <repo>/src
REPO_ROOT = os.path.dirname(_SRC)

PROJECT_ROOT = os.environ.get("EXCEL_USE_ROOT") or REPO_ROOT
PROJ = PROJECT_ROOT        # 兼容旧模块的命名
DATA_ROOT = os.environ.get("TABLE_DATA_ROOT") or os.path.join(REPO_ROOT, "data")
FILES = os.path.join(DATA_ROOT, "files")
TESTS = os.path.join(DATA_ROOT, "tests.xlsx")
OUT_DIR = os.path.join(PROJECT_ROOT, "out")
CACHE = os.path.join(PROJECT_ROOT, "cache")
READ_CACHE = os.path.join(CACHE, "read")
