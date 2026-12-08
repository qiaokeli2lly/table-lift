# -*- coding: utf-8 -*-
"""grid_sem 工具层的最小回归。

跑法：python -W ignore tests\test_grid_sem.py

只断言“工具判据在样本上成立”，不比对题目答案：
1. 058 表头树能从真实 colspan 生成 DeepSeek-V4-Pro / Base 路径；
2. 090 结构从 Grid 真实 spans 生成，不手写 Cell；
3. 006 折行标签被判成 continuation，不误判 section；
4. 006 账龄表合计=明细之和能闭合；
5. 055 值解析能区分 0 / 缺测 / 区间。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    from core.chain_table.pipeline_v2 import ensure_grids
    from core.chain_table.grid_sem import (
        build_header_tree, row_roles, close_table, structure, parse_value,
        span_from_grid, visible_columns, normalize_text, normalize_header_text,
    )
    from core.chain_table.table_tools import TableSet

    # 1. 058 两级表头：组名 + Base 子层
    g58 = ensure_grids("058.pdf")[0][0]
    tr = build_header_tree(g58, header_rows=2)
    print("058 tree:", tr["status"], "depth=", tr["max_depth"], "cols=", tr["col_count"])
    assert tr["max_depth"] >= 2, tr
    assert "DeepSeek-V4-Pro" in tr["columns"].get(5, ""), tr["columns"]
    assert "Base" in tr["columns"].get(5, ""), tr["columns"]
    assert tr["columns"].get(1, "").startswith("Benchmark"), tr["columns"]

    # 2. 090 结构：剥离 Excel 表头/行号列，再把格内 Span 注解提升为真实跨度
    g90 = ensure_grids("090.png")[0][0]
    ng90, rep90 = span_from_grid(g90)
    print("090 frame:", rep90["frame"], "dims=", ng90.row_count, "x", ng90.col_count)
    assert rep90["frame"]["header_letters"] == ["A", "B", "C", "D", "E", "F"], rep90
    assert rep90["frame"]["row_number_col"] == 0, rep90
    assert ng90.row_count == 8 and ng90.col_count == 6, (ng90.row_count, ng90.col_count)
    assert any(c.text.startswith("Column Span") and c.colspan == 2 for c in ng90.cells), \
        [c.to_dict() for c in ng90.cells]
    st = structure(g90)
    print("090 structure:", st["row_count"], "x", st["col_count"], "cells=", len(st["cells"]))
    assert st["row_count"] == 8 and st["col_count"] == 6, st
    # 列字母表头行和 Excel 行号列已经剥离，不应再出现在结构里
    assert not any(c["text"] in ("A", "B", "C", "D", "E", "F") for c in st["cells"]), st
    assert any(c["text"].startswith("Row Span") and c["rowspan"] > 1 for c in st["cells"]), st

    # 2b. 可见列数：清单表按首个数据行，表单/因子表按表头跨度，页脚列裁掉
    v12 = visible_columns(ensure_grids("012.jpg")[0][0])
    v34 = visible_columns(ensure_grids("034.png")[0][0])
    v38 = visible_columns(ensure_grids("038.png")[0][0])
    print("visible cols:", v12, v34, v38)
    assert v12["col_count"] == 3 and v12["reason"] == "serial_first_col", v12
    assert v34["col_count"] == 8 and v34["reason"] == "footer_col_trimmed", v34
    assert v38["col_count"] == 7, v38

    # 2c. 表头文字归一：换行压空格，Nr 补点
    assert normalize_text("255 kJ\n60 kcal") == "255 kJ 60 kcal"
    assert normalize_header_text(" Nr ") == "Nr."

    # 2d. PDF 页面级读取：标准号跨行、竖排表名、表号
    from core.chain_table import pdf_text
    assert pdf_text.standard_number("071.pdf") == "GB/T 3620.1—2016"
    assert pdf_text.standard_number("072.pdf") == "GB/T 3620.1—2016"
    assert pdf_text.vertical_title("072.pdf", "right") == "表2 β型和近β型钛合金牌号及化学成分"
    assert pdf_text.has_table_label("072.pdf", r"表\s*1\s*[（(]续[）)]")
    assert pdf_text.has_table_label("072.pdf", r"表\s*2")

    # 2e. 年份列按表头找：Amazon 2017 在第 3 列，2016 在第 2 列
    from core.chain_table.cap_amazoncashq import _year_col
    g79 = ensure_grids("079.png")[0][0]
    assert _year_col(g79, 2017) == 3, _year_col(g79, 2017)
    assert _year_col(g79, 2016) == 2, _year_col(g79, 2016)

    # 3. 006 折行标签：第 5 行应接第 4 行，不是 section
    ts6 = TableSet(ensure_grids("006.pdf")[0])
    t6 = ts6.select(["坏账准备"], "坏账准备")
    rr = row_roles(t6.grid, t6.header_rows)
    print("006 roles:", [(x.row, x.role, x.label[:8]) for x in rr[:10]])
    assert rr[5].role == "continuation", rr[5]
    assert rr[7].role == "continuation", rr[7]

    # 4. 006 账龄表：小计=明细之和
    t_age = ts6.tables[3]
    ck = close_table(t_age.grid, t_age.header_rows)
    print("006 age close:", ck["status"], "checked=", ck["checked"], "issues=", len(ck["issues"]))
    assert ck["status"] == "ok" and ck["checked"] >= 2, ck

    # 5. 值解析：0 / 缺测 / 区间不能混
    assert parse_value("0").kind == "number" and parse_value("0").number == 0
    assert parse_value("—").kind == "missing"
    assert parse_value("-").kind == "missing"
    assert parse_value("1.6~2.2").kind == "range"
    assert parse_value("1.6~2.2").low == 1.6
    assert parse_value("(1,234)").number == -1234
    assert parse_value("59.03%").kind == "percent"

    # 6. 表头树不靠列号写死：006 的计提比例列必须在树路径里
    t_bad = ts6.tables[0]
    tr6 = build_header_tree(t_bad.grid, t_bad.header_rows)
    print("006 tree:", tr6["status"], "depth=", tr6["max_depth"])
    assert any("计提比例" in p for p in tr6["columns"].values()), tr6["columns"]

    print("\n全部断言通过")


if __name__ == "__main__":
    main()
