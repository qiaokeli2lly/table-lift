# -*- coding: utf-8 -*-
"""表格内实体链接（定位行/列标签）。

做法来自 TableReasoner / TableZoomer 的 entity linking：
先用归一化做精确匹配，再用最长公共子序列（LCS）度量重合度，
重合度 >= 0.6 的作为候选；若候选落在多行，视为歧义，不擅自取值。

为什么不用子串包含：'应收账款' 会同时命中 '应收账款融资' '应收账款（合计）'，
子串匹配会把这三行都算命中，然后随机挑一个 —— TabSQLify 的错误归因里
56% 的错就出在选错行。
"""
import re
from .grid import norm

MIN_RATIO = 0.6


def _key(s):
    """归一化：去空白、统一括号、去掉单纯的单位说明。"""
    s = norm(s or "")
    s = s.replace("（", "(").replace("）", ")").replace("：", ":").replace("，", ",")
    s = re.sub(r"\((单位[:：][^)]*)\)", "", s)
    s = re.sub(r"\s+", "", s)
    return s


def lcs_len(a, b):
    """最长公共子序列长度（滚动数组）。"""
    if not a or not b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    prev = [0] * (len(b) + 1)
    for ch in a:
        cur = [0]
        for j, cb in enumerate(b, 1):
            cur.append(prev[j - 1] + 1 if ch == cb else max(prev[j], cur[j - 1]))
        prev = cur
    return prev[-1]


def overlap(a, b):
    """重合度：LCS / 较长串长度。完全一致=1，'应收账款' vs '应收账款融资'=0.6。"""
    a, b = _key(a), _key(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return lcs_len(a, b) / max(len(a), len(b))


def _split_variants(field):
    """'课程代码/Course Code' 这类双语标签拆开分别匹配。"""
    out = [field]
    for sep in ("/", "|", "／"):
        if sep in field:
            out += [p.strip() for p in field.split(sep) if p.strip()]
    # 括号里的英文/中文补充说明
    m = re.match(r"^(.*?)[（(](.*?)[）)]$", field.strip())
    if m:
        out += [m.group(1).strip(), m.group(2).strip()]
    seen, uniq = set(), []
    for v in out:
        k = _key(v)
        if k and k not in seen:
            seen.add(k)
            uniq.append(v)
    return uniq


def anchors(grid, field, min_ratio=MIN_RATIO):
    """返回 [(score, kind, cell)]，按分数降序；同分多行 = 歧义。

    只对"标签区"（每行/每列的锚点格）做匹配，不含被合并覆盖的重复格。
    """
    best = {}
    for v in _split_variants(field):
        for cell in grid.cells:
            t = (cell.text or "").strip()
            if not t:
                continue
            r = overlap(v, t)
            if r < min_ratio:
                continue
            key = (cell.row, cell.col)
            kind = "exact" if r >= 0.999 else "lcs"
            if key not in best or (r, kind == "exact") > (best[key][0], best[key][1] == "exact"):
                best[key] = (r, kind, cell)
    out = [(s, k, c) for s, k, c in best.values()]
    out.sort(key=lambda x: (-x[0], x[2].row, x[2].col))
    return out


def anchor_rows(ans):
    """命中的不同行数：>1 说明这个标签在表里不唯一。"""
    return len({c.row for _, _, c in ans})
