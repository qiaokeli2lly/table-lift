# -*- coding: utf-8 -*-
"""中文 OCR 的空格清洗：删汉字/数字之间的单个空格，保留中英文之间的。

判据（三条，都能写成 if）：
1. 汉字 ↔ 汉字 之间的**单个**空格 → 删。
   依据：RECATOOLS Chinese Text Cleaner 的 OCR 规则「removes a single space between
   two Chinese characters」，且明确说两个以上不删（表格对齐用的空格要保持）。
2. 汉字 ↔ 数字 之间的单个空格 → 删。
   依据：金标记法 `合同签订之日起至2024年12月31日`（无空格）；
   中企动力《python 正则去中文文本多余空格》的 `\\d+ +| +\\d+` 同一条。
3. 汉字 ↔ 拉丁字母 之间的空格 → **保留**。
   依据：cjk-ocr-layout 的 `join_cjk_or_latin_tokens`（CJK 之间不加、Latin 之间要加）
   与 `normalize_cjk_text` 只处理 CJK 相邻空白；`≤(24000) BTU` 这类不能粘成一坨。

一句话：**只删「前后都是中文或数字」的单个空格，其余一律不动。**
连续两个及以上空格永远不动——那是排版对齐用的。
"""
import re

# 汉字（基本区 + 扩展A + 兼容区）+ 中文标点（CJK 符号与标点、全角形式）
_CJK = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef"
# 中文侧：汉字、中文标点、数字
_ZH = _CJK + r"0-9"

# 前后各一个「中文或数字」，中间恰好一个空格。
# 用后行/先行断言，所以连续空格里没有任何一个空格能同时满足两侧条件——两个以上自动保留。
_ONE = re.compile(r"(?<=[%s]) (?=[%s])" % (_ZH, _ZH))


def tidy(s):
    """删掉中文/数字之间的单个空格；连续空格、中英文之间的空格原样返回。"""
    if not s or " " not in s:
        return s
    return _ONE.sub("", s)


def is_cjk(ch):
    """单个字符是不是中文或中文标点。"""
    return bool(ch) and bool(re.match(r"[%s]" % _CJK, ch))
