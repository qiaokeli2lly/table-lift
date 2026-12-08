# -*- coding: utf-8 -*-
"""通用关联方/关联租赁表能力。

从 `relatedq` 抽出的方法：出租方名称从 PDF 文字层的“房/屋”标记反推，租赁付款列
按“支付的租金 + 本期”表头定位，关联方应收款按“公司名 + 金额序列”记录和
“账面余额/坏账准备”表头取值；不写死公司名或固定列号。
`relatedq` 保留为薄包装。
"""
from __future__ import annotations

import os
import re

from ..paths import FILES


def _pdf_text(fname):
    import pymupdf
    p = os.path.join(FILES, fname)
    if not os.path.exists(p):
        return ""
    return "\n".join(page.get_text() for page in pymupdf.open(p))


def _clean(s):
    return re.sub(r"\s+", "", s or "")


def _repair_ocr(name, text):
    """用全文高频字修复低频 OCR 错字：只改“常见首字 + 极低频尾字”的二元组。

    例如 008 文字层把“环宇”识别成“环宅”：环 出现 6 次、宅 仅 1 次，
    同首字的“环宇”出现 5 次，于是把“宅”改成“宇”。不写死公司名。
    """
    from collections import Counter
    chars = Counter(ch for ch in text if "\u4e00" <= ch <= "\u9fa5")
    bigrams = Counter(text[i:i + 2] for i in range(len(text) - 1)
                      if all("\u4e00" <= ch <= "\u9fa5" for ch in text[i:i + 2]))
    out = name
    for i in range(len(name) - 1):
        a, b = name[i], name[i + 1]
        if not ("\u4e00" <= a <= "\u9fa5" and "\u4e00" <= b <= "\u9fa5"):
            continue
        if chars.get(a, 0) < 3 or chars.get(b, 0) > 1:
            continue
        cands = [k[1] for k, n in bigrams.items() if n >= 3 and k[0] == a and k[1] != b]
        if len(set(cands)) == 1:
            out = out[:i + 1] + cands[0] + out[i + 2:]
    return out


def _lessors(text):
    """从“出租方名称”段中，取“房”标记前连续 1–3 行中文名。"""
    if "出租方名称" not in text:
        return []
    seg = text.split("出租方名称", 1)[1].split("合计", 1)[0]
    lines = [x.strip() for x in seg.splitlines()]
    names = []
    for i, x in enumerate(lines):
        if x != "房":
            continue
        buf = []
        j = i - 1
        while j >= 0 and len(buf) < 3:
            t = lines[j]
            if not t or re.search(r"\d", t) or t in ("发生额", "本期", "上期", "屋", "租", "赁", "资", "产", "种", "类"):
                break
            buf.append(t)
            j -= 1
        if buf:
            names.append("".join(reversed(buf)))
    out = []
    for n in names:
        n = _repair_ocr(n, text)
        if n not in out:
            out.append(n)
    return out


def _grids(fname):
    from .pipeline_v2 import ensure_grids
    return ensure_grids(fname)[0]


