# -*- coding: utf-8 -*-
"""键值格：一格写成“字段名 + 值”（Variables 块常见），值要按字段切出来。

依据：表单/键值表的通行读法是 label→value 配对（label 与 value 同格或相邻格），
不是“再选一个格子”；同格时按“尾部金额/数字”切，切出来的仍是原文子串，可复核。
"""

from .text_ops import norm_key as _norm
import re

_NUM_TAIL = re.compile(r"^(.*?)([$¥€£]?\s*[-−]?[\d][\d,\.]*\s*%?)\s*$")
_PREFIX = re.compile(r"^(请|从|在|按|计算|提取|给出|列出|求|填写)")
_TAIL = re.compile(r"(对应的值|的值|是多少|为多少|。|？|\?)+$")


def _field_of(q):
    s = (q or "").strip()
    for sep in ("：", ":"):
        if sep in s:
            s = s.rsplit(sep, 1)[1]
    s = _TAIL.sub("", s.strip())
    s = re.sub(r"^[“\"']|[”\"']$", "", s.strip())
    return s.strip()




def _cover(a, b):
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    if na in nb or nb in na:
        return 1.0
    ga = {na[i:i + 2] for i in range(len(na) - 1)} or {na}
    gb = {nb[i:i + 2] for i in range(len(nb) - 1)} or {nb}
    return len(ga & gb) / max(1, len(ga))


def solve(item, model):
    """返回 (dec, out) 或 None。只在“字段名 + 值”同格时生效。

    只在“单字段提取”问法上接：出现 计算/行/列/排名 的一律不接——
    那些题要的是主表里的位置，kvq 抢答会把 725/727 这类题带到键值块上。
    """
    q = item.get("question") or ""
    if not re.search(r"提取|对应的值|的值|是多少", q):
        return None
    if re.search(r"计算|第\s*[一二三四五六七八九十\d]+\s*名|排名|行|列", q):
        return None
    if model.width > 10:      # 键值块是窄表；12 列以上是主表，主表交给 pick
        return None
    field = _field_of(q)
    if len(_norm(field)) < 8:
        return None
    for r in range(max(0, model.he), len(model.rows)):
        for c in range(model.width):
            t = (model.text(r, c) or "").strip()
            if not t or len(t) > 60 or "\n" in t:
                continue
            m = _NUM_TAIL.match(t)
            if not m:
                continue
            label, val = m.group(1).strip(" :："), m.group(2).strip()
            if len(_norm(label)) < 8 or not re.search(r"\d", val):
                continue
            # "… Total expenses for Outcome 1" 的尾巴 1 是编号，不是值：
            # 前面只有一个空格、又不是金额/百分数这类有格式的数，就不当值切。
            # 注意 group2 里带了 \s*，要先跳掉前导空格再取真正的分隔符。
            raw2 = t[m.start(2):m.end(2)]
            vstart = m.start(2) + (len(raw2) - len(raw2.lstrip()))
            sep = t[vstart - 1:vstart]
            if sep in (" ", "\u3000") and not re.search(r"[,，.%$¥€£]", val) \
                    and re.search(r"[A-Za-z]$", label):
                continue
            if _cover(label, field) < 0.75:
                continue
            dec = {"type": "kv", "subs": [], "notes": ["via:kv_tail"]}
            out = {"value": val, "trace": [{"r": r, "c": c, "raw": val}]}
            return dec, out
    return None
