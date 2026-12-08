# -*- coding: utf-8 -*-
"""数值写法归一：把表里"人一眼看懂、机器容易读错"的写法转成可比较的数。

人读时的四条：
  1. 括号 = 负号      (459) → -459
  2. $ / ¥ / € / % 是换算符，不是数值   $ 79,268 → 79268
  3. 单独的「-」「–」「—」= 无/零，不是缺测     - → 0 但标 kind="dash"
  4. 千分位逗号不是小数点      12,371 → 12371；而 1,25（欧式）要看小数位

返回 (value, kind)：
  kind = "num"   普通数
         "pct"   百分数，value 是原数字（90 → 90.0，不除 100，保留表面写法）
         "dash"  横线（无/零）
         "none"  不是数值
"""
import re

DASHES = {"-", "–", "—", "－", "−"}
CUR = "$¥€£"
_NUM = re.compile(r"^[-+]?\d+(?:\.\d+)?$")


def norm(t):
    s = str(t if t is not None else "").strip()
    if not s:
        return None, "none"
    if s in DASHES:
        return 0.0, "dash"
    s2 = s.replace("\u00a0", " ").strip()
    for ch in CUR:
        s2 = s2.replace(ch, "")
    s2 = s2.replace(" ", "")
    pct = s2.endswith("%")
    if pct:
        s2 = s2[:-1]
    if "," in s2 and "." not in s2:
        if re.fullmatch(r"[-+]?\d{1,3}(,\d{3})+", s2):
            s2 = s2.replace(",", "")            # 千分位：12,371
        elif re.fullmatch(r"[-+]?\d+,\d{1,2}", s2):
            s2 = s2.replace(",", ".")           # 欧式小数：1,25
        else:
            s2 = s2.replace(",", "")
    neg = False
    if s2.startswith("(") and s2.endswith(")"):
        neg = True
        s2 = s2[1:-1]
    if s2.startswith("−") or s2.startswith("－"):
        neg = True
        s2 = s2[1:]
    if not _NUM.match(s2):
        # 1,25 这类欧式小数：只有一个逗号且后面不是三位
        m = re.fullmatch(r"([-+]?\d+),(\d{1,2})", s2)
        if m:
            s2 = m.group(1) + "." + m.group(2)
        else:
            return None, "none"
    v = float(s2)
    if neg:
        v = -v
    return v, ("pct" if pct else "num")


def same(a, b, tol=1e-6):
    """两个格子是不是同一个数（用于比对模型读数和金标）。"""
    va, ka = norm(a)
    vb, kb = norm(b)
    if ka == "none" or kb == "none":
        return str(a).strip() == str(b).strip()
    if ka == "dash" and kb == "dash":
        return True
    if (ka == "dash") != (kb == "dash"):
        return abs(va - vb) < tol           # 0 和 "-" 视为同一个数
    if (ka == "pct") != (kb == "pct"):
        return False
    return abs(va - vb) <= max(tol, abs(vb) * 1e-9)


def fmt(t):
    """答题时的规范写法：去掉货币符、空格，保留括号负号和百分号。"""
    s = str(t if t is not None else "").strip()
    for ch in CUR:
        s = s.replace(ch, "")
    return s.strip()