def _num(t):
    s = str(t or "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        m = re.search(r"-?\d+(?:\.\d+)?", s)
        return float(m.group()) if m else None


def _group_col(g, header_kw, sub_kw="本期"):
    """在表头树中定位“header_kw 组 + sub_kw 子列”的列索引。"""
    occ = g.occupancy()
    for r in range(min(4, g.row_count)):
        for c in range(g.col_count):
            if header_kw not in (g.text_at(occ, r, c) or ""):
                continue
            # 子列在同一列或右侧、下一行
            for cc in range(c, g.col_count):
                if sub_kw in (g.text_at(occ, r + 1, cc) or ""):
                    return cc
            return c
    return None


def _rental_table(gs):
    for g in gs:
        occ = g.occupancy()
        for r in range(min(4, g.row_count)):
            for c in range(g.col_count):
                if "支付的租金" in (g.text_at(occ, r, c) or ""):
                    return g
    return None


def _rental_payments(gs, names):
    g = _rental_table(gs)
    if g is None:
        return []
    occ = g.occupancy()
    col = _group_col(g, "支付的租金", "本期")
    if col is None:
        return []
    out = []
    k = -1
    for r in range(g.row_count):
        row = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
        if "房" in row:
            k += 1
            v = _num(row[col]) if col < len(row) else None
            if v is not None and 0 <= k < len(names):
                out.append((names[k], v))
    return out


def _records(text, marker):
    """解析“marker”段内的 (名称, [金额...]) 记录；名称可跨 1–2 行。"""
    if marker not in text:
        return []
    seg = text.split(marker, 1)[1]
    # 截止到下一个类别/章节
    for stop in ("其他应收款", "应收账款", "（2）", "2．", "合计"):
        if stop in seg and stop != marker:
            seg = seg.split(stop, 1)[0]
    lines = [x.strip() for x in seg.splitlines() if x.strip()]
    out, buf = [], []
    for line in lines:
        if re.fullmatch(r"-?\d[\d,.]*", line):
            if buf:
                out.append(("".join(buf), _num(line), line))
                buf = []
            elif out:
                # 同一条记录后续金额，补到上一条
                name, first, raw = out[-1]
                out[-1] = (name, first, raw + "|" + line)
        elif re.search(r"[\u4e00-\u9fa5]", line):
            buf.append(line)
    if buf:
        out.append(("".join(buf), None, ""))
    return out


def _merged_names_grid(g):
    """返回 [(合并后的名称, 行号)]；处理单元格被拆成“公/司”两行的情况。"""
    occ = g.occupancy()
    out = []
    for r in range(g.row_count):
        name = _clean(g.text_at(occ, r, 0))
        if not name or name in ("关联方", "项目名称", "项目"):
            continue
        if r + 1 < g.row_count:
            nxt = _clean(g.text_at(occ, r + 1, 0))
            if nxt in ("司", "公司") or (len(nxt) <= 2 and name.endswith("公")):
                name += nxt
        out.append((name, r))
    return out


def solve(item):
    q = item.get("question") or ""
    fname = item.get("file") or ""
    text = _pdf_text(fname)
    gs = _grids(fname)
    names = _lessors(text)

    if "出租方有哪些" in q:
        return {"value": names, "trace": []}
    if "有多少个出租方" in q:
        return {"value": len(names), "trace": []}

    if "租赁资产种类" in q:
        for g in gs:
            occ = g.occupancy()
            vals = []
            for r in range(g.row_count):
                v = _clean(g.text_at(occ, r, 0))
                if v in ("房", "屋", "房屋"):
                    vals.append(v)
            if vals:
                return {"value": ["房屋"] if "房" in vals and "屋" in vals else [vals[0]], "trace": []}

    if "承担的租赁负债利息" in q and "本期" in q:
        for g in gs:
            col = _group_col(g, "承担的租赁负债利息", "本期")
            if col is None:
                continue
            occ = g.occupancy()
            v = _num(g.text_at(occ, g.row_count - 1, col))
            if v is not None:
                return {"value": v, "trace": []}

    if "关键管理人员薪酬" in q:
        for g in gs:
            occ = g.occupancy()
            for r in range(g.row_count):
                row = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
                if any("关键管理人员薪酬" in x for x in row):
                    cur = _group_col(g, "本期", "本期")
                    prev = _group_col(g, "上期", "上期")
                    if cur is not None and prev is not None:
                        a, b = _num(row[cur]), _num(row[prev])
                        if None not in (a, b):
                            return {"value": round(b - a, 2) if "减少" in q else [a, b], "trace": []}

    if "支付租金最高的出租方" in q:
        pays = _rental_payments(gs, names)
        if pays:
            return {"value": max(pays, key=lambda x: x[1])[0], "trace": []}

    if "期末坏账准备" in q or "期末账面余额" in q:
        m = re.search(r"(?:应收账款|其他应收款)中(.+?)的期末", q)
        if m:
            want = _clean(m.group(1))
            for g in gs:
                occ = g.occupancy()
                for name, r in _merged_names_grid(g):
                    if want and (want in name or name in want):
                        row = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
                        # 表头：期末余额 组下的 账面余额 / 坏账准备
                        target = "坏账准备" if "坏账" in q else "账面余额"
                        for c in range(g.col_count):
                            if target in (g.text_at(occ, 1, c) or ""):
                                v = _num(row[c])
                                if v is not None:
                                    return {"value": v, "trace": []}

    if "其他应收款" in q and "期末账面余额合计" in q:
        recs = _records(text, "其他应收款")
        vals = [x[1] for x in recs if x[1] is not None]
        if vals:
            return {"value": sum(vals), "trace": []}

    if "几类项目名称" in q:
        seg = text.split("本公司应收关联方款项", 1)[-1]
        kinds = re.findall(r"^\s*(应收账款|其他应收款)\s*$", seg, re.M)
        if kinds:
            return {"value": len(dict.fromkeys(kinds)), "trace": []}
    return None
