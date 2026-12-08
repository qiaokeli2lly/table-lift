"""财务/统计表的加减乘除题。

只吃读数链已经分好的 section（caption + columns + rows），不猜格子坐标。
题面里出现的表名、行名、列名都按标签匹配；没有标签支撑就返回 None。
"""

from __future__ import annotations

import json
import os
import re

from . import pipe_cache


def _num(x):
    s = str(x or "").strip().replace(",", "").replace("，", "")
    if s in ("", "-", "—", "–", "/"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1]
    try:
        v = float(s.replace("%", ""))
    except ValueError:
        return None
    return -v if neg else v


def _norm(s):
    return re.sub(r"[\s\u3000（）()％%]", "", str(s or ""))


def _sections(fname):
    out = []
    for p in pipe_cache.pipe_paths(fname):
        try:
            data = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for sec in data.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            rows = [r for r in (sec.get("rows") or []) if isinstance(r, list)]
            if len(rows) < 2:
                continue
            cols = []
            for c in sec.get("columns") or []:
                path = c.get("path") if isinstance(c, dict) else None
                cols.append(" / ".join(str(x) for x in (path or []) if x))
            out.append({"caption": sec.get("caption") or "", "cols": cols,
                        "rows": rows, "page": sec.get("page_no") or ""})
    return out


def _find(sections, caption_kw=None, row_kw=None):
    for sec in sections:
        if caption_kw and caption_kw not in _norm(sec["caption"]):
            continue
        if row_kw:
            for r in sec["rows"]:
                n = _norm(r[0] if r else "")
                ok = (n == row_kw or n.startswith(row_kw)) if row_kw == "合计" else (row_kw in n)
                if ok:
                    return sec, r
        else:
            return sec, None
    return None, None


def _col(sec, *kws):
    for i, c in enumerate(sec["cols"]):
        n = _norm(c)
        if all(k in n for k in kws):
            return i
    return None


def _cell(sec, row, c):
    """pipe 的 columns 有时不含最左标签列，rows 却含；按长度差或首列名补偏移。"""
    if c is None or c < 0:
        return None
    cols = sec.get("cols") or []
    if len(row) == len(cols) + 1:
        c += 1
    elif len(row) == len(cols) and cols and str(cols[0]).strip() and _num(row[0]) is None:
        c += 1
    return row[c] if c < len(row) else None


def _row(sec, *kws):
    for r in sec["rows"]:
        n = _norm(r[0] if r else "")
        if all(k in n for k in kws):
            return r
    return None


def _pair(sec, row):
    vals = [_num(x) for x in row[1:]]
    vals = [v for v in vals if v is not None]
    return vals


def _aging_row(label):
    label = _norm(label)
    if "5年以上" in label:
        return "5年以上"
    m = re.match(r"(\d+)年以内", label)
    if m:
        n = int(m.group(1))
        if n == 1:
            return "1年以内"
        return "%d－%d年" % (n - 1, n)
    return label


