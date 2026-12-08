# -*- coding: utf-8 -*-
"""开源版跑题入口：tests.xlsx + files/ → submission.xlsx（全自动，无金标参与）。

用法：
  python scripts/run_pipeline.py --data-dir .\\data --out out\\submission.xlsx
  可选：--files 023.pdf,045.jpg 只跑这几个文件（调试用）

模型增强（可选）：设置 DASHSCOPE_API_KEY 后启用百炼千问 OCR/VLM 复核；
不设置时纯规则/几何通道也能跑（replay 模式下不会联网）。
"""
import argparse
import json
import os
import sys
from collections import defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))

os.environ.update({"LLM_PICK": "0", "CODE_FALLBACK": "0", "NOMINATE": "0",
                   "PIPE_SWAP": "0", "BAND_READ": "0",
                   "CRITIC": "0", "TRIAGE_LLM": "0"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=os.path.join(REPO, "data"))
    ap.add_argument("--out", default=os.path.join(REPO, "out", "submission.xlsx"))
    ap.add_argument("--files", default="")
    ap.add_argument("--replay", action="store_true",
                    help="只读缓存、绝不联网（回归用）；默认 warm：缺缓存时调用千问并录制")
    args = ap.parse_args()
    os.environ["PIPE_MODE"] = "replay" if args.replay else "warm"
    os.environ["TABLE_DATA_ROOT"] = os.path.abspath(args.data_dir)
    os.environ["EXCEL_USE_ROOT"] = REPO

    from core.chain_table import intake, pipeline_v2, runner, answer_format

    items = runner.load_items()
    only = [x.strip() for x in args.files.split(",") if x.strip()]
    if only:
        items = [it for it in items if it["file"] in only]
    by_file = defaultdict(list)
    for it in items:
        by_file[it["file"]].append(it)

    out = []
    for fname, group in sorted(by_file.items()):
        try:
            grids, info = intake.ensure_grids(fname)
        except Exception as e:                                # noqa: BLE001
            grids, info = None, {"route": f"ERR:{type(e).__name__}:{e}"}
        for it in group:
            rec = (pipeline_v2.unresolved(it, "E_no_grid") if not grids
                   else pipeline_v2.solve_item(it, grids, pick=False, code=False))
            out.append({"id": str(it["id"]), "answer": rec.get("answer"),
                        "status": rec.get("status"), "family": rec.get("family"),
                        "af": rec.get("af") or it.get("af") or ""})
    try:
        answer_format.enforce(out, {str(x["id"]): {"af": x["af"], "question": x["question"]}
                                   for x in items})
    except Exception as e:                                    # noqa: BLE001
        print("format", e)

    stats = defaultdict(int)
    for r in out:
        stats[r["status"]] += 1
    print("items", len(out), dict(stats))

    # 写 Excel：id / answer 两列，数组与结构 JSON 序列化为字符串
    import openpyxl
    ws_in = openpyxl.load_workbook(
        os.path.join(os.environ["TABLE_DATA_ROOT"], "tests.xlsx"),
        read_only=True, data_only=True).active
    order = [str(r[0]).strip() for r in ws_in.iter_rows(min_row=2, values_only=True) if r and r[0] is not None]
    by_id = {r["id"]: r["answer"] for r in out}
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "submission"
    ws.append(["id", "answer"])
    for qid in order:
        a = by_id.get(qid, "")
        if isinstance(a, (dict, list)):
            a = json.dumps(a, ensure_ascii=False)
        ws.append([qid, "" if a is None else a])
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    wb.save(args.out)
    print("written", args.out, "rows", ws.max_row - 1)


if __name__ == "__main__":
    main()
