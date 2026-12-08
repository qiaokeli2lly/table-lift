# -*- coding: utf-8 -*-
"""表单块与“字段清单”问法：三种题面形态，统一按结构定位，不猜。

1) 提取：<行标签> 的 <字段1>、<字段2>、<字段3>
   同一行按字段逐个取格，返回数组（如发票明细行的 Qty/单价/Cost）。

2) 根据 <行A> 与 <行B> 计算 <行C>
   取两行各自最右的数值相加；结果要和表里 C 行对得上（对不上仍返回，由 verify 记差异）。

3) 提取：<字段名>
   字段名落在表头之上的表单块里（Invoice #…、Pay to:、Customer:、日期）：
   单行格返回整格原文；多行格返回标签行的下一行（公司名/姓名）。

依据：表单/发票的通行读法是 label→value 配对（同格或相邻行），
不是把整格当值，也不是再选一列。所有返回值都带 (r,c,raw) 可复核。
"""

from .text_ops import norm_key as _norm
import re

_DATE = re.compile(r"(\d{1,2}\s+[A-Z][a-z]+\s+\d{4}|[A-Z][a-z]+\s+\d{1,2},?\s+\d{4}|\d{4}[-/年]\d{1,2}[-/月]\d{1,2})")
_NUM = re.compile(r"^[$¥€£]?\s*[-−]?[\d][\d,]*\.?\d*\s*%?$")
_SYN = {"单价": ("@", "单价", "价格", "unit price", "price"),
        "qty": ("qty", "数量"), "quantity": ("qty", "数量"),
        "cost": ("cost", "金额", "合计"), "金额": ("cost", "金额")}




def _rows(model):
    return range(max(0, getattr(model, "he", 0)) + 1, len(model.rows))


def _clean_row(s):
    """去掉表号前缀和“行/列”后缀：'Table 9 Total 行' → 'Total'。"""
    t = re.sub(r"^\s*Table\s*\d+[^\s]*\s*", "", str(s or ""), flags=re.I)
    t = re.sub(r"\s*(?:行|列)\s*$", "", t)
    return t.strip()


def _find_row(model, label):
    want = _norm(_clean_row(label))
    if not want:
        return None
    best = None
    for r in _rows(model):
        t = _norm(model.row_label(r))
        if not t:
            continue
        if t == want or t.startswith(want) or want in t:
            score = 2 if t == want else 1
            if best is None or score > best[0]:
                best = (score, r)
    return best[1] if best else None


def _find_col(model, field):
    want = _norm(field)
    if not want and "#" in str(field):
        for c, v in (model.cols or {}).items():
            if "#" in str(v):
                return c
        return None
    names = [(_norm(v), c) for c, v in (model.cols or {}).items()]
    best = None
    for c, v in (model.cols or {}).items():
        raw = str(v or "")
        n = _norm(raw)
        score = 0
        short = len(n) < 2 or (len(n) < 3 and n.isascii())
        if n and not (short and n != want) and (n == want or want in n or n in want):
            score = 2
        for syn in _SYN.get(field, ()):  # 语义同义词：单价 ↔ @
            if syn == "@":
                if "@" in raw:
                    score = max(score, 1)
            elif _norm(syn) and _norm(syn) in n:
                score = max(score, 1)
        if score and (best is None or score > best[0]):
            best = (score, c)
    return best[1] if best else None


def _last_num(model, r):
    for c in range(model.width - 1, -1, -1):
        t = (model.text(r, c) or "").strip()
        if t and _NUM.match(t):
            return c, t
    return None, None


def _multi_fields(model, q):
    m = re.search(r"提取[:：]\s*(.+?)\s*的\s*(.+?)[。.]?$", q)
    if not m or not re.search(r"[、,，/]", m.group(2)):
        return None
    row_label = m.group(1).strip()
    fields = [x.strip() for x in re.split(r"[、,，/]", m.group(2)) if x.strip()]
    r = _find_row(model, row_label)
    if r is None:
        return None
    vals, tr = [], []
    for f in fields:
        c = _find_col(model, f)
        if c is None:
            return None
        t = (model.text(r, c) or "").strip()
        if not t:
            return None
        vals.append(t)
        tr.append({"r": r, "c": c, "raw": t})
    dec = {"type": "list", "subs": [], "notes": ["via:formq_fields"]}
    return dec, {"value": vals, "trace": tr}


