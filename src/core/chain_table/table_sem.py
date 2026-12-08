# -*- coding: utf-8 -*-
"""表级语义缓存：把“这张表每列是什么”变成一次生成、处处只读的文件。

为什么单列一层：
300 道未解里 190 道是定位不到，而定位失败的根因在“表本身没读懂”（列名缺失、
表头被吞、列名与问句措辞对不上）。这三件事只跟表有关，跟具体问句无关，
所以一张表只该问模型一次——不是每题问一次。

生成：tools/table_sem.py（离线跑，qwen-plus，一张表一次调用，产物逐条复核）
消费：resolve._attach_table_sem 挂到 grid.sem → TableModel._use_sem
边界：这里只做 IO 与字段归一，不碰任何答案；复核不过的条目不落盘。
"""
from ..paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)
import json
import os

CACHE = _CACHE_DIR


def path(fname):
    return os.path.join(CACHE, f"{fname}.sem.json")


def load(fname):
    """读该文件的语义缓存；没有或损坏返回 None（调用方走原规则）。"""
    fp = path(fname)
    if not fname or not os.path.exists(fp):
        return None
    try:
        with open(fp, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    if not isinstance(d, dict) or not isinstance(d.get("cols"), dict) or not d["cols"]:
        return None
    return d


def cols_of(sem):
    """{"0": {...}} → {0: {"name","meaning","unit"}}；非法键直接丢。"""
    out = {}
    for k, v in ((sem or {}).get("cols") or {}).items():
        try:
            c = int(k)
        except (TypeError, ValueError):
            continue
        if isinstance(v, dict):
            out[c] = {"name": str(v.get("name") or "").strip(),
                      "meaning": str(v.get("meaning") or "").strip(),
                      "unit": str(v.get("unit") or "").strip()}
        else:
            out[c] = {"name": str(v or "").strip(), "meaning": "", "unit": ""}
    return out


def sections_of(sem):
    """[{"row": 12, "title": "一、营业收入"}]，行号越界由调用方判。"""
    out = []
    for s in ((sem or {}).get("sections") or []):
        if not isinstance(s, dict):
            continue
        try:
            r = int(s.get("row"))
        except (TypeError, ValueError):
            continue
        t = str(s.get("title") or "").strip()
        if t:
            out.append({"row": r, "title": t})
    return out
