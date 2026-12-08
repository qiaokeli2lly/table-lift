# -*- coding: utf-8 -*-
"""无框线色块矩阵（热力图 / 相关矩阵 / 指标矩阵）。

这类图三样东西都没有：没有框线、没有文字带、没有表头行在顶部。
`geom.table` 在 087 上返回 `frame [0,0,2925,12]`、rows=1 cols=1，整条几何路线失效。

唯一稳的锚点是**色块本身**：相邻格子颜色不同，边界处饱和度/亮度突变。
于是：
  1. 按行、按列算"彩色像素占比"，占比持续 > 阈值的连续段就是一条色带；
  2. 色带里夹着的 1~2px 白线（网格线）会被 min_len 跳过；
  3. 右侧 colorbar 也是彩色的，但**宽度远窄于色块**，按中位宽的 0.6 倍剔除。

087 实测：y 5 条（92-365 … 1194-1466），x 13 条（136-349 … 2487-2699 共 12 列，
2859-2926 是 colorbar，宽 67，中位宽 212 →剔掉）。5×12 与人读一致。
"""
import os
import re

import numpy as np
from PIL import Image

from . import layout


def _runs(p, th=0.25, min_len=8):
    on = p > th
    out, s = [], None
    for i, v in enumerate(on):
        if v and s is None:
            s = i
        elif not v and s is not None:
            if i - s >= min_len:
                out.append((s, i - 1))
            s = None
    if s is not None and len(p) - s >= min_len:
        out.append((s, len(p) - 1))
    return out


def _clean(s):
    """旋转后的竖排条尾部常拖一小截刻线，读成 `Data1-Recall -`。
    只去**尾部独立的**空格-横线，`Data1-F1` 这种中间的连字符不能碰。"""
    s = re.sub(r"\s*[-–—]\s*$", "", str(s or "").strip())
    return s.strip()


def name_boxes(path, g, out_dir, way="col"):
    """把底部竖排列名（way="col"）或左侧行名逐条裁出、转正，返回图路径列表。
    整条一起读会被模型只读第一个词（实测 12 个只回 `Data1-Precision`），必须逐条。"""
    im = Image.open(layout.raster(path)).convert("RGB")
    os.makedirs(out_dir, exist_ok=True)
    bands = g["cols"] if way == "col" else g["rows"]
    y0 = g["rows"][-1][1] + 2
    out = []
    for i, (a0, b) in enumerate(bands):
        if way == "col":
            box = [max(0, a0 - 4), y0, min(im.width, b + 4), im.height]
        else:
            box = [0, max(0, a0 - 2), g["cols"][0][0] - 2, b + 2]
        p = layout.crop(path, box, "%s_nm%d" % (os.path.basename(out_dir), i), scale_to=0)
        img = Image.open(p)
        rot = img.rotate(-90, expand=True)
        q = os.path.join(out_dir, "nm%d.png" % i)
        rot.save(q)
        out.append(q)
    return out


def col_names(path, g, ask, out_dir):
    """逐列读底部竖排列名。ask 是 `pipe._ask` 那类 (图片路径, …) -> list[str]。"""
    return [_clean((ask(q) or [""])[0]) for q in name_boxes(path, g, out_dir, "col")]


def grid(path, min_bands=2):
    """返回 {"rows": [(y0,y1)…], "cols": [(x0,x1)…], "dropped": [(x0,x1)…], "size": (w,h)}。
    色带不足 min_bands 条（普通表格、文字页）时返回 None —— 这模块只管色块矩阵。"""
    im = Image.open(layout.raster(path)).convert("RGB")
    a = np.array(im)
    sat = a.max(2).astype(int) - a.min(2).astype(int)
    colored = sat > 25
    ry = _runs(colored.mean(1))
    rx = _runs(colored.mean(0))
    if len(ry) < min_bands or len(rx) < min_bands:
        return None
    # 宽度中位数剔图例：087 的 colorbar 宽 67，色块宽 212
    ws = sorted(b - a0 + 1 for a0, b in rx)
    med = ws[len(ws) // 2]
    keep, drop = [], []
    for a0, b in rx:
        (keep if (b - a0 + 1) >= 0.6 * med else drop).append((a0, b))
    if len(keep) < min_bands:
        return None
    return {"rows": ry, "cols": keep, "dropped": drop,
            "size": (im.width, im.height), "median_w": med}
