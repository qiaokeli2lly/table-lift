# -*- coding: utf-8 -*-
"""单值题的规则兜底。

只接主链已经判“无值”的题：字段先按行/列/横向键值取，再处理
“第二个物品名称”“1.1 表第一个水流值”这类带序号的题面。
"""
import re

from . import arrayq


def _field(q):
    m = re.search(r"提取[“\"](.+?)[”\"]", q or "")
    if m:
        return m.group(1).strip()
    m = re.search(r"提取[:：]\s*(.+?)[。？?]?$", q or "")
    return m.group(1).strip() if m else ""


def _ordinal(f):
    cn = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    m = re.search(r"第([一二三四五六七八九十\d]+)(?:个|项|行|条|名)?(.+)$", f)
    if not m:
        return None
    n = cn.get(m.group(1)) or (int(m.group(1)) if m.group(1).isdigit() else 0)
    return n, m.group(2).strip()


def _nth_item(model, n, what):
    """第 n 个物品名称/规格：取含“物品/名称”表里第 n 个非表头文本。"""
    vals = []
    for r in range(max(0, model.he) + 1, len(model.rows)):
        for c in range(model.width):
            t = (model.text(r, c) or "").strip()
            if not t or len(t) < 2:
                continue
            # 跳过纯数字/单位
            if re.fullmatch(r"[\d.,%()/≤≥<> -]+", t):
                continue
            if t not in vals:
                vals.append(t)
    return vals[n - 1] if 0 < n <= len(vals) else None


def _section_first(model, f):
    """1.1 表第一个水流值：先落 1.1 段，再取该段第一个数值。"""
    m = re.search(r"(\d+\.\d+)\s*表.*?第([一二三四五六七八九十\d]+)个(.+)", f)
    if not m:
        return None
    sec, nth, metric = m.group(1), m.group(2), m.group(3)
    cn = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5}
    n = cn.get(nth) or (int(nth) if nth.isdigit() else 1)
    start = None
    for r in range(len(model.rows)):
        if sec in (model.row_label(r) or "") or sec in " ".join(
                model.text(r, c) or "" for c in range(model.width)):
            start = r
            break
    if start is None:
        return None
    nums = []
    for r in range(start + 1, len(model.rows)):
        lab = model.row_label(r) or ""
        if re.match(r"\d+\.\d+\s", lab):
            break
        for c in range(model.width):
            t = (model.text(r, c) or "").strip()
            v = arrayq.parse_num(t) if t else None
            if v is not None:
                nums.append(v)
    return nums[n - 1] if 0 < n <= len(nums) else None


def _name_score(model, f):
    m = re.match(r"^(.+?)(分数|成绩|得分)$", f)
    if not m:
        return None
    name = m.group(1).strip()
    for r in range(len(model.rows)):
        cells = [model.text(r, c) or "" for c in range(model.width)]
        if not any(name in x for x in cells):
            continue
        for c in reversed(range(model.width)):
            v = arrayq.parse_num(cells[c])
            if v is not None:
                return v
    return None


def _pair(model, f):
    m = re.match(r"^(.+?)\s+的\s+(.+)$", f)
    if not m:
        return None
    rw, cw = m.group(1).strip(), m.group(2).strip()
    rows = model.find_rows(rw, top=2)
    cols = model.find_columns(cw, top=3)
    if not cols:
        yc = arrayq._year_col(model, cw)
        cols = [{"col": yc}] if yc is not None else []
    if rows and cols:
        for c in cols:
            for rr in range(rows[0]["row"], min(len(model.rows), rows[0]["row"] + 3)):
                v = (model.text(rr, c["col"]) or "").strip()
                if v:
                    return v
    if rows:
        return arrayq._row_value(model, rows[0]["row"], rw)
    return None


def _section_year(model, f):
    m = re.match(r"^(.+?表)中\s*(20\d{2})\s*E?\s*(.+)$", f)
    if not m:
        m = re.match(r"^(.+?表)中\s*(20\d{2}E)\s*(.+)$", f)
    if not m:
        return None
    section, year, metric = m.group(1), m.group(2), m.group(3).strip()
    # 一页左右并排两张表：先找“利润表”所在的块，再在同一块内找年份列和科目行
    sec_r = sec_c = None
    for r in range(len(model.rows)):
        for c in range(model.width):
            if section in (model.text(r, c) or ""):
                sec_r, sec_c = r, c
                break
        if sec_r is not None:
            break
    if sec_r is None:
        return None
    yc = None
    for c in range(sec_c, model.width):
        if year in (model.text(sec_r, c) or ""):
            yc = c
            break
    if yc is None:
        yc = arrayq._year_col(model, year)
    if yc is None:
        return None
    for r in range(sec_r + 1, len(model.rows)):
        if any(metric in (model.text(r, c) or "") for c in range(sec_c, model.width)):
            v = (model.text(r, yc) or "").strip()
            if v:
                return v
    return None


