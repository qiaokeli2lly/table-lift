# -*- coding: utf-8 -*-
"""提交包自检：行数、id 唯一、空答案、结构 JSON 合法性、cells 越界。

用法：
  python src/tools/check_submission.py out/submission.xlsx --tests data/tests.xlsx
"""
import argparse
import json
import sys

import openpyxl


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("submission")
    ap.add_argument("--tests", default="")
    args = ap.parse_args()

    ws = openpyxl.load_workbook(args.submission, read_only=True).active
    hdr = [str(c.value or "").strip() for c in next(ws.iter_rows(min_row=1, max_row=1))]
    if "id" not in hdr or "answer" not in hdr:
        print("FAIL: 表头必须是 id / answer")
        return 1
    id_col, ans_col = hdr.index("id"), hdr.index("answer")
    rows = [r for r in ws.iter_rows(min_row=2, values_only=True) if r and r[id_col] is not None]

    problems = []
    ids = [str(r[id_col]).strip() for r in rows]
    if len(ids) != len(set(ids)):
        problems.append("id 重复：%d 行 / %d 唯一" % (len(ids), len(set(ids))))
    empty = [i for i, r in zip(ids, rows) if r[ans_col] in (None, "")]
    if empty:
        problems.append("空答案 %d 条：%s" % (len(empty), ",".join(empty[:10])))

    struct_cnt = 0
    for i, r in zip(ids, rows):
        a = r[ans_col]
        if not isinstance(a, str) or not a.strip().startswith("{"):
            continue
        struct_cnt += 1
        try:
            d = json.loads(a)
        except Exception as e:                              # noqa: BLE001
            problems.append("%s 结构 JSON 非法：%s" % (i, e))
            continue
        rc, cc = d.get("row_count"), d.get("col_count")
        if not isinstance(rc, int) or not isinstance(cc, int):
            problems.append("%s 缺 row_count/col_count" % i)
            continue
        for c in d.get("cells", []):
            if c.get("row", 0) + c.get("rowspan", 1) > rc or c.get("col", 0) + c.get("colspan", 1) > cc:
                problems.append("%s 单元格越界 r%s c%s" % (i, c.get("row"), c.get("col")))

    if args.tests:
        ws_t = openpyxl.load_workbook(args.tests, read_only=True, data_only=True).active
        want = [str(r[0]).strip() for r in ws_t.iter_rows(min_row=2, values_only=True) if r and r[0] is not None]
        missing = [x for x in want if x not in set(ids)]
        extra = [x for x in ids if x not in set(want)]
        if missing:
            problems.append("缺题 %d 条：%s" % (len(missing), ",".join(missing[:10])))
        if extra:
            problems.append("多出 %d 条：%s" % (len(extra), ",".join(extra[:10])))

    print("rows=%d unique=%d empty=%d struct_json=%d" % (len(rows), len(set(ids)), len(empty), struct_cnt))
    if problems:
        print("FAIL")
        for p in problems:
            print(" -", p)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
