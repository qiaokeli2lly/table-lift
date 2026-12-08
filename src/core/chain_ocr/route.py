# -*- coding: utf-8 -*-
"""route.py —— 先判有线/无线，再分派读法。

依据：MinerU / PaddleOCR(PP-TableMagic) / PdfTable 都是这个结构——
先用分类器区分 wired / wireless，再分别用“框线重建网格”和“文字布局分析”两套读法。
硬拿有线表的几何去读无线表，会给出 1×87 这种荒唐结构（033 实测）。

判据（可解释、不猜）：
  · 有线：至少一块的骨架满足 plausible()（行列数合理、行高不成数量级差）；
    并且 OCR 行数 / 格子数 落在一个正常区间（文字不会比格子多太多）。
  · 否则判无线，走文字块投影。
"""
from . import gcells
from . import ocrcells
from . import wgrid


def read(path, use_cache=True, debug=False):
    wired = ocrcells.read(path, use_cache=use_cache, debug=debug)
    wired = [t for t in wired if t.get("cells") and len(t["cells"]) >= 2]
    wgrid_t, meta = wgrid.read_page(path)
    w_rows = wgrid_t["n_rows"] if wgrid_t else 0

    if wired:
        n_cells = sum(t["n_rows"] * t["n_cols"] for t in wired)
        n_lines = sum((t.get("_ocr") or {}).get("n") or 0 for t in wired)
        w_rows_all = sum(t["n_rows"] for t in wired)
        # 仲裁：有线骨架的行数明显少于文字实际的行数 → 说明框线丢了，有线读法把行并掉了
        # （021 实测：金标 13 行，有线只给出 8 行；无线投影正好 13 行、39 格全对）
        thin = w_rows and w_rows_all < 0.8 * w_rows
        if debug and thin:
            print(f"  有线 {w_rows_all} 行 vs 文字 {w_rows} 行 → 改用无线")
        if not thin and n_cells and 0.6 <= n_lines / float(n_cells) <= 6.0:
            return {"strategy": "wired", "tables": wired}
        if debug and not thin:
            print(f"  有线读法弃权：{n_lines} 行 / {n_cells} 格 = {n_lines/max(1,n_cells):.2f}")

    if wgrid_t:
        return {"strategy": "wireless", "tables": [{
            "caption": "", "bbox": [0, 0, 0, 0],
            "n_rows": wgrid_t["n_rows"], "n_cols": wgrid_t["n_cols"],
            "cells": wgrid_t["cells"], "spans": wgrid_t["spans"],
            "_ocr": {"n": meta.get("n")}}]}
    return {"strategy": "none", "tables": [], "reason": meta}
