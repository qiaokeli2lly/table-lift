# -*- coding: utf-8 -*-
"""分区小计：'计算 <分区名> N个子项的 <列名> 合计'。

分组表（High Risk Errors / Low Risk Errors 这种整行分区标题）里，合计的范围是
“该分区标题之后、下一个分区标题或 Total 之前”的数据行，不是整列。按分区边界
取行、按列名取列，再逐格求和；每格都留 (r,c,raw,num) 可复核。
"""

from .text_ops import norm_key as _norm
import re

_CNT = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
        "七": 7, "八": 8, "九": 9, "十": 10}




def _num(s):
    t = str(s or "").replace(",", "").replace("，", "").replace("%", "").strip()
    try:
        return float(t)
    except Exception:
        return None


def _is_divider(model, r):
    cs = [c for c in model.grid.cells if c.row == r and (c.text or "").strip()]
    w = max(1, int(getattr(model.grid, "col_count", 0) or 0) - model.c0)
    texts = {(c.text or "").strip() for c in cs}
    cols = {c.col for c in cs}
    return len(texts) == 1 and (len(cols) >= 0.8 * w or len(cs) == 1)


def _find_col(model, field):
    want = _norm(field)
    best = None
    for c, name in (model.cols or {}).items():
        n = _norm(name)
        if not n:
            continue
        # 'A'/'B' 这种单字母列名是 'Total fields' 的子串，必须要求足够长度才算包含
        if len(n) < 2 or (len(n) < 3 and n.isascii()):
            if n != want:
                continue
        score = 0
        if n == want:
            score = 3
        elif want and (want in n or n in want):
            score = 2
        if score and (best is None or score > best[0]):
            best = (score, c)
    return best[1] if best else None


def solve(item, model):
    if isinstance(model, (list, tuple)):
        from .model import TableModel
        picked = None
        for g in model:
            try:
                m = TableModel(g)
            except Exception:
                continue
            text = " ".join((c.text or "") for c in g.cells).lower()
            if "risk" in text or "合计" in text or "total" in text:
                picked = m
                break
        model = picked
    if model is None:
        return None
    q = item.get("question") or ""
    m = re.search(r"计算\s*(.+?)\s*(?:([一二两三四五六七八九十\d]+)个)?子项的?\s*(.+?)\s*合计", q)
    if not m:
        m2 = re.search(r"计算\s*(.+?)\s*的\s*(.+?)\s*合计", q)
        if not m2:
            return None
        section, want_n, field = m2.group(1), None, m2.group(2)
    else:
        section, want_n, field = m.group(1), m.group(2), m.group(3)
    col = _find_col(model, field)
    if col is None:
        return None
    # 找分区标题行
    sec = _norm(section)
    rows = []
    start = None
    for r in range(max(0, model.he) + 1, len(model.rows)):
        if _is_divider(model, r):
            lab = _norm(model.text(r, 0))
            if lab and (lab in sec or sec in lab):
                start = r
            elif start is not None:
                break
            continue
        if start is None:
            continue
        if _norm(model.text(r, 0)) in ("total", "合计", "总计"):
            break
        t = (model.text(r, col) or "").strip()
        n = _num(t)
        if n is not None:
            rows.append((r, t, n))
    if not rows:
        return None
    if want_n:
        n_want = int(want_n) if str(want_n).isdigit() else _CNT.get(want_n)
        if n_want and len(rows) != n_want:
            return None
    total = round(sum(n for _r, _t, n in rows), 6)
    dec = {"type": "sum", "subs": [], "notes": ["via:secq", "sec:" + str(section)]}
    out = {"value": total, "op": "sum",
           "trace": [{"r": r, "c": col, "raw": t, "num": n} for r, t, n in rows]}
    return dec, out
