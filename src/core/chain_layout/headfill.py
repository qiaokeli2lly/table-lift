# -*- coding: utf-8 -*-
"""补空格：图上明明有字、模型没读到的那一格，裁出来单独问一次。

目前只补一处——**表头最左格**（084 的 `Chemical name`）。
判据：
  1. 首列名是空的；
  2. 该列下面确实是文字标签（不是数字列）；
  3. 裁表框左上角那一块问一次，答案要短（≤24 字）、不是纯数字、不是冒号块标签，
     否则宁可不补 —— 补错名字比空着更糟，B 族"最左表头"会全线答错。
"""
import re
from PIL import Image

from . import layout


def _block_box(blocks, w, h):
    """取**最上面**的 table 块（首列名只可能来自第一张表的表头）。
    080 一页纵向拼三张表，取面积最大会落到最下面那张，裁到 'Cash Flow Statement'。"""
    tabs = [b for b in (blocks or []) if b.get("kind") == "table" and (b.get("bbox") or b.get("box"))]
    if not tabs:
        tabs = [b for b in (blocks or []) if (b.get("bbox") or b.get("box"))]
    if not tabs:
        return None
    best = min(tabs, key=lambda b: (b.get("bbox") or b.get("box"))[1])
    return layout._abs(best.get("bbox") or best.get("box"), w, h)


def first_name_boxes(blocks, w, h, ncol=1, gtab=None):
    """表头最左格的**候选框**，按顺序试。
    **优先用几何层的行带**：`gtab["rows"]` 的前几条 y 范围 + 第一列边界。
    为什么要多条：084 的第一行带是表标题 `Catalog of chemicals` 而不是表头，只取第一条
    就会裁到标题、被"与表标题相同"拒掉，`Chemical name` 永远补不上；第二条才是表头。
    086 则第一条就是表头，试第一条就中。
    没有几何层时退回"表框左上角 + 表宽/列数"的单条等比估算。"""
    out = []
    if gtab:
        try:
            sz = gtab.get("size") or [w, h]
            k = float(w) / float(sz[0])            # geom 用的是 2x 图，坐标要缩回原图
            for rb in (gtab.get("rows") or [])[:3]:
                ed = rb.get("edges") or []
                y0g, y1g = rb["y"]
                if len(ed) < 2 or (ed[1] - ed[0]) <= 8:
                    continue
                step = (ed[2] - ed[1]) if len(ed) > 2 else (ed[1] - ed[0])
                for wf in (1.6, 1.0):
                    # 1.6 先试：084 的 `Chemical name` 在 1.0 宽下模型只读到 `Chemical`。
                    # 但 083 在 1.6 下会把整行标题 `The Error Rate on Different Forms` 读进来，
                    # 所以读出来若等于 caption 或撞相邻列名，pipe 会退回 1.0。
                    out.append([max(0, int(ed[0] * k) - 6), max(0, int(y0g * k) - 4),
                                int((ed[1] + step * (wf - 1)) * k) + 2, int(y1g * k) + 4])
            if out:
                return out
        except Exception:
            pass
    bb = _block_box(blocks, w, h)
    if not bb:
        return []
    x0, y0, x1, y1 = bb
    bw, bh = x1 - x0, y1 - y0
    cw = bw / max(1, int(ncol or 1))
    # 左边界外扩 10px：083 的 `Form name` 首字母 F 就压在框线上，贴边裁会丢掉它
    out.append([max(0, int(x0) - 10), int(y0), int(x0 + max(40, 0.9 * cw)),
                int(y0 + max(24, min(int(0.075 * bh), 60)))])
    return out


def first_name_box(blocks, w, h, ncol=1, gtab=None):
    """单条（第一条）候选框，兼容老调用。"""
    b = first_name_boxes(blocks, w, h, ncol, gtab)
    return b[0] if b else None


def ok_name(t):
    s = str(t or "").strip()
    if not s or len(s) > 24:
        return ""
    if len(s) < 2:
        return ""                      # 单字符：080 裁区压到行带后只框到一个 `S`，是垃圾
    if s.endswith(":"):
        return ""
    if re.fullmatch(r"[\d.,%$¥€£\s\-–—]+", s):
        return ""                      # 纯数字 / 纯符号不是列名
    return s
