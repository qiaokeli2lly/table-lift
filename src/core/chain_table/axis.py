# -*- coding: utf-8 -*-
"""时段表（行=时间区间、列=场次/天）的三个通用算子。

依据（五步第三步查过的外部资料）：
- JAD Apps 的日程抽取指南：时间必须解析成起止再相减才能得到时长，
  原样当字符串存下来是没用的；
- ImageToTable 的值班表：时长是“结束时间 − 开始时间”的计算列，不是读出来的格；
- TAPAS / TAPEX：答案由“选格 + 算子”得到，格与行头/列头的关联是显式的；
  “哪些天有 X”= 先选含 X 的格，再投影到列头。

触发只看结构（≥3 行行标签能解析成时间区间），不看文件名、不看题号。
"""
import re

_T = re.compile(r"(\d{1,2})\s*[:：]\s*(\d{2})")
_TIME_ASK = re.compile(r"(持续|时长|多久|几小时|几分钟|多少分钟|多少小时)")
_DAYS_ASK = re.compile(r"(哪些\s*天|哪几天|哪些\s*day|哪些日|哪几日|哪些列|哪几列)", re.I)
_THEME_ASK = re.compile(r"(主题|副标题)")


def _norm(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


def times(text):
    return [int(h) * 60 + int(m) for h, m in _T.findall(str(text or ""))]


def interval(text):
    ts = times(text)
    if len(ts) < 2:
        return None
    a, b = ts[0], ts[1]
    if b <= a:
        b += 24 * 60
    return a, b


def fmt_iv(iv):
    return "%02d:%02d-%02d:%02d" % (iv[0] // 60, iv[0] % 60, iv[1] // 60 % 24, iv[1] % 60)


def duration_minutes(text):
    iv = interval(text)
    return None if not iv else iv[1] - iv[0]


def row_interval(model, r):
    """行标签可能被拆到多列（"9:30" c0、"|" c1、"12:00" c2），先看标签再看整行。

    只写一个时间（"21:30"）的行是“从此刻起”，结束取下一行的时间标记——
    日程表最后两个时段常这样写（21:30 阶段复盘 / 22:00 晚间休息）。
    """
    lab = model.row_label(r)
    iv = interval(lab)
    if iv:
        return iv
    joined = " ".join(model.text(r, c) for c in range(min(4, model.width)))
    iv = interval(joined)
    if iv:
        return iv
    ts = times(lab) or times(joined)
    if len(ts) == 1:
        start = ts[0]
        for rr in range(r + 1, len(model.rows)):
            nxt = times(model.row_label(rr)) or times(
                " ".join(model.text(rr, c) for c in range(min(4, model.width))))
            if nxt and nxt[0] > start:
                return start, nxt[0]
    return None


def is_axis(model):
    """≥3 行行标签是时间区间 → 时段表。别的表型一律不碰。"""
    n = 0
    for r in range(model.he + 1, len(model.rows)):
        if row_interval(model, r):
            n += 1
    return n >= 3


def header_main(model, c):
    t = (model.header_of(c) or "").strip()
    return t.splitlines()[0].strip() if t else ""


def header_sub(model, c):
    t = (model.header_of(c) or "").strip()
    lines = [x.strip() for x in t.splitlines() if x.strip()]
    return " ".join(lines[1:]) if len(lines) > 1 else ""


def cols_with(model, needle, row=None):
    """含 needle 的格 → 去重升序的列号（跳过行标签列 c0）。"""
    key = _norm(needle)
    if not key:
        return []
    rows = [row] if isinstance(row, int) and 0 <= row < len(model.rows) \
        else range(model.he + 1, len(model.rows))
    out = []
    for r in rows:
        for c in range(1, model.width):
            if key in _norm(model.text(r, c)) and c not in out:
                out.append(c)
    return sorted(out)


def _terms(q):
    """题面里的候选词：先引号，再按标点切开的中文/字母片段。"""
    out = []
    for m in re.finditer(r"[“\"「『]([^”\"」』]{1,16})[”\"」』]", q):
        out.append(m.group(1))
    for m in re.finditer(r"[\u4e00-\u9fa5A-Za-z0-9]{2,10}", q):
        out.append(m.group(0))
    seen, uniq = set(), []
    for t in out:
        k = _norm(t)
        if k and k not in seen:
            seen.add(k)
            uniq.append(t)
    return uniq


def _frags(term):
    """一个词的所有连续片段（长的在前）：'复盘的持续时间' → '复盘' 也能命中。"""
    k = _norm(term)
    out = []
    for L in range(min(8, len(k)), 1, -1):
        for i in range(0, len(k) - L + 1):
            out.append(k[i:i + L])
    return out


def is_banner(model, r):
    """整行同文 = 跨列横幅（"自由调整 + 午餐""阶段复盘 + 明确次日目标"）。

    这类行是时段级说明，不是某一天的卡片；题面只写一个词时优先它。
    """
    vals = [_norm(model.text(r, c)) for c in range(1, model.width)]
    vals = [v for v in vals if v]
    return len(vals) >= 2 and len(set(vals)) == 1


def find_row(model, q):
    """按题面词找行：命中片段最长的优先；同一片段命中多行时，整行横幅优先。"""
    for t in _terms(q):
        for k in _frags(t):
            if len(k) < 2:
                continue
            hits = []
            for r in range(model.he + 1, len(model.rows)):
                if not row_interval(model, r):
                    continue
                row_txt = _norm(" ".join(model.text(r, c) for c in range(model.width)))
                if k in row_txt:
                    hits.append(r)
            if hits:
                for r in hits:
                    if is_banner(model, r):
                        return r
                return hits[0]
    return None


def find_row_by_time(model, q):
    ts = times(q)
    if len(ts) < 2:
        return None
    for r in range(model.he + 1, len(model.rows)):
        iv = row_interval(model, r)
        if iv and iv[0] == ts[0]:
            return r
    return None


def needle(model, q):
    """清单题的标签词：引号优先；否则取在数据格里能命中的最长片段。"""
    for t in _terms(q):
        k = _norm(t)
        if len(k) >= 2 and cols_with(model, k):
            return t
    return ""


def solve(item, model):
    """返回 (dec, outs)；不归本类表/本题时返回 None，绝不抢别的题。"""
    if not is_axis(model):
        return None
    q = item.get("question") or ""
    af = item.get("af") or "string"

    # 1 时长：行=时间区间 → 结束减开始（分钟/小时）
    if af == "number" and _TIME_ASK.search(q):
        r = find_row_by_time(model, q)
        if r is None:
            r = find_row(model, q)
        if r is None:
            return None
        iv = row_interval(model, r)
        if not iv:
            return None
        unit = "hours" if re.search(r"小时|hours?", q, re.I) else "minutes"
        val = (iv[1] - iv[0]) / 60.0 if unit == "hours" else float(iv[1] - iv[0])
        sub = {"op": "duration", "row": r, "unit": unit, "grounded": True}
        out = {"value": val, "op": "duration", "unit": unit,
               "trace": [{"r": r, "c": 0, "raw": fmt_iv(iv), "num": iv[1] - iv[0]}]}
        return ({"type": "duration", "subs": [sub], "notes": ["via:axis_duration"],
                 "periods": [], "rows": [r], "cols": []},
                [{"sub": sub, "out": out, "issues": [], "conf": 0.9}])

    # 2 清单：哪些天/哪些列含某个标签 → 命中的格投影到列名
    if af == "json_array" and _DAYS_ASK.search(q):
        nd = needle(model, q)
        if not nd:
            return None
        r = find_row_by_time(model, q)
        cols = cols_with(model, nd, r)
        if not cols:
            return None
        vals, trace = [], []
        for c in cols:
            name = header_main(model, c) or (model.header_of(c) or "").strip()
            if name and name not in vals:
                vals.append(name)
            for rr in ([r] if isinstance(r, int) else range(model.he + 1, len(model.rows))):
                if _norm(nd) in _norm(model.text(rr, c)):
                    trace.append({"r": rr, "c": c, "raw": model.text(rr, c)[:40],
                                  "num": None})
                    break
        sub = {"op": "cols_where", "text": nd, "row": r, "grounded": True}
        out = {"value": vals, "op": "cols_where", "trace": trace}
        return ({"type": "cols_where", "subs": [sub], "notes": ["via:axis_cols"],
                 "periods": [], "rows": [], "cols": cols},
                [{"sub": sub, "out": out, "issues": [], "conf": 0.85}])

    # 3 表头副标题：列名下面那一行是主题/说明
    if af == "string" and _THEME_ASK.search(q):
        qn = _norm(q)
        for c in range(1, model.width):
            main, sub = header_main(model, c), header_sub(model, c)
            if not (main and sub):
                continue
            if _norm(main) and _norm(main) in qn:
                row = model.he
                s = {"op": "cell", "row": row, "col": c, "seg": 1, "grounded": True}
                out = {"value": sub, "op": "cell",
                       "trace": [{"r": row, "c": c, "raw": sub, "num": None}]}
                return ({"type": "value", "subs": [s], "notes": ["via:axis_subtitle"],
                         "periods": [], "rows": [row], "cols": [c]},
                        [{"sub": s, "out": out, "issues": [], "conf": 0.85}])
    return None