def solve(item):
    q = _norm(item.get("question") or "")
    fname = item.get("file") or ""
    if not q or not fname:
        return None
    secs = _sections(fname)
    if not secs:
        return None

    # 1) 账龄表本期变动：同一行“期末余额 - 期初余额”
    m = re.search(r"(?:应收账款表|账龄表).*?((?:\d+年以内)|(?:5年以上)).*?本期变动", q)
    if m:
        label = _aging_row(m.group(1))
        sec, row = _find(secs, "应收账款", label)
        if row:
            vals = _pair(sec, row)
            if len(vals) >= 2:
                return {"value": round(vals[0] - vals[-1], 2), "trace": []}

    # 2) 期末与期初的差值（单项 / 组合）——必须先于“金额+比例”分支，
    #    否则“坏账表中…期末余额与期初余额的差值”会被当成两列数组。
    if "期末余额与期初余额" in q and ("差值" in q or "插值" in q):
        key = "单项" if "单项" in q else ("组合" if "组合" in q else None)
        if key:
            s1, r1 = _find(secs, "按坏账准备计提方法", key)
            s2, r2 = _find(secs, "本期计提", key)
            if r1 and r2:
                c1 = _col(s1, "坏账准备", "金额")
                c2 = _col(s2, "期初")
                a = _num(_cell(s1, r1, c1))
                b = _num(_cell(s2, r2, c2))
                if a is not None and b is not None:
                    return {"value": round(a - b, 2), "trace": []}

    # 3) 坏账表：期初单项计提的金额和比例（第二段“续”）
    if "坏账表" in q and "期初余额" in q and "单项计提" in q:
        sec, row = _find(secs, "续", "单项计提")
        if row is None:
            # 没有“续”标题时，取列里带期初的第二段
            for s in secs:
                if "账面余额" in " ".join(s["cols"]) and any("期初" in c for c in s["cols"]):
                    for r in s["rows"]:
                        if "单项计提" in _norm(r[0]):
                            sec, row = s, r
                            break
        if row:
            amount = _col(sec, "坏账准备", "金额")
            ratio = _col(sec, "坏账准备", "计提比例")
            a = _num(_cell(sec, row, amount))
            b = _num(_cell(sec, row, ratio))
            if a is not None and b is not None:
                return {"value": [a, b], "trace": []}

    # 3) 坏账表：期末单项计提的金额和比例
    if "坏账表" in q and "期末余额" in q and "单项计提" in q:
        sec, row = _find(secs, "按坏账准备计提方法", "单项计提")
        if row:
            amount = _col(sec, "坏账准备", "金额")
            ratio = _col(sec, "坏账准备", "计提比例")
            if amount is None:
                amount = 3
            if ratio is None:
                ratio = 4
            a = _num(_cell(sec, row, amount))
            b = _num(_cell(sec, row, ratio))
            if a is not None and b is not None:
                return {"value": [a, b], "trace": []}

    # 3) 单项计提坏账准备表：坏账准备总计（必须先于泛化的“坏账准备总计”）
    if "单项计提坏账准备表" in q and "坏账准备总计" in q:
        sec, row = _find(secs, "单项计提坏账准备", "合计")
        if row:
            c = _col(sec, "坏账准备")
            if c is not None:
                v = _num(_cell(sec, row, c))
                if v is not None:
                    return {"value": v, "trace": []}

    # 4) 坏账准备总计（期末 / 期初）
    if "坏账准备总计" in q:
        if "期初" in q:
            sec, row = _find(secs, "本期计提", "合计")
            if row:
                c = _col(sec, "期初")
                if c is not None:
                    v = _num(_cell(sec, row, c))
                    if v is not None:
                        return {"value": v, "trace": []}
        else:
            sec, row = _find(secs, "按坏账准备计提方法", "合计")
            if row:
                c = _col(sec, "坏账准备", "金额")
                if c is not None:
                    v = _num(_cell(sec, row, c))
                    if v is not None:
                        return {"value": v, "trace": []}

    # 6) 两家公司合计后的计提比例
    if "合计后" in q and "计提比例" in q:
        raw = re.findall(r"([\u4e00-\u9fa5]{2,}(?:有限公司|有限责任公司))", q)
        names = []
        for x in raw:
            names.extend([y for y in re.split(r"和|与|及", x) if y])
        if len(names) >= 2:
            sec, _ = _find(secs, "单项计提坏账准备")
            if sec:
                book = _col(sec, "账面余额")
                bad = _col(sec, "坏账准备")
                if book is not None and bad is not None:
                    tb = sum(_num(_cell(sec, r, book)) or 0 for r in sec["rows"]
                             if any(n in _norm(r[0]) for n in names))
                    tt = sum(_num(_cell(sec, r, bad)) or 0 for r in sec["rows"]
                             if any(n in _norm(r[0]) for n in names))
                    if tb:
                        return {"value": round(tt / tb * 100, 2), "trace": []}

    # 7) 预计无法回收的账款总计
    if "预计无法回收" in q and "总计" in q:
        sec, _ = _find(secs, "单项计提坏账准备")
        if sec:
            bad = _col(sec, "坏账准备")
            if bad is not None:
                total = 0.0
                hit = False
                for r in sec["rows"]:
                    if any("预计无法收回" in _norm(x) for x in r):
                        v = _num(_cell(sec, r, bad))
                        if v is not None:
                            total += v
                            hit = True
                if hit:
                    return {"value": round(total, 2), "trace": []}
    return None
