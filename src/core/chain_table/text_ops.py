# -*- coding: utf-8 -*-
"""文本归一公共层。

只收拢“去掉非字母数字汉字、再转小写”的 key 归一；
不做全半角、同义词、单位换算等更强语义，避免改变各模块原有匹配。
"""
import re


def norm_key(value):
    """把文本压成匹配 key：保留 0-9/A-Z/a-z/汉字，转小写。"""
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", str(value or "")).lower()


def split_blocks(value, pattern=r"\n\s*\n"):
    """按空行切卡片块，返回去掉首尾空白的非空块。"""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    return [x.strip() for x in re.split(pattern, text) if x.strip()]


def first_line(value):
    """返回第一行非空文本；没有则返回空串。"""
    for line in str(value or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def last_line(value):
    """返回最后一行非空文本；没有则返回空串。"""
    lines = [x.strip() for x in str(value or "").splitlines() if x.strip()]
    return lines[-1] if lines else ""


def labeled_value(value, label):
    """取“标签：值”里的值；标签后允许空格，值截到行尾。"""
    m = re.search(r"%s\s*[：:]\s*([^\n]+)" % re.escape(str(label or "")),
                  str(value or ""))
    return m.group(1).strip() if m else None


def strip_label_prefix(value, label):
    """去掉行首的“标签：”前缀；没有该前缀时原样返回。"""
    return re.sub(r"^\s*%s\s*[：:]\s*" % re.escape(str(label or "")),
                  "", str(value or "")).strip()

