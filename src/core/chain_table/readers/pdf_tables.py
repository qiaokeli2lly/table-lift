# -*- coding: utf-8 -*-
"""PDF 几何表格：用 PyMuPDF 的 find_tables 直接按线框/文字对齐取表。

文本层解析（load_pdf）按阅读顺序拼接，遇到“$ 单独成列”“两年份挤在一格”的
财务报表就会把列错位（077 的资产负债表 2021/2020 两列塌成一列）。
find_tables 是按页面几何切格：它给出的列数就是纸面上的列数，不依赖阅读顺序。
依据：ICDAR2021 Task B 的框分配——单元格由几何框决定，再由文字落入框内。

只在“几何表比文本层表更像表”时采用（数值格更多、列数不少），不盲换。
"""
import re

_NUMISH = re.compile(r"^[\s$¥€£(（]?[-−]?[\d][\d,，.]*[)）%]?\s*[†‡]?$")


def _strip(t):
    t = (t or "").replace("\n", " ").strip()
    # 末尾粘连的货币符号（"1,326,462 $"）不是内容
    t = re.sub(r"\s*[$¥€£]\s*$", "", t).strip()
    t = re.sub(r"^[$¥€£]\s*", "", t).strip()
    return t


def tables(disk):
    """[(page_no, matrix)]；取不到返回 []。"""
    try:
        import fitz
    except Exception:
        return []
    out = []
    try:
        doc = fitz.open(disk)
    except Exception:
        return []
    for i, pg in enumerate(doc):
        try:
            tabs = pg.find_tables()
        except Exception:
            continue
        for t in tabs.tables:
            if t.row_count < 3 or t.col_count < 3:
                continue
            try:
                m = t.extract()
            except Exception:
                continue
            m = [[_strip(c) for c in row] for row in m]
            out.append((i + 1, m))
    return out


def numeric_cells(grid):
    from ..grid import Grid
    occ = grid.occupancy()
    n = 0
    for r in range(grid.row_count):
        for c in range(grid.col_count):
            t = grid.text_at(occ, r, c).strip()
            if t and _NUMISH.match(t):
                n += 1
    return n
