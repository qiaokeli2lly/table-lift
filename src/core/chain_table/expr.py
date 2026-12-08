# -*- coding: utf-8 -*-
"""受限算式：把“几个格子的加减乘除”编译成 refs + formula，由代码求值。

只支持三种形状，别的宁可不解：
1) 多期合计：同一行的 2024E/2025E/2026E（或本期/上期）相加；
2) 多行合计：问题里用 + 连起来的几项（应收账款+应收票据+…）在同一列相加；
3) 两格差额：A 比 B 多/少多少。

不做自由表达式、不做自由代码：formula 由这里生成，执行端只认 refs 与四则运算，
这样既能算，又能被 verify 逐格复算。
"""
import re

_NUM = re.compile(r"(20\d{2})\s*(?:E|年)?", re.I)
_RANGE = re.compile(r"(20\d{2})\s*[-–—~至到]\s*(20\d{2})\s*(?:E|年)?")
_PERIOD = re.compile(r"(本期末|上期末|期末|期初|本期|上期|年初|年末|本年|上年)")
_SUM = re.compile(r"(合计|总计|之和|总和|总共|共计)")
_DIFF = re.compile(r"(多多少|少多少|差额|相差|之差|减去|比.+?多|比.+?少)")
_NOISE = re.compile(r"(本期|上期|期末|期初|年初|年末|本年|上年|合计|总计|金额|是多少|分别为|分别是|多少|为|的|各)")


def _norm(s):
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", s or "").lower()


def _col_for_token(model, tok):
    """期别/年份 → 列号：先按表头包含，再按年份数字相等。"""
    nt = _norm(tok)
    if not nt:
        return None
    for c in range(model.width):
        if nt and nt in _norm(model.header_of(c)):
            return c
    m = re.fullmatch(r"(20\d{2})e?", nt)
    if m:
        year = m.group(1)
        for c in range(model.width):        # 表头可能写 2022A / 2022年 / FY2022
            if year in _norm(model.header_of(c)):
                return c
    return None


def _tokens(q):
    """问题里点名的期别/年份，按出现顺序去重。"""
    out = []
    for m in _RANGE.finditer(q):
        a, b = int(m.group(1)), int(m.group(2))
        if 0 < b - a <= 8:
            out.extend(f"{y}E" if "E" in m.group(0).upper() else str(y)
                       for y in range(a, b + 1))
    for m in _NUM.finditer(q):
        out.append(m.group(0).strip())
    for m in _PERIOD.finditer(q):
        out.append(m.group(1))
    seen, uniq = set(), []
    for t in out:
        k = _norm(t)
        if k and k not in seen:
            seen.add(k)
            uniq.append(t)
    return uniq


def _clean(seg):
    return _NOISE.sub("", seg or "").strip(" ，,、。？?：:")


def _row_of(model, text):
    try:
        rs = model.find_rows(text, top=1)
    except Exception:
        return None
    return int(rs[0]["row"]) if rs else None


def _period_col(model, q):
    for p in ("本期末", "期末", "本期", "年初", "年末", "本年"):
        if p in q:
            cols = model.columns_for_period("current" if p in ("本期末", "期末", "本期", "本年") else "prior")
            if cols:
                return cols[-1]
    return None


def _is_num(model, r, c):
    from .flat import parse_num
    return parse_num(model.text(r, c)) is not None


def plan(q, model, rows=None, links=None):
    """返回一个 expr 子算子；拿不准返回 None（宁可不解，也不给错数）。"""
    if not _SUM.search(q):
        return None
    tok_cols = []
    missing_year = False
    for t in _tokens(q):
        c = _col_for_token(model, t)
        if c is not None and c not in tok_cols:
            tok_cols.append(c)
        elif re.fullmatch(r"20\d{2}e?", _norm(t)):
            missing_year = True            # 点名了这一年但表里没这列：绝不能只加一半
    row = int(rows[0]["row"]) if rows else None
    if row is None:
        data = [r for r in range(max(0, model.he) + 1, len(model.rows))
                if any(model.text(r, c) for c in range(model.width))]
        row = data[0] if len(data) == 1 else None

    # 3 年合计但表里只有 2 年：不能退化成“取一年当答案”，如实记不可解
    if missing_year and _SUM.search(q):
        return {"op": "cell", "grounded": False, "ung": "E_period_incomplete",
                "row": None, "col": None}

    # 1) 多期合计：同一行、多列
    if len(tok_cols) >= 2 and row is not None and not missing_year:
        refs = [{"row": row, "col": c} for c in tok_cols]
        return {"op": "expr", "grounded": True, "refs": refs,
                "formula": "+".join(f"{{v{i}}}" for i in range(len(refs))),
                "notes": ["expr:多期合计"]}

    # 2) 多行合计：问题里用 + 连起来的几项，同一列相加
    segs = [_clean(s) for s in re.split(r"[+＋]", q.split("？")[0])]
    segs = [s for s in segs if len(s) >= 2]
    if len(segs) >= 2:
        rs = [_row_of(model, s) for s in segs]
        if all(r is not None for r in rs) and len({*rs}) == len(rs):
            col = _period_col(model, q)
            if col is None or not all(_is_num(model, r, col) for r in rs):
                col = None
                for c in range(model.width - 1, 0, -1):   # 换一列全都能解析的
                    if all(_is_num(model, r, c) for r in rs):
                        col = c
                        break
            if col is not None:
                refs = [{"row": r, "col": col} for r in rs]
                return {"op": "expr", "grounded": True, "refs": refs,
                        "formula": "+".join(f"{{v{i}}}" for i in range(len(refs))),
                        "notes": ["expr:多行合计"]}
    return None


def evaluate(formula, nums):
    """只认花括号占位符与四则运算的求值器；任何别的节点直接报错。"""
    import ast
    expr = formula or ""
    for i, v in enumerate(nums):
        expr = expr.replace("{v%d}" % i, repr(float(v)))
    node = ast.parse(expr, mode="eval")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if isinstance(n.op, ast.Div):
                return a / b
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        raise ValueError("expr_node")

    return ev(node)


def diff_plan(q, model, links):
    """两格差额：A 比 B 多/少多少。A、B 各自用词面找行，期别沿用问句。"""
    if not _DIFF.search(q):
        return None
    return None
