# -*- coding: utf-8 -*-
"""识别图片里的 ASCII 字符线框（+----+ / |），而不是普通实线表格。

OCR 通常会把纯符号行丢掉，所以这里直接看像素：ASCII 线框是许多短横线/
竖线字符拼成的，同一条线上会出现多次 1~5px 的间断；普通表格线是连续的。
"""
from __future__ import annotations


def _runs(idx):
    if len(idx) == 0:
        return 0, 0
    gaps = idx[1:] - idx[:-1]
    breaks = gaps[gaps > 1]
    return len(breaks) + 1, int(gaps.max()) if len(gaps) else 0


def has_ascii_frame(path):
    try:
        import numpy as np
        from PIL import Image
    except Exception:
        return False
    try:
        im = Image.open(path).convert("L")
        a = np.asarray(im)
    except Exception:
        return False
    h, w = a.shape
    if h < 20 or w < 20:
        return False
    dark = a < 160

    def dashed_rows():
        n = 0
        for row in dark:
            idx = np.where(row)[0]
            if len(idx) < w * 0.25:
                continue
            span = idx[-1] - idx[0]
            runs, maxgap = _runs(idx)
            if span >= w * 0.45 and runs >= 8 and maxgap <= 8:
                n += 1
        return n

    def dashed_cols():
        n = 0
        for col in dark.T:
            idx = np.where(col)[0]
            if len(idx) < h * 0.25:
                continue
            span = idx[-1] - idx[0]
            runs, maxgap = _runs(idx)
            # 竖线是一个个 “|” 字符，字符间空行比横线大，阈值放宽到 15px。
            if span >= h * 0.45 and runs >= 8 and maxgap <= 15:
                n += 1
        return n

    return dashed_rows() >= 2 and dashed_cols() >= 2
