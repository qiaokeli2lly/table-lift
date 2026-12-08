# -*- coding: utf-8 -*-
"""财报分区题的路由：只把题面映射到 statement 的通用读表动作。

不按文件/题号分支；所有数值都从 Grid（read 页缓存或原表）取。
"""
from __future__ import annotations

import re

from . import statement as st


def _clean(s):
    return st.norm_text(s)


def _grids(fname, need=None):
    g = st.pick_grid(fname, need=need)
    return g


def _num(grid, label, which="current"):
    return st._profit_value(grid, label, which)


def _targets(text):
    text = re.sub(r"^(请问|请|列出|给出|查询)", "", text)
    text = re.sub(r"(各是多少|分别是多少|分别是|是多少|多少)", "", text)
    text = text.strip(" ：:？?。")
    parts = [p.strip(" ：:") for p in re.split(r"[,，、+＋]", text) if p.strip()]
    return parts


def _section_of(q):
    for name in ("非流动资产", "流动资产", "非流动负债", "流动负债", "股东权益"):
        if name in q:
            return name
    return None


def _period_of(q):
    if "上期末" in q or "上期" in q or "期初" in q:
        return "prior"
    return "current"


def solve(item):
    q = _clean(item.get("question") or "")
    fname = item.get("file") or ""
    if not q or not fname:
        return None

    # 只在财报语义出现时接管，避免影响普通表格题
    markers = ("流动负债", "非流动负债", "流动资产", "非流动资产", "股东权益",
               "营业总收入", "营业成本", "管理费用", "信用减值损失", "净利润",
               "应付债券", "资产合计", "长期股权投资", "本期和上期", "本期合计",
               "本期末", "上期末")
    if not any(m in q for m in markers):
        return None

    # 流动负债项数交给已有的 liabilityq（它直接读 p2 缓存），这里不抢
    if "流动负债" in q and "几项" in q and "非流动负债" not in q:
        return None

    # 1) 多字段按行取上期值；空白补 0（002 q5）
    if "上期末" in q and ("各是多少" in q or "分别是多少" in q):
        raw = re.split(r"上期末", q, 1)[0]
        targets = _targets(raw)
        if len(targets) >= 2:
            g = _grids(fname, need=targets)
            if g is None:
                return None
            vals = []
            trace = []
            for t in targets:
                v = st.row_value(g, t, "prior", blank_zero=True)
                if v is None:
                    return None
                vals.append(st.fmt_amount(v) if abs(v) >= 0.005 else "0")
                trace.append({"label": t, "value": v, "col": "prior"})
            return {"value": vals, "trace": trace}

    # 2) 多字段本期合计（002 q13）
    if "+" in q or "＋" in q:
        m = re.search(r"(.+?)\s*本期合计", q)
        if m:
            targets = _targets(m.group(1))
            if len(targets) >= 2:
                g = _grids(fname, need=targets)
                if g is None:
                    return None
                vals = []
                for t in targets:
                    v = st.row_value(g, t, "current", blank_zero=True)
                    if v is None:
                        return None
                    vals.append(v)
                return {"value": round(sum(vals), 2),
                        "trace": [{"labels": targets, "values": vals}]}

    # 3) 列明细：列出所有 X 的本期/上期末金额（002 q7/q8）
    m = re.search(r"(?:列出)?所有(.+?)的(本期|上期末|上期|期末)金额", q)
    if m:
        sec = _section_of(m.group(1)) or m.group(1)
        which = "prior" if "上期" in m.group(2) or "期末" in m.group(2) and "本期" not in m.group(2) else "current"
        if "本期" in m.group(2):
            which = "current"
        g = _grids(fname, need=sec)
        if g is None:
            return None
        vals = st.section_values(g, sec, which=which)
        if not vals:
            return None
        return {"value": [st.fmt_amount(v) for v in vals],
                "trace": [{"section": sec, "period": which, "n": len(vals)}]}

    # 4) 项数：本期和上期都非空的明细（002 q10/q11）
    if "几项" in q:
        sec = _section_of(q)
        if sec and sec not in ("流动负债",):
            g = _grids(fname, need=sec)
            if g is None:
                return None
            n = st.count_items(g, sec)
            if n:
                return {"value": n, "trace": [{"section": sec, "count": n}]}

    # 5) 应付债券的“其中”子项（002 q14）
    if "应付债券" in q and ("包括" in q or "组成" in q):
        g = _grids(fname, need="应付债券")
        if g is not None:
            vals = st.composition_labels(g, "应付债券")
            if vals:
                return {"value": vals, "trace": [{"parent": "应付债券", "items": vals}]}

    # 6) 少数股东权益（002 q15）
    if "去除归属母公司" in q or ("少数股东权益" in q and "股东权益" in q):
        g = _grids(fname, need="少数股东权益")
        if g is None:
            return None
        v = st.minority_interest(g)
        if v is not None:
            return {"value": [round(v, 2)], "trace": [{"label": "少数股东权益", "value": v}]}

    # 7) 营业总收入由哪些项组成（003 q19）
    if "营业总收入" in q and ("组成" in q or "包括" in q):
        g = _grids(fname, need="营业总收入")
        if g is not None:
            vals = st.composition_labels(g, "营业总收入")
            if vals:
                return {"value": vals, "trace": [{"parent": "营业总收入"}]}

    # 8) 不计算投资收入的本期净利润（003 q20）
    if "不计算投资" in q and "净利润" in q:
        g = _grids(fname, need=("净利润", "投资收益"))
        if g is not None:
            v = st.net_profit_ex_investment(g, "current")
            if v is not None:
                return {"value": round(v, 2), "trace": [{"formula": "净利润-投资收益"}]}

    # 9) 本期/上期两值（003 q17/q18，002 q9）
    if "本期和上期" in q or ("本期" in q and "上期" in q and "分别" in q):
        m = re.search(r"本期和上期的?(.+?)(?:分别|各)", q)
        if not m:
            m = re.search(r"本期和上期[，,]\s*(.+?)(?:分别是|各)", q)
        target = m.group(1) if m else ""
        target = re.sub(r"(分别是多少|各是多少|是多少)$", "", target).strip(" ：:，,？?")
        if target:
            # 资产合计在表里常写“资产总计”
            need = "资产总计" if "资产合计" in target else target
            g = _grids(fname, need=need)
            if g is not None:
                cur = _num(g, need, "current")
                pri = _num(g, need, "prior")
                if cur is not None and pri is not None:
                    return {"value": [round(cur, 2), round(pri, 2)],
                            "trace": [{"label": need, "current": cur, "prior": pri}]}

    # 10) 单值本期/期末（003 q16、002 q6）
    if "本期末" in q or "期末" in q:
        before, after = re.split(r"(?:本期末|期末)", q, 1)
        if before.strip(" ：:，,"):
            target = before
        else:
            target = after
        target = re.sub(r"(是多少|为多少|金额|多少|？|\?)$", "", target).strip(" ：:，,？?")
        if target:
            g = _grids(fname, need=target)
            if g is not None:
                v = _num(g, target, "current")
                if v is not None:
                    return {"value": round(v, 2), "trace": [{"label": target, "col": "current"}]}

    return None
