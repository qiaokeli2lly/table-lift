# -*- coding: utf-8 -*-
"""选表：一题的多个 grid 里挑出该答的那一张。

从 pipeline_v2 抽出，为的是断掉 triage <-> pipeline_v2 的环：
triage 的调试入口要用它，而 pipeline_v2 本来就依赖 triage 做分诊，
两者直接互相 import 会形成循环。

规则：有表名提示按提示，没有按主表；一页多表且题面字段能落到另一张
表上时，只有分数明显更高才换（table_select）。
"""
from .table_select import select_table


def scope(item, grids):
    """步骤 0：选表。"""
    if not grids:
        return None
    return select_table(item, grids)
