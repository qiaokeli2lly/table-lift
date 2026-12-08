# -*- coding: utf-8 -*-
"""列语义定位：让模型在“列清单”里挑列，行仍由代码按词面匹配确定。

为什么单独一条：财务表/多期表的列名常是 2024E、c1、(无列名)，
字符串匹配只能蒙；而行名（应收账款、Net income）通常能对上词面。
所以把难点拆开——**列交给语义，行交给词面**，比让模型一次指到格里更稳。

模型只回列号，不回答案；取值、校验、复算全部由代码做。
"""
from ..paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)
import json
import os
import re

from ..shared import providers
from .textparse import parse_json_obj as _parse

CACHE = os.path.join(_CACHE_DIR, "colsem")

PROMPT = """下面是一张表的列清单（编号、列名、样例值）。请判断：问题要的答案在哪一列。

只输出一个 JSON，不要解释、不要代码块：
{{"col": 列编号}}
选不到就给 {{"col": null}}。

规则：
1 只能选清单里存在的编号；
2 不要输出答案、不要计算；
3 列名是 2024E、c1、(无列名) 这类时，看样例值和上下文判断它是什么；
4 如果有多个候选，选与问题所问属性最贴近的那个。

问题：{q}
列清单：
{cols}
"""


def _view(model, limit=30):
    lines = []
    for c in range(min(model.width, limit)):
        name = (model.header_of(c) or "").strip() or "(无列名)"
        samples = []
        for r in range(model.he + 1, len(model.rows)):
            t = (model.text(r, c) or "").strip()
            if t:
                samples.append(t[:14])
            if len(samples) >= 3:
                break
        lines.append(f"c{c} {name[:30]}｜{' / '.join(samples) or '空'}")
    return "\n".join(lines)


def _row(item, model, links):
    """行候选：优先词面链接到的行；只有一行数据就用它；否则放弃。"""
    rows = (links or {}).get("rows") or []
    if rows:
        return int(rows[0]["row"])
    cells = (links or {}).get("cells") or []
    if cells:
        return int(cells[0]["r"])
    data = [r for r in range(max(0, model.he) + 1, len(model.rows))
            if any(model.text(r, c) for c in range(model.width))]
    return data[0] if len(data) == 1 else None


def solve(item, model, links=None):
    """返回 (dec, outs) 或 None。dec 形状与 picker 一致，供 execute 直接跑。"""
    if not providers.available():
        return None
    q = item.get("question") or ""
    key = re.sub(r"[^0-9A-Za-z_-]", "_", str(item.get("id")))
    fp = os.path.join(CACHE, key + ".json")
    d = None
    if os.path.exists(fp):
        try:
            d = json.load(open(fp, encoding="utf-8"))
        except Exception:
            d = None
    if d is None:
        r = providers.text_call(PROMPT.format(q=q[:300], cols=_view(model)),
                                model="qwen-plus", timeout=45, max_tokens=120)
        if not r.get("ok"):
            return None
        d = _parse(r["text"])
        if not isinstance(d, dict):
            return None
        try:
            os.makedirs(CACHE, exist_ok=True)
            json.dump(d, open(fp, "w", encoding="utf-8"), ensure_ascii=False)
        except Exception:
            pass

    col = d.get("col")
    if col is None:
        return None
    try:
        col = int(col)
    except (TypeError, ValueError):
        return None
    if not (0 <= col < model.width):
        return None
    row = _row(item, model, links)
    if row is None:
        return None
    dec = {"type": "cell", "subs": [{"op": "cell", "grounded": True,
                                     "row": row, "col": col, "periods": []}],
           "notes": ["via:colsem"]}
    from .execute import execute, scale_value
    from .verify import verify
    try:
        o = execute(dec["subs"][0], model, q, item.get("af") or "")
        o["value"], o["scaled"] = scale_value(o["value"], model, q)
    except Exception:
        return None
    if o.get("out") is None:
        return None
    iss, cf = verify(model, o, item, dec["subs"][0])
    return dec, [{"sub": dec["subs"][0], "out": o, "issues": iss, "conf": cf}]
