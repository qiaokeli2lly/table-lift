# -*- coding: utf-8 -*-
"""扁平层：把 Grid 变成“一行一条记录”的视图，供计数/算术/枚举使用。

设计依据（CodeTAT-QA / FinQA 的做法）：
- 多层表头拼成完整列名，分区标题拼进行标签，使每条记录自包含；
- 数值统一解析成 float（括号负数、千分位、百分号、破折号都归一），
  这样“大于 1.5 的有几个”这类问题能用代码判定；
- 分区标题只认同行“整行合并”或“以冒号收尾”的行——不看表名、不用关键词表。
  空白明细行（有标签无金额）是真实条目，绝不能被误判成分区标题。
"""
import re

_EMPTY = {"", "-", "—", "–", "－", "/", "N/A", "n.a.", "不适用", "无", "—", "－"}
_PURE_NUM = re.compile(r"^[（(]?[-−]?[\d,，]*\.?\d+[)）]?%?$")
# 货币前缀与脚注符号：表里写 “$250,000”“19†”，数值仍是 250000 / 19。
# 脚注符号只剥离出现在串尾的（†‡§*），句中的 * 可能是乘号，不能碰。
_CUR = "$¥€£"
_FOOT = "†‡§*"


def _strip_marks(t):
    t = t.strip()
    while t and t[-1] in _FOOT:
        t = t[:-1].rstrip()
    if t[:1] in _CUR:
        t = t[1:].lstrip()
    return t


