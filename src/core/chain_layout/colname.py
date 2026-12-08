# -*- coding: utf-8 -*-
"""列名降级：把"其实是数据"的东西从列名里摘出来。

人读时的判据（077.p1 就是这么看出来的）：
  表头最左边那一格如果是个**数字**，而它下面整列都是文字标签，
  那这个数字是首行数据，不是列名 —— 列名应当是空。

反过来，如果**多列列名都是数字**（080 的 2012/2013/2014…），
那是年份表头，一个都不能动。
"""
from . import valnum


def _last(c):
    p = (c.get("path") or []) if isinstance(c, dict) else []
    return str(p[-1] if p else "").strip()


def demote_numeric_first(sec):
    cols = sec.get("columns") or []
    rows = sec.get("rows") or []
    if len(cols) < 3 or not rows:
        return False
    v, kind = valnum.norm(_last(cols[0]))
    if kind != "num":
        return False
    rest = [_last(c) for c in cols[1:]]
    numeric_rest = [r for r in rest if r and valnum.norm(r)[1] == "num"]
    if len(numeric_rest) >= max(2, len(rest) - 1):
        return False                      # 年份表头，不动
    # 第 1 列的内容必须是文字（至少 2/3 的行首不是数字）
    body = [str(r[0]).strip() for r in rows if r and str(r[0]).strip()]
    if not body:
        return False
    text_like = sum(1 for x in body if valnum.norm(x)[1] == "none")
    if text_like < 0.6 * len(body):
        return False
    cols[0] = {"path": [""], "width": 1}
    sec["columns"] = cols
    return True
