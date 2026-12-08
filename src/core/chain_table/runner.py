# -*- coding: utf-8 -*-
"""命令行入口：
  python -m solver.runner classify   生成互斥分族表
  python -m solver.runner map        文件映射体检
  python -m solver.runner demo       合成表自检（验证元问题/单字段/数组/结构）
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import os
import re
import sys
import json
import collections

from openpyxl import load_workbook, Workbook
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

from . import families as F
from .grid import grid_from_matrix, grid_from_html
from .solvers import solve_single, solve_array, solve_meta, solve_structure, solve
from .filemap import build_map

DATA = _DATA_ROOT
TESTS = os.path.join(DATA, "tests.xlsx")
FILES = os.path.join(DATA, "files")
OUT_DIR = _OUT_DIR


def load_items():
    wb = load_workbook(TESTS, data_only=True)
    ws = wb.active
    items = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        rid, fn, qt, q, hint, af = r[0], r[1], r[2], r[3], r[4], r[5]
        q = (q or "").strip()
        fam, sub = F.classify(q, qt)
        item = {
            "id": rid, "file": (fn or "").strip(), "qtype": (qt or "").strip(),
            "af": (af or "").strip(), "family": fam, "sub": sub, "question": q,
            "hint": (hint or "").strip() if hint else "",
        }
        if fam == "single":
            item["field"] = F.extract_field(q)
        elif fam == "table_extract":
            item["target"] = (re.split(r"[：:]", q)[-1] or "").strip("。 ")
            item["field"] = item["target"]
            item["table_name"] = F.extract_table_name(q)
        elif fam == "array":
            item["fields"] = F.extract_fields(q)
        elif fam == "structure" and sub == "partial":
            item["partial"] = F.parse_partial_range(q)
        items.append(item)
    return items


def frame(q):
    s = re.sub(r"[“\"]([^”\"]*)[”\"]", "<Q>", q)
    s = re.sub(r"[0-9]{2,3}\.(pdf|png|jpg|jpeg|webp)", "<FILE>", s)
    s = re.sub(r"\d+", "<N>", s)
    return s.strip()


def cmd_classify():
    items = load_items()
    total = len(items)
    cnt = collections.Counter(i["family"] for i in items)

    out = os.path.join(OUT_DIR, "表格识别赛_分族表v2.xlsx")
    wb = Workbook()

    # sheet1 题目清单
    ws = wb.active
    ws.title = "题目清单"
    head = ["id", "file", "qtype", "family", "sub", "answer_format", "key", "question"]
    ws.append(head)
    for i in items:
        key = i.get("field") or ("、".join(i.get("fields", [])) if i.get("fields") else "")
        ws.append([i["id"], i["file"], i["qtype"], i["family"], i["sub"], i["af"], key, i["question"]])

    # sheet2 族统计
    ws2 = wb.create_sheet("族统计")
    ws2.append(["family", "count", "pct", "说明"])
    desc = {
        "structure": "结构恢复：输出 JSON（整表行列数 + cells）",
        "meta": "元问题：列数/最左最右表头/语言/标题，直接读 grid",
        "array": "多字段有序数组：字段逐个定位后组装",
        "single": "单字段：字段名→逻辑邻居取值",
        "table_extract": "指定表名后提取：多一层表选择，其余同单字段",
        "count": "计数：需模型圈定范围，代码计数",
        "calc": "计算：需模型填槽位，代码执行",
        "free": "自由形式/推理：兜底，需模型 + 代码校验",
    }
    for fam, n in cnt.most_common():
        ws2.append([fam, n, round(n / total * 100, 1), desc.get(fam, "")])
    ws2.append(["合计", total, 100.0, ""])

    # sheet3 模板句式
    ws3 = wb.create_sheet("模板句式")
    ws3.append(["count", "template", "example_id", "example_question"])
    fc = collections.Counter()
    ex = {}
    for i in items:
        f = frame(i["question"])
        fc[f] += 1
        ex.setdefault(f, (i["id"], i["question"]))
    for f, n in fc.most_common():
        rid, q = ex[f]
        ws3.append([n, f, rid, q])

    # sheet4 文件映射
    refs = {i["file"] for i in items if i["file"]}
    mapping, problems, unused = build_map(refs, FILES)
    file_cnt = collections.Counter(i["file"] for i in items if i["file"])
    ws4 = wb.create_sheet("文件映射")
    ws4.append(["题目里的文件名", "磁盘文件", "状态", "题量"])
    for ref in sorted(refs):
        p = problems.get(ref, {})
        ws4.append([ref, mapping.get(ref) or "", p.get("kind", "ok"), file_cnt[ref]])
    if unused:
        ws4.append([])
        ws4.append(["未被引用", "", "", ""])
        for f in unused:
            ws4.append([f, "", "unused", 0])

    # 样式
    head_fill = PatternFill("solid", fgColor="DDEBF7")
    for sh in wb.worksheets:
        for c in sh[1]:
            c.font = Font(bold=True)
            c.fill = head_fill
            c.alignment = Alignment(vertical="center")
        sh.freeze_panes = "A2"
    widths = {"题目清单": [8, 12, 12, 14, 10, 13, 26, 80],
              "族统计": [16, 8, 8, 46], "模板句式": [7, 60, 9, 60],
              "文件映射": [16, 14, 10, 8]}
    for name, ws_ in widths.items():
        sh = wb[name]
        for idx, w in enumerate(ws_, start=1):
            sh.column_dimensions[get_column_letter(idx)].width = w

    wb.save(out)

    print(f"总题数 {total}")
    print("--- 互斥分族 ---")
    for fam, n in cnt.most_common():
        print(f"{fam:14s} {n:4d}  {n/total*100:5.1f}%")

    det = collections.Counter((i["family"], i["sub"]) for i in items)
    print("\n--- 子类 ---")
    for (fam, sub), n in det.most_common():
        print(f"{fam:14s} {sub:12s} {n:4d}")

    print(f"\n映射异常 {len(problems)} 个:")
    for k, v in problems.items():
        print(f"  {k} -> {v['mapped_to']}  ({v['kind']})")
    print(f"未被引用: {unused}")
    print(f"\n已写出 {out}")


def cmd_map():
    items = load_items()
    refs = {i["file"] for i in items if i["file"]}
    mapping, problems, unused = build_map(refs, FILES)
    miss = [k for k, v in mapping.items() if not v]
    print(f"引用文件 {len(refs)} 个；直接命中 {len(refs)-len(miss)}；需改名 {len(problems)-len(miss)}；缺失 {len(miss)}")
    for k, v in problems.items():
        print(f"  {k} -> {v['mapped_to']} ({v['kind']})")
    print(f"磁盘未引用: {unused}")


def cmd_demo():
    print("== 1 键值纵表（课程大纲型）==")
    g1 = grid_from_matrix([
        ["课程代码/Course Code", "CS101"],
        ["学分/Credits", "3"],
        ["课程名称/Course Name", "数据结构"],
        ["课程类型/Course Type", "专业必修"],
    ], caption="课程大纲")
    for f in ["课程代码/Course Code", "学分", "Course Name"]:
        a, c, d = solve_single(g1, f)
        print(f"  {f:22s} -> {a!r} conf={c} method={d.get('method')}")
    print("  meta col_count ->", solve_meta(g1, "col_count")[0])
    print("  meta leftmost  ->", solve_meta(g1, "leftmost")[0])
    print("  meta language  ->", solve_meta(g1, "language")[0])

    print("\n== 2 财报型（表头 + 两期）==")
    g2 = grid_from_matrix([
        ["项目", "期末余额", "期初余额"],
        ["应收账款", "1,250,000", "1,000,000"],
        ["应收票据", "300,000", "250,000"],
    ], caption="合并资产负债表")
    print("  应收账款 ->", solve_single(g2, "应收账款")[0])
    print("  列数 ->", solve_meta(g2, "col_count")[0])
    print("  最左 ->", solve_meta(g2, "leftmost")[0], " 最右 ->", solve_meta(g2, "rightmost")[0])
    print("  数组 ->", solve_array(g2, ["应收账款", "应收票据", "不存在字段"])[0])

    print("\n== 3 合并单元格（colspan 标题行不应污染列数）==")
    g3 = grid_from_html(
        "<table><tr><td colspan='3'>2024年主要财务数据（单位：万元）</td></tr>"
        "<tr><td>项目</td><td>本期</td><td>上期</td></tr>"
        "<tr><td>营业收入</td><td>1200</td><td>1000</td></tr></table>"
    )
    print("  row_count ->", g3.row_count, " col_count ->", g3.col_count)
    print("  语言 ->", solve_meta(g3, "language")[0])
    print("  结构JSON ->", json.dumps(solve_structure(g3, "header", 2)[0], ensure_ascii=False)[:160], "...")

    print("\n== 4 结构题规范（局部范围只出表头，但行列数是整表）==")
    s, _, _ = solve_structure(g3, "header", 2)
    print("  row_count/col_count =", s["row_count"], s["col_count"], " cells =", len(s["cells"]))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "classify"
    if cmd == "classify":
        cmd_classify()
    elif cmd == "map":
        cmd_map()
    elif cmd == "demo":
        cmd_demo()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
