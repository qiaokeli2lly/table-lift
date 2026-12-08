# -*- coding: utf-8 -*-
"""值语义公共层：先收拢“取第一个数字”的同体实现。

注意：这里刻意保持被替换模块的原语义，不做“更聪明”的解析。
严格表值解析仍用 `flat.parse_num`；两者对千分位/括号负数的行为不同，
不能在未验证时互换。
"""
import re


def first_number(value):
    """取字符串里的第一个数字；没有则 None。

    与 confusionq/funnelq/heatmapq/perturbq/treetableq 原 `_num` 同体：
    只认数字和小数点，不处理千分位/括号负数/百分号。
    """
    match = re.search(r"-?[\d.]+", str(value or ""))
    return float(match.group()) if match else None