def _row_extract(model, q):
    """提取：<大类> 的 <行> 行 → 该行全部数据列的值（不含行标签列）。"""
    m = re.search(r"提取[:：]\s*(.+?)\s*的\s*(.+?)\s*行[。.]?$", q)
    if not m:
        return None
    rows = model.find_rows("%s 的 %s" % (m.group(1).strip(), m.group(2).strip()), top=1)
    if not rows:
        return None
    r = rows[0]["row"]
    start = (getattr(model, "label_col", None) or 0) + 1
    vals, tr = [], []
    for c in range(start, model.width):
        t = (model.text(r, c) or "").strip()
        if not t:
            continue
        vals.append(t)
        tr.append({"r": r, "c": c, "raw": t})
    if not vals:
        return None
    dec = {"type": "row", "subs": [], "notes": ["via:formq_row"]}
    return dec, {"value": vals, "trace": tr}


def _sum_two_rows(model, q):
    m = re.search(r"根据\s*(.+?)\s*(?:与|和|、)\s*(.+?)\s*计算\s*(.+?)[。.]?$", q)
    if not m:
        return None
    ra, rb = _find_row(model, m.group(1)), _find_row(model, m.group(2))
    if ra is None or rb is None:
        return None
    ca, va = _last_num(model, ra)
    cb, vb = _last_num(model, rb)
    if va is None or vb is None:
        return None

    def num(s):
        return float(re.sub(r"[^\d.\-]", "", s))

    val = round(num(va) + num(vb), 6)
    dec = {"type": "calc", "subs": [], "expr": "%s+%s" % (va, vb),
           "notes": ["via:formq_sum"]}
    out = {"value": val, "trace": [{"r": ra, "c": ca, "raw": va},
                                   {"r": rb, "c": cb, "raw": vb}]}
    return dec, out


def _form_field(model, q):
    m = re.search(r"提取[:：]\s*(.+?)[。.]?$", q)
    if not m:
        return None
    field = m.group(1).strip()
    # “提取：A 的 B”是二维取格（行 A × 列 B），不是表单字段名；
    # 交给 axis/table_extract，避免把表头当字段标签返回。
    if "的" in field:
        return None
    # 日期：直接找表头之上的日期格
    if re.search(r"日期|date", field, re.I):
        for r in range(0, max(0, getattr(model, "he", 0)) + 1):
            for c in range(model.width):
                t = (model.text(r, c) or "").strip()
                if t and _DATE.search(t):
                    return ({"type": "value", "subs": [], "notes": ["via:formq_date"]},
                            {"value": t, "trace": [{"r": r, "c": c, "raw": t}]})
        return None
    # 字段标签：取字段里的英文词（Invoice / Pay to / Customer）或整段
    keys = re.findall(r"[A-Za-z][A-Za-z ]+", field)
    label = (keys[0] if keys else field).strip().lower()
    for r in range(0, max(0, getattr(model, "he", 0)) + 1):
        for c in range(model.width):
            t = (model.text(r, c) or "").strip()
            if not t:
                continue
            head = t.split("\n", 1)[0]
            if not _norm(head).startswith(_norm(label)):
                continue
            lines = [x.strip() for x in t.splitlines() if x.strip()]
            val = t
            if len(lines) >= 2 and re.search(r"姓名|名称|公司|name", field, re.I):
                val = lines[1]
            return ({"type": "value", "subs": [], "notes": ["via:formq_label"]},
                    {"value": val, "trace": [{"r": r, "c": c, "raw": val}]})
    return None


def solve(item, model):
    fam = item.get("family") or ""
    q = item.get("question") or ""
    if fam in ("meta", "structure") or not q:
        return None
    for fn in (_multi_fields, _row_extract, _sum_two_rows, _form_field):
        got = fn(model, q)
        if got:
            return got
    return None
