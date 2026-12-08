# -*- coding: utf-8 -*-
"""多字段列举题：一个答案要按题面顺序给 N 个字段。

分工固定：模型只负责「字段名 → 哪一列」（列语义），行由代码按结构定位
（第 k 名 → 分组值筛行 + 排名列排序），表外字段（页脚/页眉）走 outer 条带 OCR。
模型手写整串数组必错（顺序、页脚、行列混），所以值一律由代码取。
"""
import re

from . import outer, rankq

_SPLIT = re.compile(r"[、，,；;/]")
_CN_NUM = "一二三四五六七八九十两"


def fields(q):
    s = q.split("：", 1)[1] if "：" in q else q.split(":", 1)[1] if ":" in q else ""
    if not s:
        return []
    out = []
    for p in _SPLIT.split(s):
        p = re.sub(r"^(以及|和|及)", "", p.strip(" 　。；;、")).strip()
        if 1 <= len(p) <= 30:
            out.append(p)
    return out


def _kind(f):
    if any(k in f for k in ("页脚", "脚注", "表注")):
        return "footer"
    if any(k in f for k in ("页眉", "表头标题")):
        return "header"
    if rankq.kth(f):
        return "rank"
    return "cell"


def _noun(f):
    """字段名去掉“District 2 第二名”这类前缀，只留要取的东西（学校/分数）。"""
    s = re.sub(r"^.*?第\s*[%s\d]+\s*名" % _CN_NUM, "", f).strip()
    return s or f


def _ask_cols(item, model, fs):
    """逐字段问「这个字段在哪一列」。一次问一个，模型答得准；llmgate 会缓存。"""
    from ..shared import providers
    cols_txt = []
    for c in range(model.width):
        sample = ""
        for r in range(model.he + 1, len(model.rows)):
            t = (model.text(r, c) or "").strip()
            if t and t != (model.header_of(c) or "").strip():
                sample = t[:24]
                break
        cols_txt.append("c%d %s%s" % (c, model.header_of(c) or "",
                                      ("（样例 " + sample + "）") if sample else ""))
    head = "表列：" + "；".join(cols_txt) + "。"
    out, seen = [], {}
    for f in fs:
        n = _noun(f)
        if any(k in n for k in ("页脚", "页眉", "脚注", "表注")):
            out.append(-1)
            continue
        if n not in seen:
            r = providers.text_call(
                head + "字段「%s」应该取哪一列？只回列号（cN 里的 N），不要解释。" % n,
                model="qwen-plus", max_tokens=20)
            m = re.search(r"\d+", (r.get("text") or "") if r.get("ok") else "")
            seen[n] = int(m.group(0)) if m else None
        v = seen[n]
        if v is None or not (0 <= v < model.width):
            return None
        out.append(v)
    return out


def _data_rows(model):
    return [r for r in range(max(0, model.he) + 1, len(model.rows))
            if any((model.text(r, c) or "").strip() for c in range(model.width))]


def solve(item, model):
    q = item.get("question") or ""
    fs = fields(q)
    if len(fs) < 2:
        return None
    kinds = [_kind(f) for f in fs]
    # 只接“每一段都能由结构唯一确定”的题：名次段（分组值+排名算出来）与表外段
    # （页脚/页眉）。普通格值段不做——一个字段落在哪一行没有结构约束，模型给行号
    # 就是猜；猜对了也不可复核（早版对 448/498 就是靠猜行凑出的数组）。
    if any(k == "cell" for k in kinds):
        return None
    from . import picker
    plan = picker._cache_get(item, model)
    if not plan:
        got = picker.solve(item, model)
        plan = got[0] if got else None
    cols = [int(c) for c in (plan or {}).get("cols") or [] if isinstance(c, int)]
    rows = [int(r) for r in (plan or {}).get("rows") or [] if isinstance(r, int)]
    if len(cols) < len(fs):
        asked = _ask_cols(item, model, fs)
        if not asked:
            return None
        cols = asked
    known = [model.text(r, c) for r in range(len(model.rows))
             for c in range(model.width)]
    vals, tr = [], []
    for i, f in enumerate(fs):
        k = _kind(f)
        if k in ("footer", "header"):
            lines = (outer.footer if k == "footer" else outer.header)(
                item.get("file") or "", known)
            if not lines:
                return None
            vals.append(" ".join(lines))
            tr.append({"r": -1, "c": -1, "raw": " ".join(lines), "external": True})
            continue
        col = cols[i] if i < len(cols) else None
        if col is None:
            return None
        if k == "rank":
            got = rankq.solve(model, f, col)
            if not got:
                return None
            vals.append(got["value"])
            tr.append({"r": got["row"], "c": col, "raw": got["value"]})
        else:
            row = rows[i] if i < len(rows) else None
            if row is None or row >= len(model.rows) or col >= model.width:
                return None
            v = (model.text(row, col) or "").strip()
            if not v:
                return None
            vals.append(v)
            tr.append({"r": row, "c": col, "raw": v})
    dec = {"type": "listq", "subs": [], "notes": ["via:listq"],
           "rows": rows[:len(fs)], "cols": cols[:len(fs)]}
    return dec, {"value": vals, "trace": tr}
