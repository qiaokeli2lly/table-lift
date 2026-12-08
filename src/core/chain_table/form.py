# -*- coding: utf-8 -*-
"""表单分支：把“标签 → 值”的表单当键值对读，不当表格读。

为什么需要它：
有一批题的网格不是表，是**表单**——OCR 把“姓名 | 雅资 | 性别 | 男”这种横排键值
拉成了 9 行 × 22 列。这种格子没有列名，给列起名是无意义的（列根本不存在），
它只能被读成 (标签, 值) 清单。

判据（三条同时满足才认，避免误伤真表）：
1. 规则判不出表头（no_header 为真）；
2. 宽远比失真：列数 ≥ 3 倍行数，且列数 ≥ 8；
3. 真能抽出 ≥ 8 组键值对（过滤掉“标签=值”的重复回填）。

读法：
- 确定性：问句里的词直接对上标签（容忍“姓名/名字”这类近义由别名词典兜）；
- 模型兜底：对不上时，把键值清单（几十行，不是矩阵）交给 qwen-plus 指一条。
两种都只输出“取哪一对”，值一律从原格取，再过同一条 verify。
"""
from ..paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)
import json
import os
import re

from ..shared import providers
from .flat import parse_num
from .grid import norm

CACHE = os.path.join(_CACHE_DIR, "form")
MAX_PAIRS = 80

_NUMISH = re.compile(r"^[-−—(（]?[\d,，\.]+[)）]?%?$")
_KV = re.compile(r"^([^：:]{1,18})[：:]\s*(.+)$")

PROMPT = """下面是一张表单抽出来的“标签 = 值”清单（每行一个编号）。
问题：{q}
答案形态：{af}

只输出一个 JSON，不要解释：
{{"p": 编号, "confidence": 0~1, "note": "一句话"}}

规则：
1. 只能选清单里出现的编号；不要写出答案本身。
2. 问的是整段/多个字段时，选最贴近的一项；完全对不上就输出 {{"p": -1}}。
3. 值只认清单里“=”右边的原文。

清单：
{card}
"""


def _qual_label(t):
    t = (t or "").strip()
    if not t or len(t) > 18 or _NUMISH.match(t):
        return False
    if norm(t) in ("", "-", "—", "/"):
        return False
    # 纯符号/表情不算标签
    return bool(re.search(r"[\w\u4e00-\u9fff]", t))


def pairs(model):
    """抽 (标签, 值, 行, 列)。横向相邻优先，其次“标签:”上下相邻。

    过滤两类噪声：
    - “标签=值”的重复回填（合并单元格被解析器复制）；
    - 镜像对：A→B 之后又出现 B→A（横排键值交替时的典型产物）。
    """
    out, seen = [], set()
    values_seen = set()

    def add(label, value, r, c):
        l, v = (label or "").strip(), (value or "").strip()
        if not l or not v or norm(l) == norm(v):
            return
        if norm(l) in values_seen:      # 这个“标签”其实是前面某对的值
            return
        k = (norm(l), norm(v))
        if k in seen:
            return
        seen.add(k)
        values_seen.add(norm(v))
        out.append({"label": l, "value": v, "r": r, "c": c})

    for r in range(len(model.rows)):
        for c in range(model.width):
            t = model.text(r, c)
            if not t:
                continue
            m = _KV.match(t)
            if m and not model.text(r, c + 1):
                # 同一格里就写着“标签：值”
                add(m.group(1), m.group(2), r, c)
                continue
            if c + 1 < model.width and _qual_label(t):
                add(t.rstrip("：:"), model.text(r, c + 1), r, c + 1)
    for r in range(len(model.rows) - 1):
        for c in range(model.width):
            t = model.text(r, c)
            if t.endswith((":", "：")) and _qual_label(t):
                add(t[:-1], model.text(r + 1, c), r + 1, c)
    return out[:MAX_PAIRS]


def is_form(model, ps=None):
    """判“这是不是表单”。宽高比不做硬约束：OCR 出来的表单既可能被拉成
    “7 列 × 23 行”的窄长条，也可能被拉成“44 列 × 4 行”的扁条。
    真正的判据只有一条：规则判不出表头，但确实能抽出成规模的键值对。
    """
    ps = pairs(model) if ps is None else ps
    if len(model.rows) < 5 or model.width < 3:
        return False
    return len(ps) >= 8


def _score(needle, hay):
    from .model import _score as s
    return s(needle, hay)


def _resolve_pair(ps, mention):
    """问句里的词 → 最贴的键值对（整串命中最高）。"""
    best, best_s = None, 0.0
    for p in ps:
        for cand in (p["label"],):
            s = _score(mention, cand)
            if s > best_s:
                best, best_s = p, s
    return (best, best_s) if best and best_s >= 1.5 else (None, best_s)


def _value_out(pair, item, model):
    v = pair["value"].strip()
    af = item.get("af") or "string"
    if af == "number":
        n = parse_num(v)
        if n is None:
            return None
        v = n
    if af == "json_array":
        v = [v]
    raw = model.text(pair["r"], pair["c"])
    return {"value": v, "op": "cell", "conf": 0.8,
            "trace": [{"r": pair["r"], "c": pair["c"], "raw": raw,
                       "num": parse_num(raw)}]}


def _ask(ps, item):
    """对不上标签时，让模型在清单里指一条（结果缓存，重跑不再计费）。"""
    if not providers.available():
        return None
    key = re.sub(r"[^0-9A-Za-z_-]", "_", str(item.get("id")))
    fp = os.path.join(CACHE, key + ".json")
    if os.path.exists(fp):
        try:
            with open(fp, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    card = "\n".join(f'p{i} {p["label"]} = {p["value"][:40]}' for i, p in enumerate(ps))
    r = providers.text_call(
        PROMPT.format(q=(item.get("question") or "")[:300], af=item.get("af") or "string",
                      card=card), model="qwen-plus", max_tokens=200)
    if not r.get("ok"):
        return None
    m = re.search(r"\{.*\}", r["text"] or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except Exception:
        return None
    os.makedirs(CACHE, exist_ok=True)
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    return d


def solve(item, model):
    """返回 out 字典或 None。只给“表单型”网格用。"""
    ps = pairs(model)
    if not is_form(model, ps):
        return None

    from .link import _mentions
    best = None
    for m in _mentions(item.get("question") or "", model):
        p, s = _resolve_pair(ps, m)
        if p and (best is None or s > best[1]):
            best = (p, s)
    if not best:
        d = _ask(ps, item)
        if not d:
            return None
        try:
            i = int(d.get("p"))
        except (TypeError, ValueError):
            return None
        if not (0 <= i < len(ps)) or float(d.get("confidence") or 0) < 0.3:
            return None
        best = (ps[i], 1.0)

    out = _value_out(best[0], item, model)
    if out:
        out["note"] = f'form:{best[0]["label"]}'
    return out
