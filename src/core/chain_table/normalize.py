# -*- coding: utf-8 -*-
"""口径与单位归一：把“万元/本期/期末”这些口语轴变成可比较的枚举。

为什么单独一层：单位错了答案整体差 10^4，期别错了答案取错列，
这两类错误在回归里看不出来（格式合法、数值也像），必须显式建模。

规则只认写法，不认表名、不认文件名：
- 金额单位：元/千元/万元/百万元/亿元，取“单位：X”或表头里的括号说明；
- 期别：本期/期末/年末 → current；上期/期初/年初 → prior；
  带年份的日期列按年份先后判 current/prior；
- 表头路径：多层表头要按列纵向拼成完整路径，不能只留最近一级。
"""
import re

# ---------- 金额单位 ----------
_SCALE = [
    ("亿元", 1e8), ("百万元", 1e6), ("万元", 1e4), ("千元", 1e3), ("元", 1.0),
]

_UNIT_RE = re.compile(r"[（(]?\s*单位\s*[：:]\s*([^）)\n]+)[）)]?")
_PCT_RE = re.compile(r"%|％|百分比")


def money_unit(text):
    """从一段文字里取金额单位，取不到返回 ''。长单位优先（万元 > 元）。"""
    s = str(text or "")
    m = _UNIT_RE.search(s)
    if m:
        s = m.group(1)
    for name, _ in _SCALE:
        if name != "元" and name in s:
            return name
    # 单字“元”太容易被“美元/欧元/日元”误伤：只认显式写法
    if re.search(r"(单位\s*[:：]\s*元|人民币元|[（(]元[)）]|^元$)", s):
        return "元"
    return ""


def scale_of(unit):
    for name, k in _SCALE:
        if name == (unit or ""):
            return k
    return 1.0


def to_yuan(value, unit):
    try:
        return float(value) * scale_of(unit)
    except (TypeError, ValueError):
        return None


def is_pct(text):
    return bool(_PCT_RE.search(str(text or "")))


# ---------- 期别 ----------
_CURRENT = ("本期", "本年", "期末", "年末", "本期数", "本期金额", "本期发生额",
            "期末余额", "年末余额", "本年累计", "本年数", "本月", "当月")
_PRIOR = ("上期", "上年", "期初", "年初", "上期数", "上期金额", "上期发生额",
          "期初余额", "年初余额", "上年同期", "上月")

_YEAR_RE = re.compile(r"(20\d{2})\s*年")


def period_of(text):
    """表头文字 → 'current' / 'prior' / 'both' / ''。先看词，再看年份先后。"""
    s = str(text or "")
    if not s:
        return ""
    cur = any(w in s for w in _CURRENT)
    pri = any(w in s for w in _PRIOR)
    if cur and pri:
        return "both"
    if cur:
        return "current"
    if pri:
        return "prior"
    y = _YEAR_RE.search(s)
    if y:
        return "year:" + y.group(1)
    return ""


def period_axis(names):
    """列名表 {c: name} → {c: 'current'/'prior'}；年份轴按年份倒序取前两名。"""
    raw = {c: period_of(n) for c, n in (names or {}).items()}
    out = {}
    years = sorted({v.split(":", 1)[1] for v in raw.values() if v.startswith("year:")},
                   reverse=True)
    for c, v in raw.items():
        if v in ("current", "prior"):
            out[c] = v
        elif v.startswith("year:") and len(years) >= 2:
            out[c] = "current" if v.split(":", 1)[1] == years[0] else "prior"
    return out


def ask_periods(question):
    """问句要哪几个期别，按出现顺序。没提返回 []。"""
    q = str(question or "")
    got = []
    if any(w in q for w in ("本期", "期末", "年末", "本年")):
        got.append("current")
    if any(w in q for w in ("上期", "期初", "年初", "上年")):
        got.append("prior")
    return got


def ask_unit(question):
    """问句明确要求的金额单位；没要求返回 ''（不擅自换算）。"""
    q = str(question or "")
    m = re.search(r"(?:多少|合|折合|换算成?|相当于)\s*(亿元|百万元|万元|千元|元)", q)
    if m:
        return m.group(1)
    return money_unit(q)


# ---------- 行标签净化 ----------
_PREFIX = re.compile(r"^\s*(?:其中|减|加|小计|合计|总计|一|二|三|四|五|六|七|八|九|十|"
                     r"\d+|[（(][一二三四五六七八九十\d]+[)）])?\s*[:：、.．)）]\s*")


def clean_label(text):
    """去掉行标签的编号与增减前缀：'减：营业成本'→'营业成本'、'一、营业收入'→'营业收入'。"""
    s = str(text or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _PREFIX.sub("", s).strip()
    return s.rstrip("：:").strip()


def label_keys(text):
    """行标签的多种可比写法：原文、去前缀、去尾部括号说明、括号前的头部。"""
    s = str(text or "").strip()
    out = [s]
    c = clean_label(s)
    out.append(c)
    out.append(re.sub(r"[（(][^）)]*[）)]", "", c).strip())
    head = re.split(r"[（(：:，,、]", c)[0].strip()
    if len(head) >= 2:
        out.append(head)
    seen, uniq = set(), []
    for k in out:
        if k and k not in seen:
            seen.add(k)
            uniq.append(k)
    return uniq


# ---------- 表头路径 ----------
def header_path(occ, header_rows, col):
    """一列的表头路径：纵向拼接表头区里每一层的文字（同层合并只留一次）。"""
    parts = []
    for r in range(max(0, header_rows)):
        cell = occ.get((r, col))
        if cell is None:
            continue
        t = (cell.text or "").strip()
        if not t:
            continue
        if parts and parts[-1] == t:
            continue
        parts.append(t)
    return "/".join(parts)


def cell_period(col_path):
    """列路径 → 期别。多层表头取最后出现的那一级。"""
    p = period_of(col_path)
    if p:
        return p
    for part in reversed(str(col_path or "").split("/")):
        p = period_of(part)
        if p:
            return p
    return ""
