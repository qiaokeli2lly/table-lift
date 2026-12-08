# -*- coding: utf-8 -*-
"""成对计算：同一行两列求和、两行同列求差。

题面特征：
1) “<行> 的 <列A> 和/与 <列B> 合计” → 同一行两个格相加；
2) “两种版本 <列> 的差值” → 表里正好两条数据行，取同列两格相减（取绝对值）。

两种都要求行/列能落到具体格，落不到就返回 None，交给别的算子。
"""
import re


def _key(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", str(s or "").lower())


def _col(model, field):
    field = re.sub(r"的\s*$", "", str(field or "").strip())
    hit = model.find_columns(field, top=1)
    if not hit:
        return None, None
    return hit[0]["col"], hit[0].get("part")


def _num(model, r, c, part=None):
    raw = (model.text(r, c) or "").strip()
    if part is not None and (model.parts or {}).get(c):
        segs = [x for x in re.split(r"\s+", raw) if x]
        if 0 <= int(part) < len(segs):
            raw = segs[int(part)]
    t = raw.replace(",", "").replace("，", "").replace("%", "").strip()
    try:
        return float(t), raw
    except ValueError:
        return None, raw


def _clean(s):
    t = re.sub(r"^\s*Table\s*\d+[^\s]*\s*", "", str(s or ""), flags=re.I)
    return re.sub(r"\s*(?:行|列)\s*$", "", t).strip()


def _row_from_left(model, left):
    """从“和”左侧的串里去掉列名，留下行标签。

    两种写法：
      Category 中 Row 的 Col  → 行在“中”后、“的”前（Report）
      Category 的 Subtotal 中 Col → 行在“中”前（Subtotal）
    """
    if "中" in left:
        a, b = left.split("中", 1)
        cand = b.split("的")[0] if "的" in b else b
        cut0 = 0
        for name in (model.cols or {}).values():
            nm = str(name).split("/")[-1].strip()
            if len(nm) >= 2:
                cut0 = max(cut0, cand.rfind(nm))
        if cut0:
            cand = cand[:cut0]
        left = cand if len(re.sub(r"\s", "", cand)) >= 2 else a
    cut = 0
    for c, name in (model.cols or {}).items():
        nm = str(name).split("/")[-1].strip()
        if len(nm) < 2:
            continue
        p = left.rfind(nm)
        if p >= 0:
            cut = max(cut, p)
    if cut:
        left = left[:cut]
    left = re.sub(r"^.*?(?:中|：)", "", left)
    left = re.sub(r"^\s*(?:请)?计算\s*", "", left)
    left = re.sub(r"Table\s*\d+[^\s]*", "", left, flags=re.I)
    left = re.sub(r"的\s*$", "", left.strip())
    return _clean(left)


def _row_sum(model, q):
    m = re.search(r"(.+?)\s*(?:和|与)\s*(.+?)\s*(?:合计|之和|总和)[。.]?$", q)
    if not m:
        return None
    left, right = m.group(1), m.group(2)
    row_label = _row_from_left(model, left)
    rows = model.find_rows(row_label, top=1)
    if not rows:
        return None
    r = rows[0]["row"]
    got = []
    for f in (left, right):
        c, part = _col(model, f)
        if c is None:
            return None
        n, raw = _num(model, r, c, part)
        if n is None:
            return None
        got.append((r, c, raw, n, part))
    if got[0][1] == got[1][1]:
        return None
    total = round(sum(x[3] for x in got), 6)
    dec = {"type": "calc", "subs": [],
           "expr": "+".join(x[2] for x in got), "notes": ["via:pairq_rowsum"]}
    out = {"value": total, "op": "sum",
           "trace": [{"r": x[0], "c": x[1], "raw": x[2], "num": x[3], "part": x[4]}
                     for x in got]}
    return dec, out


def _rows_diff(model, q):
    m = re.search(r"两种版本\s*(.+?)\s*的差值[。.]?$", q)
    if not m:
        return None
    c, part = _col(model, m.group(1).strip())
    if c is None:
        return None
    rows = []
    for r in range(max(0, model.he) + 1, len(model.rows)):
        label = _key(model.row_label(r))
        if not label or "total" in label or "subtotal" in label or "小计" in label:
            continue
        rows.append(r)
    if len(rows) != 2:
        return None
    got = []
    for r in rows:
        n, raw = _num(model, r, c, part)
        if n is None:
            return None
        got.append((r, c, raw, n))
    val = round(abs(got[0][3] - got[1][3]), 6)
    dec = {"type": "calc", "subs": [],
           "expr": "%s-%s" % (got[0][2], got[1][2]), "notes": ["via:pairq_rowsdiff"]}
    out = {"value": val, "op": "diff",
           "trace": [{"r": x[0], "c": x[1], "raw": x[2], "num": x[3]} for x in got]}
    return dec, out


def _row_diff(model, q):
    m = re.search(r"(.+?)\s*的\s*(.+?)\s*(?:与|和)\s*(.+?)\s*(?:差值|差额)[。.]?$", q)
    if not m:
        return None
    left = m.group(1).strip()
    rows = model.find_rows(left, top=1)
    if not rows:
        rows = model.find_rows(re.split(r"[中：:]", left)[-1].strip(), top=1)
    if not rows:
        return None
    r = rows[0]["row"]
    got = []
    for f in (m.group(2).strip(), m.group(3).strip()):
        c, part = _col(model, f)
        if c is None:
            return None
        n, raw = _num(model, r, c, part)
        if n is None:
            return None
        got.append((r, c, raw, n, part))
    if got[0][1] == got[1][1]:
        return None
    val = round(abs(got[0][3] - got[1][3]), 6)
    dec = {"type": "calc", "subs": [],
           "expr": "%s-%s" % (got[0][2], got[1][2]), "notes": ["via:pairq_rowdiff"]}
    out = {"value": val, "op": "diff",
           "trace": [{"r": x[0], "c": x[1], "raw": x[2], "num": x[3], "part": x[4]}
                     for x in got]}
    return dec, out


def solve(item, model):
    fam = item.get("family") or ""
    q = item.get("question") or ""
    if fam in ("meta", "structure") or not q:
        return None
    for fn in (_row_diff, _row_sum, _rows_diff):
        got = fn(model, q)
        if got:
            return got
    return None
