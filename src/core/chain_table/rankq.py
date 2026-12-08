# -*- coding: utf-8 -*-
"""排名题算子：先按某列的值筛行，再按排名列取第 k 名，最后取目标列。

依据（五步第三步）：表问答的通行拆法是「filter → sort/limit → project」，
对应 TAPAS/TAPEX 的选格 + 算子组合；排名表（Ranking/School/District）
在数据表里就是 `WHERE district = N ORDER BY rank LIMIT 1 OFFSET k-1`。

模型仍负责“哪一列是学校/分数”（它擅长列语义），行由代码按结构算，
不让模型数行——017 的 167 就是模型数错行、critic 又看不出谁对。
"""
import re

_RANK = re.compile(r"第\s*([一二三四五六七八九十两\d]+)\s*名")
_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
       "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _norm(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def kth(q):
    m = _RANK.search(q)
    if not m:
        return None
    s = m.group(1)
    if s.isdigit():
        return int(s)
    if s in _CN:
        return _CN[s]
    if s.startswith("十") and len(s) == 2 and s[1] in _CN:
        return 10 + _CN[s[1]]
    return None


def group_col(model, q):
    """题面里的分组值（'District 2' 的 '2'）落在哪一列：短值、整格相等、出现在题面。"""
    qn = _norm(q)
    best = (None, None, 0)
    for c in range(model.width):
        vals = set()
        for r in range(model.he + 1, len(model.rows)):
            t = model.text(r, c).strip()
            if t and len(t) <= 6:
                vals.add(t)
        for v in vals:
            vn = _norm(v)
            if not vn:
                continue
            # 值必须是独立出现的（'2' 不能命中 '2012'）
            if not re.search(r"(?<![\d.])%s(?![\d.])" % re.escape(vn), qn):
                continue
            # 该值出现的行数越多越像分组列；列名里带该值也算（District 1/2）
            n = sum(1 for r in range(model.he + 1, len(model.rows))
                    if _norm(model.text(r, c)) == vn)
            name = _norm(model.header_of(c))
            if vn and vn in name:
                n += 1
            if n > best[2]:
                best = (c, v, n)
    return best[0], best[1]


def rank_col(model, rows):
    """排名列：在这些行里取值恰好是 1..n（升序、不重）的数值列。"""
    for c in range(model.width):
        nums = []
        ok = True
        for r in rows:
            t = model.text(r, c).strip().rstrip(".、")
            try:
                v = int(float(t))
            except (TypeError, ValueError):
                ok = False
                break
            nums.append(v)
        if ok and nums and nums[0] == 1 and nums == list(range(1, len(nums) + 1)):
            return c
    return None


def solve(model, q, out_col):
    """返回 {'row','value','where_col','where_value','rank_col','k'} 或 None。"""
    k = kth(q)
    if k is None or out_col is None:
        return None
    wc, wv = group_col(model, q)
    if wc is None:
        return None
    rows = [r for r in range(model.he + 1, len(model.rows))
            if _norm(model.text(r, wc)) == _norm(wv)]
    if len(rows) < k:
        return None
    rc = rank_col(model, rows)
    if rc is None:
        rows_sorted = rows
    else:
        rows_sorted = sorted(rows, key=lambda r: float(str(model.text(r, rc)).rstrip(".、") or 0))
    r = rows_sorted[k - 1]
    val = (model.text(r, out_col) or "").strip()
    if not val:
        return None
    return {"row": r, "value": val, "where_col": wc, "where_value": wv,
            "rank_col": rc, "k": k}