def parse_num(text):
    """单元格文字 → float；不是数字返回 None。会计的 (123) 记为 -123。"""
    if text is None:
        return None
    t = str(text).strip().replace("\u00a0", " ")
    # 一格挤了两个数字（列塌陷时 "7,809,549 6,432,074"）→ 不是单值，宁可不认
    parts = [p for p in re.split(r"\s+", t) if p]
    if len(parts) >= 2 and all(re.fullmatch(r"[$¥€£(（]?[-−]?[\d][\d,，.]*[)）%]?", p) for p in parts):
        return None
    t = t.replace(" ", "")
    t = _strip_marks(t)
    if t in _EMPTY:
        return None
    neg = False
    if (t.startswith("(") and t.endswith(")")) or (t.startswith("（") and t.endswith("）")):
        neg, t = True, t[1:-1]
    if not _PURE_NUM.match(t):
        # 允许“2023年”“第3季度”这类表头，但它们不是数值
        return None
    t = t.rstrip("%").replace(",", "").replace("，", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


class Row:
    __slots__ = ("r", "cells", "label", "nums", "text", "span")

    def __init__(self, r, cells, span=1):
        self.r = r
        self.cells = cells
        self.span = span
        self.label = cells[min(cells)] if cells else ""
        self.nums = []
        for c, t in cells.items():
            v = parse_num(t)
            if v is not None:
                self.nums.append((c, v))
        self.text = " | ".join(f"{c}:{t}" for c, t in sorted(cells.items()))

    @property
    def has_num(self):
        return bool(self.nums)

    def get(self, col, default=""):
        return self.cells.get(col, default)

    def __repr__(self):
        return f"Row({self.r}, {self.label!r}, nums={len(self.nums)})"


def flatten(grid):
    """返回 (rows, header_end)。"""
    occ = grid.occupancy()
    width = max(1, grid.col_count)
    rows = []
    for r in range(grid.row_count):
        cells, span = {}, 1
        for c in range(width):
            cell = occ.get((r, c))
            if cell is None or cell.row != r:
                continue
            txt = (cell.text or "").strip()
            span = max(span, cell.colspan)
            if txt and c not in cells:
                cells[c] = txt
        rows.append(Row(r, cells, span))
    return rows, header_end(rows, width)


def _measure_nums(row):
    """行里的“度量数”（排除 2023 这类年份表头）。"""
    out = []
    for t in row.cells.values():
        v = parse_num(t)
        if v is None:
            continue
        ts = str(t).strip().replace(",", "").replace("，", "")
        if re.fullmatch(r"(19|20)\d{2}", ts):
            continue
        out.append(v)
    return out


def _header_extends(row, below, width):
    """ICPR-2016 的表头扩展判据：候选行不是全行同值，
    且至少有一个非空格与下一行不同（说明它确实带来了一层新信息）。
    只用于“已有表头、再看下一行还能不能再吞一层”，不用于从头找表头。
    """
    texts = [t for t in row.cells.values() if t]
    if len(texts) < 2 or len(set(texts)) == 1:
        return False
    if _measure_nums(row):                        # 有度量数＝数据行，绝不吞
        return False
    if max(len(t) for t in texts) > 12:           # 长文本是说明/编制单位行
        return False
    if below is None or not [t for t in below.cells.values() if t]:
        return False
    for c, t in row.cells.items():
        if t and (below.cells.get(c) or "") != t:
            return True
    return False


def header_end(rows, width):
    """表头区最后一行；返回 -1 表示没有表头（键值纵表、无表头的卡片）。

    判定只用形状：文字短（≤20字）、至少两格、且不是纯数据行。
    只要有“度量数”就不是表头——但年份（2023）算表头。
    """
    end = -1
    for row in rows[:3]:                         # 最多 3 层表头，再多必是数据
        texts = [t for t in row.cells.values() if t]
        if len(texts) < 2:                        # 跨全表的标题/说明行、分区标题
            # 已经在表头带里再出现单格横幅（080 的 Historical Results /
            # Income Statement），它仍是表头的一部分，不能把 he 停在上一行，
            # 否则数据会从横幅行开始算。
            if end >= 0:
                end = row.r
            continue
        # 跨列大标题被解析器复制到每一列（“The Error Rate of …”×7）：
        # 这不是列名层，往下让一行，别把 he 判成 -1，也别把它写进列名。
        if len(texts) >= 3 and len(set(texts)) == 1:
            continue
        if _measure_nums(row):                    # 有数值＝数据行，表头到此为止
            break
        # 至少两个“短文字”才是表头；整行长文本（编制单位、说明）不算，
        # 但一行里夹一个长标题、其余是列名的（003 的“编制单位｜项目｜本期金额”）仍算表头。
        if len([t for t in texts if len(t) <= 12]) < 2:
            break
        end = row.r
    # 扩展一层：分层表头的第二层常被“短文字不足两格”挡掉（右半是合并的空格）。
    # 必须同时满足纯短文字、无度量数、与下一行确有差异，最多到第 4 行。
    nxt = end + 1
    if end >= 0 and nxt < min(4, len(rows)):
        below = rows[nxt + 1] if nxt + 1 < len(rows) else None
        if _header_extends(rows[nxt], below, width):
            end = nxt
    return end


def header_row_is_noise(row, width):
    """表头带里“不是列名层”的行：整行同值的标题（被解析器复制到每一列）、
    跨大半张表的单格标题。ICPR 的 header extension 判据反向用：
    一行若没给出任何“新的列名”，就不该参与拼列名。
    """
    texts = [t for t in row.cells.values() if t]
    if len(texts) >= 3 and len(set(texts)) == 1:
        return True
    if row.span >= max(2, int(max(1, width) * 0.8)) and len(row.cells) <= 2:
        return True
    return False


def col_names(rows, header_end, width=None):
    """表头区按列纵向拼接成列名（多层表头 → 一个名字）。

    同一列连续出现同一个词（合并单元格逐层回填成“类别/类别/类别”）只留一次；
    整行同值的标题行、跨整表的单格标题行不参与拼接（否则每列名都被冠上表名）。
    """
    if width is None:
        width = max([max(r.cells) + 1 for r in rows if r.cells] + [1])
    names = {}
    for row in rows[: header_end + 1]:
        if header_row_is_noise(row, width):
            continue
        for c, t in row.cells.items():
            # 年份是列名层，不是数据；其余纯数值不参与列名拼接。
            if parse_num(t) is not None and not re.fullmatch(r"(19|20)\d{2}", str(t).strip()):
                continue
            prev = names.get(c, "")
            if prev and prev.split("/")[-1] == t:
                continue
            names[c] = (prev + "/" + t) if prev else t
    return names


def is_divider(row, width):
    """分区标题行：整行合并，或以冒号收尾。空白明细行不算。"""
    if row.has_num:
        return False
    label = (row.label or "").strip()
    if not label:
        return False
    if label.endswith(("：", ":")):
        return True
    return row.span >= max(2, int(width * 0.8)) and len(row.cells) <= 2


def sections(rows, he, width):
    """[(分区标题, 数据行列表)]；第一个分区标题可能为空串。

    有些表把分区标题和列表头挤在同一行（“流动负债：| 附注 | 期末余额 | …”），
    这时 he 那一行的首列就是第一个分区名，不能丢。
    """
    body = [r for r in rows[he + 1:] if r.cells]
    title, buf, out = "", [], []
    head = rows[he] if he < len(rows) else None
    if head is not None and (head.label or "").strip().endswith(("：", ":")):
        title = head.label.strip()
    for row in body:
        if is_divider(row, width):
            if buf:
                out.append((title, buf))
            title, buf = row.label, []
        else:
            buf.append(row)
    if buf:
        out.append((title, buf))
    return out


def _norm(s):
    return re.sub(r"[\s：:]+", "", s or "")


_SUFFIX = {"", "明细", "合计", "小计", "项目", "情况", "明细表", "表", "总额"}


def section_items(rows, he, width, label):
    """取名为 label 的分区下的记录。

    只认“等价名”：去掉冒号、空格后相等，或“key＋通用后缀”（如 流动资产明细）。
    不允许子串包含——否则 流动资产 会命中 非流动资产。
    """
    key = _norm(label)
    if not key:
        return []
    secs = sections(rows, he, width)
    for title, items in secs:
        t = _norm(title)
        if t == key:
            return items
    for title, items in secs:
        t = _norm(title)
        if t.startswith(key) and t[len(key):] in _SUFFIX:
            return items
    return []


def all_items(rows, he, width):
    out = []
    for _t, items in sections(rows, he, width):
        out.extend(items)
    return out


def data_rows(rows, he):
    """非表头、有标签、且不是分区标题的行。"""
    width = max([len(r.cells) for r in rows] + [1])
    return [r for r in rows[he + 1:] if r.cells and not is_divider(r, width)]
