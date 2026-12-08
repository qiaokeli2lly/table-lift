# -*- coding: utf-8 -*-
"""兼容层：旧模块用 `from ..shared.paths import PROJ`，统一指向仓库根。

真正的路径定义在 `core/paths.py`，这里只做转出，避免两套算法漂移。
"""
from ..paths import PROJECT_ROOT as PROJ  # noqa: F401
