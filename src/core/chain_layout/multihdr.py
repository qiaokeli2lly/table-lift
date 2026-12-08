# -*- coding: utf-8 -*-
"""多级表头折叠：把顶部几行表头按列堆成列路径。

问题在哪
    091 的三级表头是 `Predicted` → `Count/Overall Percent/Row Percent/Column Percent`
    → `Fail|Pass`×4。模型把整张表按 9 列摊平输出，于是表头也变成了 3 行数据：
        ['', '', '', 'Predicted', '', '', '', '', '']
        ['', 'Count', '', 'Overall', 'Percent', 'Row Percent', '', 'Column Percent', '']
        ['Actual', 'Fail', 'Pass', 'Fail', 'Pass', 'Fail', 'Pass', 'Fail', 'Pass']
    `Overall` 和 `Percent` 本来是同一个合并格里的两行字，被拆到了相邻两列。

判据（全部来自 geom 每行的 edges，不猜词、不调模型）
    `geom.table()["rows"][i]["edges"]` 是**该行自己的格线位置**：
      合并格里没有竖线，边界就消失，格数变少。
      091 行1 是 6 条边 / 5 格，行2 是 10 条边 / 9 格 —— 一眼看出行1 有 4 处合并。
    于是：按该行的格线切出每一格 -> 算出这格横跨哪几个全局列 ->
      模型在这几列上给出了 k 个词就拼起来（`Overall` + `Percent` -> `Overall Percent`），
      只给了 1 个词就把这 1 个词铺满这几列（`Count` 铺到 Fail/Pass 两列）。

三条门限
    1. 行数必须与 geom 完全对上，否则本表不是 geom 能看清的；
    2. 表头行 = 从第 0 行起、整行没有任何可解析数字的连续行；
    3. 横跨全表（>= 列数-1）的格视为表级维度标题（`Predicted`），不进列路径。
"""
import re

_NUM = re.compile(r"^[\s\-–—]?[$¥€£]?\s*\(?-?[\d.,]+\)?\s*%?$")


def _is_num(x):
    s = str(x or "").strip()
    return bool(s) and bool(_NUM.match(s))


def head_count(rows):
    """顶部连续"整行没有可解析数字"的行数。0 表示第一行就是数据。"""
    n = 0
    for r in rows:
        if any(_is_num(v) for v in r):
            break
        n += 1
    return n


def fold(sec, gtab):
    """返回 (paths, nhdr) 或 None。paths[i] 是第 i 列的列路径（自上而下）。"""
    rows = sec.get("rows") or []
    g = (gtab or {}).get("rows") or []
    gedges = (gtab or {}).get("edges") or []
    if not rows or not g or len(g) != len(rows):
        return None
    ncol = len(gedges) - 1
    if ncol < 2:
        return None
    nh = head_count(rows)
    if nh < 1 or nh >= len(rows):
        return None

    paths = [[] for _ in range(ncol)]
    for i in range(nh):
        re = g[i].get("edges") or []
        if len(re) != g[i].get("cells", 0) + 1 or len(re) < 2:
            return None
        # 模型这一行摊平出来的 9 个值
        vals = [str(v).strip() for v in rows[i]] + [""] * max(0, ncol - len(rows[i]))
        for j in range(len(re) - 1):
            x0, x1 = re[j], re[j + 1]
            # 这格横跨哪几个全局列
            cs = [c for c in range(ncol)
                  if gedges[c] >= x0 - 3 and gedges[c + 1] <= x1 + 3]
            if not cs:
                continue
            if len(cs) >= ncol - 1:
                continue                      # 横跨全表 = 表级标题，不进路径
            got = [v for v in (vals[c] for c in cs) if v]
            if not got:
                continue
            txt = " ".join(got) if len(got) > 1 else got[0]
            for c in cs:
                paths[c].append(txt)
    if not any(paths):
        return None
    return paths, nh
