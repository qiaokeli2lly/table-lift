# -*- coding: utf-8 -*-
"""轴优先重组：用于“时间轴 × 标题列”的卡片式日程表。"""
import re


def parse_time_axis(items):
    """把窄列 OCR 的 9:30、|、12:00、空行 解析成时间段。"""
    if not isinstance(items, list):
        return []
    groups, cur = [], []
    for x in items:
        s = str(x).strip()
        if not s:
            if cur:
                groups.append(cur)
                cur = []
            continue
        if s in ("|", "丨", "I", "l"):
            continue
        if re.fullmatch(r"\d{1,2}[:：]\d{2}", s):
            cur.append(s.replace("：", ":"))
    if cur:
        groups.append(cur)
    return ["–".join(g) for g in groups if g]


def _sig(sec):
    return tuple(tuple(str(x) for x in r) for r in (sec.get("rows") or []))


def rebuild_schedule(data, axis):
    """重复节取最完整的一份；头两行是 Day/主题，余下行与时间轴一一对应。"""
    secs = data.get("sections") or []
    mats = [s for s in secs if str(s.get("type")) == "matrix" and len(s.get("rows") or []) >= 5]
    if not mats or not axis:
        return False
    main = max(mats, key=lambda s: sum(len(str(x)) for r in s.get("rows") or [] for x in r))
    rows = main.get("rows") or []
    if len(rows) != len(axis) + 2:
        return False
    # 必须存在重复/碎片，避免把普通矩阵误改成日程表。
    if len(secs) < 2:
        return False
    head, sub, body = rows[0], rows[1], rows[2:]
    if len(head) < 2 or any(len(r) != len(head) for r in body):
        return False
    out_rows, spans = [], []
    for i, (tm, r) in enumerate(zip(axis, body)):
        vals = [str(x) for x in r]
        non = [j for j, x in enumerate(vals) if x.strip()]
        if len(non) == 1:
            txt = vals[non[0]]
            vals = [txt] + [""] * (len(vals) - 1)
            spans.append({"row": i, "col": 1, "span": len(vals)})
        out_rows.append([tm] + vals)
    main["caption"] = main.get("caption") or "日程表"
    main["columns"] = [{"path": ["时间"]}] + [{"path": [str(x)]} for x in head]
    main["subheader"] = [str(x) for x in sub]
    main["rows"] = out_rows
    main["spans"] = spans
    main.pop("paths", None)
    data["sections"] = [main]
    return True
