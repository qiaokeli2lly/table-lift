# -*- coding: utf-8 -*-
"""schema 链接：把问句里的词分流到 列名 / 行标签 / 单元格值 / 分区标题。

依据 TableReasoner 的 parse-link-refine：
- 列链接：问句与列名的重合度排序，返回候选而不是直接定一个；
- 实体链接：先用 LCS 重合率从列值里召回，再由上层在候选内做精确选择。
本层补的是“对象分类”：一个词到底指列、指行、还是指某个值，
分类错了后面取数一定错（“学分”当列名就零召回，它其实是行标签）。

纯代码、无模型调用，可离线回归。
"""
import re

from .matching import lcs_len
from .grid import norm

_PUNCT = re.compile(r"[\s，,。.？?！!：:；;、（）()【】\[\]\"'“”‘’]+")
_QUOTED = re.compile(r"[“\"]([^”\"]{1,40})[”\"]")
_SYM = {"$", "¥", "￥", "€", "%", "-", "—", "–", "/", ":"}


def _norm(s):
    # 表里常把时段合并写成一格 "9:30 | 12:00"，问句写 "9:30-12:00"。
    # 竖线统一成连字符，两边才能归一到同一个串 930-1200。
    return _PUNCT.sub("", str(s or "").replace("|", "-")).lower()


# ---------- 兼容旧接口 ----------
def link_columns(question, col_names, top=3):
    """返回 [(col, score, name)]，按分数降序。"""
    q = _norm(question)
    if not q:
        return []
    out = []
    for c, name in col_names.items():
        n = _norm(name)
        if not n:
            continue
        score = 0.0
        if n and n in q:
            score += 2.0 + len(n) / 10
        score += lcs_len(n, q) / max(1, len(n))
        for part in re.split(r"[/／]", str(name)):
            p = _norm(part)
            if len(p) >= 2 and p in q:
                score += 0.8
        out.append((c, round(score, 3), name))
    out.sort(key=lambda t: -t[1])
    return out[:top]


def lcs_ratio(a, b):
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    return lcs_len(a, b) / min(len(a), len(b))


def link_entity(question, values, threshold=0.6, top=5):
    """从列值里召回与问句实体相近的项：[(value, ratio)]。"""
    q = _norm(question)
    hits = []
    for v in values:
        n = _norm(v)
        if len(n) < 2:
            continue
        r = lcs_ratio(n, q) if len(n) < len(q) else (1.0 if n in q else 0.0)
        if n in q:
            r = 1.0
        if r >= threshold:
            hits.append((v, round(r, 2)))
    hits.sort(key=lambda t: (-t[1], len(t[0])))
    return hits[:top]


