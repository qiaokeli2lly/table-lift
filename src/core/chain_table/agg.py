# -*- coding: utf-8 -*-
"""统计/枚举层：在扁平表上做“行计数、列枚举、数值阈值筛选”。

全部由代码判定，模型只在代码判不了时指位置；不允许模型给数字。
会计口径：合计/小计行是汇总，不是明细条目，计数时默认剔除。
"""
import re
from .flat import sections, section_items, col_names, parse_num, is_divider

_AGG_WORDS = ("合计", "总计", "小计", "总额")


def _norm(s):
    return re.sub(r"[\s：:，,。？?（）()\"'“”]+", "", str(s or "")).lower()


def _clean_label(text):
    return re.sub(r"^(其中|减[:：]|加[:：])", "", (text or "").strip())


def items_of(grid, rows, he, width, label):
    """分区下的明细行；label 为空表示全表。"""
    items = section_items(rows, he, width, label) if label else [r for _t, it in sections(rows, he, width) for r in it]
    return [r for r in items if (r.label or "").strip()]


def count_items(grid, rows, he, width, label="", exclude_aggregate=True):
    """某个分区/整表有多少个条目。返回值 (数量, 条目名列表)。"""
    items = items_of(grid, rows, he, width, label)
    names = [_clean_label(r.label) for r in items]
    if exclude_aggregate:
        keep = [(r, n) for r, n in zip(items, names) if not any(w in n for w in _AGG_WORDS)]
    else:
        keep = list(zip(items, names))
    return len(keep), [n for _r, n in keep]


def resolve_col(names, key):
    """在列名表里找最匹配 key 的列号。完全相等 > 包含（双向）> 逐字重合。"""
    k = _norm(key)
    if not k:
        return None
    exact = [c for c, n in names.items() if _norm(n) == k]
    if exact:
        return exact[0]
    cont = [c for c, n in names.items() if k in _norm(n) or _norm(n) in k]
    if cont:
        return cont[0]
    best, score = None, 0
    for c, n in names.items():
        nn = _norm(n)
        s = sum(1 for ch in set(k) if ch in nn)
        if s > score:
            best, score = c, s
    return best if score >= max(2, len(set(k)) // 2) else None


def match_rows(rows, he, width, term, col=None, exact_first=True):
    """返回提到 term 的数据行；col 给定时只看该列。"""
    t = _norm(term)
    if not t:
        return []
    cands = [r for r in rows[he + 1:] if r.cells and not is_divider(r, width)]
    def hit(r, mode):
        vals = [r.cells.get(col, "")] if col is not None else list(r.cells.values())
        for v in vals:
            n = _norm(v)
            if mode == "eq" and n == t:
                return True
            if mode == "in" and t in n:
                return True
        return False
    if exact_first:
        got = [r for r in cands if hit(r, "eq")]
        if got:
            return got
    return [r for r in cands if hit(r, "in")]


def distinct_values(rows, he, width, col, term=None, term_col=None, drop_agg=False):
    """某列去重（保持出现顺序），可按 term 先筛行。"""
    data = match_rows(rows, he, width, term, term_col) if term else [r for r in rows[he + 1:] if r.cells and not is_divider(r, width)]
    out = []
    for r in data:
        v = (r.cells.get(col) or "").strip()
        if not v or v in out:
            continue
        if drop_agg and any(w in v for w in _AGG_WORDS):
            continue
        out.append(v)
    return out


_OPS = {
    "大于": ">", "超过": ">", "高于": ">", "多于": ">", ">": ">",
    "小于": "<", "低于": "<", "少于": "<", "<": "<",
    "不低于": ">=", "不少于": ">=", "≥": ">=", ">=": ">=", "以上": ">=",
    "不高于": "<=", "不超过": "<=", "≤": "<=", "<=": "<=",
}


def numeric_filter(rows, he, width, col, op, threshold, term=None, term_col=None):
    """某列满足数值条件的行；返回 (行列表, 值列表)。"""
    data = match_rows(rows, he, width, term, term_col) if term else [r for r in rows[he + 1:] if r.cells and not is_divider(r, width)]
    keep, vals = [], []
    for r in data:
        v = parse_num(r.cells.get(col) if col is not None else "")
        if v is None:
            continue
        ok = {">": v > threshold, "<": v < threshold, ">=": v >= threshold, "<=": v <= threshold}[op]
        if ok:
            keep.append(r)
            vals.append(v)
    return keep, vals


def parse_comparison(question):
    """从问句里抽 (op, 阈值, 其余文字)。没找到返回 None。"""
    m = re.search(r"(不低于|不少于|不高于|不超过|大于|超过|高于|多于|小于|低于|少于|≥|≤|>=|<=)[^\d\-]{0,6}(-?\d+(?:\.\d+)?)\s*(%?)", question)
    if not m:
        return None
    word, num, pct = m.group(1), float(m.group(2)), m.group(3)
    if pct:
        num = num  # 阈值按百分数原值比较（表里也是百分数数字）
    rest = (question[: m.start()] + question[m.end():]).strip(" ，,？?的")
    return _OPS.get(word, ">"), num, rest