def explicit(item, model):
    """题面把行和列都写死时，直接做行列交汇；只回强匹配。"""
    q = item.get("question") or ""
    m = re.search(r"提取[：:]\s*(.+?)[。？?]?$", q)
    if not m:
        return None
    body = m.group(1).strip()
    if " 中 " in body:
        left, rest = body.split(" 中 ", 1)
        if " 的 " not in rest:
            return None
        mid, attr = rest.split(" 的 ", 1)
        row_word, col_word = left.strip(), mid.strip()
        if attr.strip() not in ("值", "分数", "得分", "数值"):
            col_word = (col_word + " " + attr).strip()
    else:
        return None
    rows = model.find_rows(row_word, top=2)
    if not rows:
        return None
    cols = []
    for c in range(model.width):
        h = model.header_of(c) or ""
        if arrayq._clean(col_word) and arrayq._clean(col_word) in arrayq._clean(h):
            cols.append(c)
    if not cols:
        return None
    for c in cols:
        v = (model.text(rows[0]["row"], c) or "").strip()
        if v:
            return arrayq._numify(arrayq._normalize_text(v))
    return None


def _plain_year(model, f):
    m = re.match(r"^(20\d{2})\s*E?\s*(.+)$", f)
    if not m:
        return None
    year, metric = m.group(1) + ("E" if "E" in f[:6] else ""), m.group(2).strip()
    rows = model.find_rows(metric, top=2)
    if not rows:
        return None
    cols = []
    for c in range(model.width):
        if year in (model.header_of(c) or ""):
            cols.append(c)
    if not cols:
        yc = arrayq._year_col(model, year)
        cols = [yc] if yc is not None else []
    for c in cols:
        for rr in rows:
            v = (model.text(rr["row"], c) or "").strip()
            if v:
                return v
    return None


def _label_right(model, f):
    """字段名就在横向表单的标签格里：取同一行右侧最近的非空值。"""
    key = arrayq._clean(f)
    if not key:
        return None
    for r in range(len(model.rows)):
        for c in range(model.width):
            t = model.text(r, c) or ""
            if key not in arrayq._clean(t):
                continue
            for cc in range(c + 1, model.width):
                v = (model.text(r, cc) or "").strip()
                if v and arrayq._clean(v) != arrayq._clean(t):
                    return v
    return None


def _nth_student(model, n):
    """第 N 名学生：表头含姓名/学生，按姓名列向下取第 N 个非空值。"""
    for r in range(len(model.rows)):
        cells = [model.text(r, c) or "" for c in range(model.width)]
        if any("姓名" in x for x in cells):
            col = next((c for c, x in enumerate(cells) if "姓名" in x), 0)
            vals = []
            for rr in range(r + 1, len(model.rows)):
                v = (model.text(rr, col) or "").strip()
                if v and len(v) <= 8 and not re.search(r"\d", v):
                    vals.append(v)
            return vals[n - 1] if 0 < n <= len(vals) else None
    return None


def solve(item, model):
    f = _field(item.get("question") or "")
    if not f:
        return None
    v = _section_year(model, f)
    if v:
        return {"type": "single", "subs": [], "notes": ["via:singleq_sy"]}, \
            {"value": arrayq._numify(v), "trace": []}
    v = _plain_year(model, f)
    if v:
        return {"type": "single", "subs": [], "notes": ["via:singleq_year"]}, \
            {"value": arrayq._numify(v), "trace": []}
    v = _pair(model, f)
    if v:
        return {"type": "single", "subs": [], "notes": ["via:singleq_pair"]}, \
            {"value": arrayq._numify(arrayq._normalize_text(v)), "trace": []}
    v = _label_right(model, f)
    if v:
        return {"type": "single", "subs": [], "notes": ["via:singleq_label"]}, \
            {"value": arrayq._numify(arrayq._normalize_text(v)), "trace": []}
    v = arrayq._one(f, item, model)
    if v is not arrayq._MISS:
        return {"type": "single", "subs": [], "notes": ["via:singleq"]}, \
            {"value": v, "trace": []}
    od = _ordinal(f)
    if od:
        n, what = od
        if any(k in what for k in ("物品", "名称", "项目")):
            v = _nth_item(model, n, what)
            if v:
                return {"type": "single", "subs": [], "notes": ["via:singleq_ord"]}, \
                    {"value": v, "trace": []}
        if any(k in what for k in ("学生", "同学")):
            v = _nth_student(model, n)
            if v:
                return {"type": "single", "subs": [], "notes": ["via:singleq_student"]}, \
                    {"value": v, "trace": []}
    v = _section_first(model, f)
    if v is not None:
        return {"type": "single", "subs": [], "notes": ["via:singleq_sec"]}, \
            {"value": v, "trace": []}
    v = _name_score(model, f)
    if v is not None:
        return {"type": "single", "subs": [], "notes": ["via:singleq_name"]}, \
            {"value": v, "trace": []}
    return None