# ---------- 对象分类 ----------
def _mentions(question, model):
    """候选词：引号里的 + 表里出现且被问句提到的列名/行标签，长的优先。"""
    from .normalize import label_keys
    q = _norm(question)
    out = [m.strip() for m in _QUOTED.findall(question or "") if m.strip()]

    for c, name in (model.cols or {}).items():
        for part in [name] + str(name).split("/"):
            p = (part or "").strip()
            if len(_norm(p)) >= 2 and _norm(p) in q:
                out.append(p)
        # 列名带括号注释/换行注释时，问句只提前半段（"Fields with errors" 对
        # "Fields with errors (Y)"）。括号里是定义不是名字，按前半段再match一次。
        for p in re.split(r"[（(\n]", str(name or "")):
            p = p.strip()
            if len(_norm(p)) >= 2 and _norm(p) in q:
                out.append(p)
        # "Day 4 产品构建" 这种带空格的长列名，问句通常只提前两个词（"Day 4"）。
        # 只收带数字的前缀，免得把 "Day" 这种泛词也放进来，到处误配。
        toks = re.split(r"\s+", str(name or "").strip())
        for k in range(1, min(4, len(toks)) + 1):
            p = " ".join(toks[:k]).strip()
            if re.search(r"\d", p) and len(_norm(p)) >= 2 and _norm(p) in q:
                out.append(p)

    # 复合列的子列名（VP 这种两三字符，单靠 cols 的整串/分段都命中不了）。
    # 前面紧挨着的限定词要一起带上：单留 "ALL" 会让 Before ALL 和 After ALL 并列，
    # "After ALL" 才唯一落到 After 组的那个子列。
    for _c, _names in (getattr(model, "parts", None) or {}).items():
        for _nm in _names:
            if len(_norm(_nm)) < 2:
                continue
            got = False
            for mm in re.finditer(rf"([A-Za-z]+)(?:\s+[A-Za-z]+)?\s+{re.escape(_nm)}(?![A-Za-z])",
                                  question or ""):
                out.append(mm.group(0).strip())
                got = True
            if not got and re.search(rf"(?<![A-Za-z]){re.escape(_nm)}(?![A-Za-z])", question or ""):
                out.append(_nm)

    seen_rows = set()
    row_keep = set()
    row_scope = model.category_scope(question) if hasattr(model, "category_scope") else None
    for r in range(max(0, model.he + 1), len(model.rows)):
        if row_scope and not (row_scope[0] <= r <= row_scope[1]):
            continue
        lab = model.row_label(r)
        if not lab or r in seen_rows:
            continue
        for cand in label_keys(lab):
            n = _norm(cand)
            if len(n) < 2:
                continue
            # 时间碎片：'21:30' 的第二写法是 '30'，'22:00' 是 '00'。
            # 问句 "9:30-12:00" 归一后是 930-1200，正好含 '30' 和 '00'，
            # 会把行误指到 21:30 / 22:00 那两行。两位数纯数字没有辨识度，直接跳过。
            if n.isdigit() and len(n) <= 2:
                continue
            if n in q:
                seen_rows.add(r)
                row_keep.add(n)
                out.append(cand)
                break
        # 两级行头：真正的项目名常在第二、三列（“Long Context | LongBench-V2”）。
        # 已经判定 label_col=1 的表，首列是跨行大类，不能再当行标签（061 的 Writing 碎片）。
        if r not in seen_rows and getattr(model, "label_col", None) is None:
            for c in range(min(3, model.width)):
                t = (model.text(r, c) or "").strip()
                if len(t) >= 6 and _norm(t) in q:
                    seen_rows.add(r)
                    row_keep.add(_norm(t))
                    out.append(t)
                    break

    # 单元格里的值（“属于美国的产品有多少个”里的“美国”）
    for ref in model.find_values(question or "", top=3, threshold=1.2):
        if len(_norm(ref["text"])) <= 10:
            out.append(ref["text"])

    # 限定语里的对象（“不计算投资收入”“不考虑 Sample Size”里的对象）
    for m in re.finditer(r"(?:不计算|扣除|去除|不含|不包括|不考虑|排除|不算)([^，,。？?；;]{2,14})",
                         question or ""):
        out.append(m.group(1).strip())

    # 中文组名（住宅客户/小型商业客户…）：表头是英文时它不可能逐字出现，
    # 但它是列组锚点，必须成为候选，才能和 “Total” 这类词合并成列证据。
    from . import lexicon
    for zh in sorted(lexicon.ZH2EN, key=len, reverse=True):
        if zh in (question or "") and len(zh) >= 2:
            out.append(zh)

    # 去重 + 去掉被更长候选包含的短词（“应收账款”不重复算“账款”）
    # 例外：短词是行标签、而更长候选只是同名的列名时保留（“Total 行” vs “Total fields”）。
    col_norms = {_norm(v) for v in (model.cols or {}).values()}
    uniq, out2 = set(), []
    for m in sorted(dict.fromkeys(out), key=len, reverse=True):
        k = _norm(m)
        if not k or k in uniq:
            continue
        shadowed = any(k != _norm(o) and k in _norm(o)
                       and not (k in row_keep and any(cn.startswith(_norm(o)) for cn in col_norms))
                       for o in out2)
        if shadowed:
            continue
        uniq.add(k)
        out2.append(m)
    return out2


def _kv_lookup(text, model):
    """“标签|值”横排或竖排的键值表：标签不在首列，值在它右边或下面。"""
    for hit in model.find_anywhere(text):
        r, c = hit["r"], hit["c"]
        for dc in (1, 2, 3):
            vc = c + dc
            if vc < model.width:
                v = (model.text(r, vc) or "").strip()
                if v:
                    return {"r": r, "c": vc, "text": v, "score": hit["score"],
                            "kind": "cell", "via": "kv"}
        if r + 1 < len(model.rows):
            v = (model.text(r + 1, c) or "").strip()
            if v:
                return {"r": r + 1, "c": c, "text": v, "score": hit["score"],
                        "kind": "cell", "via": "kv"}
    return None


