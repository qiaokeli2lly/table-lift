# -*- coding: utf-8 -*-
"""别名词典：问句里的说法 ↔ 表里的列名。

用途单一且受限：只在 link 完全没命中（该词被记为 ungrounded）时查一次，
把“问句里的叫法”换成“表里真实列名”，再去列名表里找。
因此它不可能覆盖或改变 608 已有的链接结果。

来源：模型定位成功时自动学到（picker 调 learn），也可人工补。
存放：cache/aliases.json
  {"营业收入": {"营业总收入": 3, "营业收入": 1}}
"""
from ..paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)
import json
import os
import re

FP = os.path.join(_CACHE_DIR, "aliases.json")
_CACHE = None

_PUNCT = re.compile(r"[\s，,。.？?！!：:；;、（）()【】\[\]\"'“”‘’]+")


def _norm(s):
    return _PUNCT.sub("", str(s or "")).lower()


def load():
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    try:
        with open(FP, encoding="utf-8") as f:
            d = json.load(f)
        _CACHE = d if isinstance(d, dict) else {}
    except Exception:
        _CACHE = {}
    return _CACHE


def save(d=None):
    d = load() if d is None else d
    os.makedirs(os.path.dirname(FP), exist_ok=True)
    with open(FP, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1, sort_keys=True)


def lookup(phrase):
    """问句说法 → 候选列名（按被验证过的次数降序）。"""
    k = _norm(phrase)
    if len(k) < 2:
        return []
    hit = load().get(k) or {}
    if not isinstance(hit, dict):
        return []
    return [n for n, _ in sorted(hit.items(), key=lambda t: -int(t[1] or 0))][:3]


def learn(phrase, header, weight=1):
    """记一次“这个说法指这一列”。只接受有实际列名的样本。"""
    k, h = _norm(phrase), str(header or "").strip()
    if len(k) < 2 or not h or len(h) > 40:
        return False
    d = load()
    slot = d.setdefault(k, {})
    if not isinstance(slot, dict):
        slot = {}
        d[k] = slot
    slot[h] = int(slot.get(h) or 0) + int(weight)
    # 单个说法最多留 5 个候选，避免越学越糊
    if len(slot) > 5:
        for name, _ in sorted(slot.items(), key=lambda t: int(t[1] or 0))[:len(slot) - 5]:
            slot.pop(name, None)
    save(d)
    return True


def phrases(question):
    """问句里值得学的短语：只取引号内的字段名，避免把整句学进去。"""
    return [m.strip() for m in re.findall(r"[“\"]([^”\"]{2,20})[”\"]", question or "")
            if m.strip()]
