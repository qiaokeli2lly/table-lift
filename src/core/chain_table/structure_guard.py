# -*- coding: utf-8 -*-
"""结构答案的不变量守卫。

只做三件事：
1. row/col/span 越界的 cell 裁到表内，裁完为空则丢弃；
2. 局部结构题只保留题目要求范围内的 cell（前 N 行/前 N 列/第一行/第一列）；
3. 合并区域不允许互相覆盖；发生冲突时保留先出现的左上角 cell，丢弃后面的。

它不生成答案，也不依赖题号/文件名；所有结构题输出统一过这一层。
"""
import re

_CN = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5,
       "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _n(token):
    if str(token).isdigit():
        return int(token)
    return _CN.get(token)


def partial_scope(question):
    """返回 (rows_n, cols_n)，None 表示该维度不限；与 families.parse_partial_range 同义。"""
    q = question or ""
    rows_n = cols_n = None
    m = re.search(r"前\s*([0-9]+|[一二两三四五六七八九十])\s*行", q)
    if m:
        rows_n = _n(m.group(1))
    elif re.search(r"(第一行|首行)", q):
        rows_n = 1
    m = re.search(r"前\s*([0-9]+|[一二两三四五六七八九十])\s*列", q)
    if m:
        cols_n = _n(m.group(1))
    elif re.search(r"(第一列|首列)", q):
        cols_n = 1
    return rows_n, cols_n


def _int(v, default=None):
    try:
        return int(v)
    except Exception:
        return default


def sanitize(payload, question=""):
    """返回结构合法且不重叠的 payload；原 payload 不被修改。"""
    if not isinstance(payload, dict):
        return payload
    d = dict(payload)
    cells = d.get("cells")
    if not isinstance(cells, list):
        return d

    rows_n, cols_n = partial_scope(question)
    fixed = []
    for c in cells:
        if not isinstance(c, dict):
            continue
        r, col = _int(c.get("row")), _int(c.get("col"))
        rs, cs = _int(c.get("rowspan"), 1), _int(c.get("colspan"), 1)
        if r is None or col is None or rs is None or cs is None:
            continue
        if r < 0 or col < 0 or rs < 1 or cs < 1:
            continue
        fixed.append({"text": str(c.get("text") or ""), "row": r, "col": col,
                      "rowspan": rs, "colspan": cs})

    R = _int(d.get("row_count"), 0) or 0
    C = _int(d.get("col_count"), 0) or 0
    if fixed and (R <= 0 or C <= 0):
        R = max(R, max(x["row"] + x["rowspan"] for x in fixed))
        C = max(C, max(x["col"] + x["colspan"] for x in fixed))
    R, C = max(R, 0), max(C, 0)
    # 有些图片表头以 1 为列原点且没有第 0 列，官方 col_count 仍按叶子列数计。
    # 此时最后一个叶列坐标会等于 C，允许它落在右边界上，但输出仍保留 C。
    C_clip = C
    if fixed and C and all(x["col"] >= 1 for x in fixed):
        max_right = max(x["col"] + x["colspan"] for x in fixed)
        if max_right == C + 1:
            C_clip = max_right

    # 局部题：只保留左上角落在要求范围内的真实 cell。
    # “前两行和第一列”是并集：row 在范围内 或 col 在范围内。
    if rows_n is not None or cols_n is not None:
        def in_scope(x):
            if rows_n is not None and cols_n is not None:
                return x["row"] < rows_n or x["col"] < cols_n
            if rows_n is not None:
                return x["row"] < rows_n
            return x["col"] < cols_n
        fixed = [x for x in fixed if in_scope(x)]

    # 越界裁剪；冲突时保留先出现的左上角。
    cover = set()
    kept = []
    for x in fixed:
        r, col = x["row"], x["col"]
        rs = min(x["rowspan"], R - r) if R else x["rowspan"]
        cs = min(x["colspan"], C_clip - col) if C_clip else x["colspan"]
        if rs < 1 or cs < 1:
            continue
        x["rowspan"], x["colspan"] = rs, cs
        area = {(rr, cc) for rr in range(r, r + rs) for cc in range(col, col + cs)}
        if area & cover:
            continue
        cover |= area
        kept.append(x)

    d["row_count"], d["col_count"] = R, C
    d["cells"] = kept
    return d


def check(payload, question=""):
    """返回问题列表；空列表表示结构不变量通过。"""
    d = sanitize(payload, question)
    out = []
    R, C = d.get("row_count"), d.get("col_count")
    if not isinstance(R, int) or not isinstance(C, int) or R < 0 or C < 0:
        out.append("BAD_COUNTS")
    cover = set()
    for c in d.get("cells") or []:
        r, col, rs, cs = c["row"], c["col"], c["rowspan"], c["colspan"]
        if r < 0 or col < 0 or rs < 1 or cs < 1 or r + rs > R or col + cs > C:
            out.append("OUT_OF_BOUNDS:%s,%s" % (r, col))
        area = {(rr, cc) for rr in range(r, r + rs) for cc in range(col, col + cs)}
        if area & cover:
            out.append("OVERLAP:%s,%s" % (r, col))
        cover |= area
    return out