def classify(mention, model):
    """一个词 → {kind, refs, score}。四种对象按分数竞争，不做硬编码顺序。"""
    cols = model.find_columns(mention)
    rows = model.find_rows(mention)
    vals = model.find_values(mention, top=3, threshold=0.9)
    secs = model.find_sections(mention)

    cands = []
    if cols:
        cands.append(("column", cols[0]["score"], cols))
    if rows:
        cands.append(("row", rows[0]["score"], rows))
    if vals:
        cands.append(("cell", vals[0]["score"], vals))
    if secs:
        # 分区标题通常是整行合并，权重略高，避免被同名行标签抢走
        cands.append(("section", secs[0]["score"] + 0.2, secs))
    if not cands:
        kv = _kv_lookup(mention, model)
        if kv:
            return {"mention": mention, "kind": "cell", "score": kv["score"],
                    "refs": [kv]}
        return {"mention": mention, "kind": "", "score": 0.0, "refs": []}

    kind, score, refs = max(cands, key=lambda t: t[1])

    # 同分时：分区 > 行 > 列 > 值（行/列是结构锚点，值只是证据）
    if kind == "cell" and rows and abs(rows[0]["score"] - score) < 0.15:
        kind, score, refs = "row", rows[0]["score"], rows
    if kind == "column" and rows and rows[0]["score"] >= score - 0.1:
        kind, score, refs = "row", rows[0]["score"], rows
    # 命中的格是“标签自身”（横排键值/行内标签），值在它右边第一格
    if kind == "cell" and refs:
        ref = refs[0]
        a, b = _norm(mention), _norm(ref.get("text"))
        if a and b and (a in b or b in a):
            for dc in (1, 2, 3):
                nc = ref["c"] + dc
                if nc >= model.width:
                    break
                v = (model.text(ref["r"], nc) or "").strip()
                if v and v not in _SYM and len(v) <= 15:
                    return {"mention": mention, "kind": "cell", "score": score,
                            "refs": [{"r": ref["r"], "c": nc, "text": v,
                                      "score": ref.get("score", score),
                                      "kind": "cell", "via": "kv"}]}
    # 弱匹配（只有字母巧合）不如横排键值命中可靠
    if kind in ("row", "column") and score < 1.5:
        kv = _kv_lookup(mention, model)
        if kv and kv["score"] >= 2.0:
            return {"mention": mention, "kind": "cell", "score": kv["score"],
                    "refs": [kv]}
    return {"mention": mention, "kind": kind, "score": round(score, 3), "refs": refs[:3]}


def _alias_ref(mention, model):
    """问句说法 → 表里列名（只查别名词典，且必须整串命中才算）。

    只在下面“零命中”分支使用：已经链接成功的词永远不会走到这里，
    所以词典学到什么都不可能改动已有的 608 道。
    """
    try:
        from . import aliases
    except Exception:
        return None
    for name in aliases.lookup(mention):
        cols = model.find_columns(name, top=1)
        if not cols:
            continue
        ref = cols[0]
        if ref.get("via") == "fingerprint":
            continue
        ref = dict(ref)
        ref.update(mention=mention, score=1.3, via="alias")
        return ref
    return None


