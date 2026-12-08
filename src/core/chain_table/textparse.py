# -*- coding: utf-8 -*-
"""从模型输出文本里抠 JSON 对象。

原先 codepath / colsem / critic / picker / triage 五个文件各有一份完全相同的 `_parse`，
共 65 行。合并到这里，五处改为 `from .textparse import parse_json_obj as _parse`。
"""
import json
import re


def parse_json_obj(text):
    """取文本里第一个 {...}，能解析成 dict 就返回，否则 None。

    先试整段，再试截到最后一个 `}`：模型常在 JSON 后面跟一句解释。
    """
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    s = m.group(0)
    for cut in (s, s[:s.rfind("}") + 1]):
        try:
            d = json.loads(cut)
            if isinstance(d, dict):
                return d
        except Exception:
            continue
    return None
