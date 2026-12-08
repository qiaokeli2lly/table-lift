# -*- coding: utf-8 -*-
"""分族规则：互斥、可复现、优先级显式。
所有分类只依赖题面文本 + question_type，不看文件名/页码（合规要求）。
"""
import re

FAMILIES = [
    "structure",      # 结构恢复
    "meta",           # 元问题（问表格属性）
    "property",       # 行数/列数/天数/是否含某类结构
    "array",          # 按顺序列出多字段
    "single",         # 单字段提取（无表名限定）
    "table_extract",  # 指定表名后提取（G 族）
    "count",          # 计数
    "calc",           # 计算
    "free",           # 兜底：自由形式（含推理）
]

# 元问题子类
META_SUB = [
    ("col_count", r"可见主表的列数"),
    ("leftmost", r"最左侧的表头"),
    ("rightmost", r"最右侧的表头"),
    ("language", r"语言或语言组合"),
    ("title", r"主表或主区域的标题"),
]

_STRUCT = re.compile(r"(恢复|还原).{0,80}(结构)")
_PROPERTY = re.compile(r"^请提取[“\"](?:是否(?:含|包含)[^”\"]*|行数|列数|天数)[”\"]对应的值")
_SINGLE = re.compile(r"^请提取[“\"]([^”\"]+)[”\"](对应的值|的值|的数值|是多少|是什么)")
_ARRAY = re.compile(r"按表中顺序列出以下字段")
_TABLEX = re.compile(r"请从.{2,60}?的[“\"]([^”\"]+)[”\"]中提取[：:]")
_COUNT = re.compile(r"(有多少|多少个|几个|几项|哪些天|哪几部分|哪些|数量|个数)")
_CALC = re.compile(r"(合计|总计|总和|差值|差额|之和|计算|分别是多少|各是多少|增长率|占比|比重|平均|相加|变动是多少)")


def classify(question: str, qtype: str = "") -> tuple:
    """返回 (family, sub)。规则互斥，按 FAMILIES 顺序短路。"""
    q = (question or "").strip()
    qt = (qtype or "").strip()

    if qt == "structure" or _STRUCT.search(q):
        # 子类：表头行 / 局部首行首列 / 整表
        if parse_partial_range(q):
            return "structure", "partial"
        if re.search(r"表头", q):
            return "structure", "header"
        return "structure", "full"

    for name, pat in META_SUB:
        if re.search(pat, q):
            return "meta", name

    if _PROPERTY.search(q):
        return "property", "presence"

    if _ARRAY.search(q):
        return "array", "ordered"

    m = _SINGLE.search(q)
    if m:
        return "single", "field"

    m = _TABLEX.search(q)
    if m:
        return "table_extract", "field"

    if _COUNT.search(q):
        return "count", "count"
    if _CALC.search(q):
        return "calc", "calc"

    return "free", "free"


def extract_field(question: str) -> str:
    """从题面取出被引号包住的字段名（单字段 / 表名提取共用）。"""
    m = re.search(r"[“\"]([^”\"]+)[”\"]", question or "")
    return m.group(1) if m else ""


def extract_fields(question: str) -> list:
    """多维数组题：切出题干里按顺序列出的字段名。"""
    seg = question or ""
    seg = re.split(r"[：:]", seg)[-1]
    seg = seg.rstrip("。.？? ")
    parts = re.split(r"[、,，;；]\s*", seg)
    out = []
    for p in parts:
        p = p.strip().strip("“”\"' ")
        if not p:
            continue
        # 去掉 "X的Y" 里的引导词，保留原样用于匹配
        out.append(p)
    return out


def extract_table_name(question: str) -> str:
    """G 族：取出 "请从 <file> 的“表名”中提取" 里的表名。"""
    m = re.search(r"请从.{2,60}?的[“\"]([^”\"]+)[”\"]中提取", question or "")
    return m.group(1) if m else ""


_CN = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _num(tok):
    if tok is None:
        return None
    if tok.isdigit():
        return int(tok)
    return _CN.get(tok)


def parse_partial_range(question: str):
    """局部结构题："恢复第一行和前3列" / "前两行和第一列" → (rows_n, cols_n)"""
    q = question or ""
    rows_n = cols_n = None

    m = re.search(r"前([0-9]+|[一二两三四五六七八九十])行", q)
    if m:
        rows_n = _num(m.group(1))
    elif re.search(r"(第一行|首行)", q):
        rows_n = 1

    m = re.search(r"前([0-9]+|[一二两三四五六七八九十])列", q)
    if m:
        cols_n = _num(m.group(1))
    elif re.search(r"(第一列|首列)", q):
        cols_n = 1

    if rows_n is None and cols_n is None:
        return None
    return (rows_n, cols_n)