def link(question, model, top=1):
    """统一入口：问句 → {mentions, columns, rows, cells, sections, ungrounded}。

    每个词只保留最可信的一条 ref：同一词的多条近义行（投资收益/联营投资收益）
    会把下游的 diff/sum 带偏。多目标题在题面里本来就是多个词。
    """
    res = {"question": question, "mentions": [], "columns": [], "rows": [],
           "cells": [], "sections": [], "ungrounded": []}
    # “#”归一后为空串，普通匹配进不来；题面点了“的 #”就直接挂到 # 列。
    if re.search(r"(?:的|：|:)\s*[#＃]", question or ""):
        for c, name in (model.cols or {}).items():
            if "#" in str(name):
                res["columns"].append({"col": c, "name": name, "score": 2.0,
                                       "kind": "column", "mention": "#",
                                       "period": ""})
                break
    for m in _mentions(question or "", model):
        c = classify(m, model)
        res["mentions"].append(c)
        if not c["kind"] or c["score"] < 0.6:
            alt = _alias_ref(m, model)
            if alt:
                res["mentions"][-1] = dict(c, kind="column", score=alt["score"],
                                           refs=[alt])
                res["columns"].append(alt)
                continue
            res["ungrounded"].append(m)
            continue
        bucket = {"column": "columns", "row": "rows", "cell": "cells",
                  "section": "sections"}[c["kind"]]
        best = c["refs"][0]["score"]
        if c["kind"] == "column" and best < 1.2:      # 只有字母巧合，不是列名
            continue
        kept = [r for r in c["refs"][:top]
                if r.get("score", 0) >= max(0.8 * best, 0.7)]
        for ref in kept:
            ref = dict(ref)
            ref["mention"] = m
            res[bucket].append(ref)
        # 一个词同时是行和列（“总样本量”= Sample Size 行 × Total 列）：两侧都是锚点，
        # 不能因为行分略高就把列证据丢掉——否则两个组的 Total 列无从确定。
        if c["kind"] == "row":
            for ref in model.find_columns(m, top=2):
                if ref.get("score", 0) < 1.2:
                    continue
                ref = dict(ref)
                ref["mention"] = m
                ref["via"] = "rowcol"
                res["columns"].append(ref)

    # 行首的标签格也是这一行的锚点：值命中“Don't know/Refused”这类行名时，
    # classify 会把它判成 cell（它在表里确实是个格），但题目的锚点是“行”。
    seen_row = {r.get("row") for r in res["rows"]}
    for cell in list(res["cells"]):
        r = cell.get("r")
        if not isinstance(r, int) or r in seen_row:
            continue
        lab = model.row_label(r)
        if not lab:
            continue
        # 行名本身就是这个格的原文（Don’t know/Refused 在首列），不管 classify 落到第几列，
        # 都补一条行锚点：题目问的是“这一行”的两个组列
        if _norm(cell.get("mention") or cell.get("text") or "") == _norm(lab) \
                or _norm(cell.get("text") or "") == _norm(lab):
            res["rows"].append({"row": r, "label": lab, "score": cell.get("score", 2.0),
                                "kind": "row", "via": "label_cell"})
            seen_row.add(r)

    # 多词共指同一列：把命中的词数当证据合并。
    # “小型商业客户 + Total” 两个词都落在 Small Commercial/Total，而 Residential/Total
    # 只被 Total 一个词命中；只按单词分排序会先到先得，落到错的组上。
    agg = {}
    for c in res["mentions"]:
        if c.get("kind") != "column":
            continue
        for ref in (c.get("refs") or [])[:3]:
            s = ref.get("score", 0)
            if s < 1.0:
                continue
            # 按 (col, part) 聚合：复合列的两个子列是两列，不能并成一列
            _k = (ref["col"], ref.get("part"))
            d = agg.setdefault(_k, {"col": ref["col"], "part": ref.get("part"),
                                    "name": ref["name"],
                                    "score": 0.0, "hits": 0, "via": "join",
                                    "period": ref.get("period", ""),
                                    "mention": c.get("mention", ""),
                                    "kind": "column"})
            d["score"] += s
            d["hits"] += 1
    joined = sorted(agg.values(), key=lambda d: (-d["score"], -d["hits"], d["col"]))
    if len(joined) >= 2 and joined[0]["hits"] >= 2:
        tail = [c for c in res["columns"] if (c["col"], c.get("part")) not in agg]
        res["columns"] = joined + tail
        res["col_join"] = [d["name"] for d in joined if d["hits"] >= 2]
    # 大类块限定最后再兜一次：补行锚点可能绕过上面的行范围
    row_scope = model.category_scope(question) if hasattr(model, "category_scope") else None
    if row_scope:
        res["rows"] = [r for r in res["rows"]
                       if row_scope[0] <= r["row"] <= row_scope[1]]
    return res


def link_target(text, model):
    """单个字段名 → 最可信的一条 ref（执行器用）；找不到返回 None。"""
    c = classify(text or "", model)
    if not c["kind"] or not c["refs"] or c["score"] < 0.7:
        return None
    ref = dict(c["refs"][0])
    ref["mention"] = c["mention"]
    ref["score"] = c["score"]
    return ref
