# -*- coding: utf-8 -*-
"""分诊层：先体检 → 再定型 → 按「操作 × 表型」选方法序列 → 失败码回灌重选。

它是流水线前面加的一道“门诊”，不是又一条固定流水线：
1 体检 signals()：纯代码，行/列/表头/键值/数值率/分区/缺列，毫秒级；
2 定型 profile()：一张表一次，结构指纹做缓存键；模型只回“这是什么表 + 依据”，
   依据必须能在表里逐字找到，找不到就丢；置信度不够就弃权，不硬猜；
3 选路 plan()：操作按题用代码判（问句形态 + af + 族），表型按表用模型定，
   两者查 config/routes.json 得到方法序列；
4 回灌：上一轮的失败码决定“换哪个方法、禁哪个方法”，而不是沿流水线一路往下掉。

三条硬约束（和整条工具链一致）：
- 只买“表长什么样”，不买答案：提示词里不给答案的位置，输出里也没有数值答案；
- 证据不过字面校验就丢；置信度不足就弃权（abstain）；
- 缓存键是结构指纹，不是文件名——赛题禁止用文件名/页码推答案。
"""
import hashlib
import json
import os
import re
import threading
import time

from .flat import parse_num, sections
from .textparse import parse_json_obj as _parse

from ..shared.paths import PROJ as ROOT
CACHE = os.path.join(ROOT, "cache", "triage")
ARCHIVE = os.path.join(ROOT, "out", "triage_archive.json")
ROUTES_FP = os.path.join(ROOT, "config", "routes.json")

TYPES = ("relational", "multi_header", "attribute_value", "horizontal_kv",
         "financial", "sectioned", "broken", "unknown")
VER = 2
OPS = ("locate", "list", "count", "sum", "diff", "argmax", "describe",
       "period_values", "boolean")

_LOCK = threading.Lock()
_ROUTES = {"mtime": None, "data": None}
_ITEMS = []          # 待写盘的档案条目
_PROFILES = {}       # 进程内缓存：指纹 → 定型结果

PROMPT = """下面是一张表的结构摘要（由代码抽取，不是原图）。请判断它属于哪一类表。

只输出一个 JSON，不要解释、不要代码块：
{{"table_type":"relational|multi_header|attribute_value|horizontal_kv|financial|sectioned|broken",
 "ops_supported":["locate","list","count","sum","diff","argmax","describe","period_values","boolean"],
 "confidence":0~1,
 "evidence":["从摘要里逐字抄来的片段", "..."],
 "note":"一句话"}}

七类定义：
- relational：普通二维表，首行（或前两行）是列名，下面是数据行；
- multi_header：多级表头，表头有合并格或两层以上列名；
- attribute_value：属性值表/表单，每格是“字段名 + 值”，根本没有列名；
- horizontal_kv：横排键值，一行里成对出现“标签|值”；
- financial：财报表，带“本期/上期/期末/年初”等期别列；
- sectioned：分区表，有“一、二、”“（一）”这类分区标题行；
- broken：结构损坏，表头缺失、列对不上、内容被拉平，无法按行列读。

规则：
1. evidence 至少两条，必须原样出现在下面的摘要里；
2. 拿不准就给 confidence<0.5；
3. 不要输出任何答案、数值或计算过程；
4. ops_supported 只填这张表结构上支持的操作，不要凑数。

摘要：
{view}
"""


# ---------- 配置 ----------
def routes():
    """读 config/routes.json；文件改了就重读，避免重启进程。"""
    try:
        m = os.path.getmtime(ROUTES_FP)
    except OSError:
        return {"routes": {}, "feedback": {}, "abstain_conf": 0.45, "budget": 2}
    if _ROUTES["mtime"] != m or _ROUTES["data"] is None:
        with open(ROUTES_FP, encoding="utf-8") as f:
            _ROUTES["data"] = json.load(f)
        _ROUTES["mtime"] = m
    return _ROUTES["data"]


def _enabled():
    return os.environ.get("TRIAGE_LLM", "1") != "0"


# ---------- 1 体检 ----------
def _loose(s):
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", str(s or "")).lower()


def signals(model):
    """表的体检指标。全部来自已解析的网格，不调用模型、不读原图。"""
    n, w = len(model.rows), model.width
    start = max(0, model.he + 1)
    num = tot = 0
    for r in range(start, n):
        for c in range(w):
            t = model.text(r, c)
            if t:
                tot += 1
                num += parse_num(t) is not None
    try:
        from .form import pairs
        kv = len(pairs(model))
    except Exception:
        kv = 0
    try:
        sec = sum(1 for t, _rows in sections(model.rows, model.he, w) if t)
    except Exception:
        sec = 0
    labelled = sum(1 for r in range(start, n) if model.row_label(r))
    return {
        "rows": n, "cols": w, "he": model.he,
        "no_header": bool(getattr(model, "no_header", False)),
        "col_gap": int(getattr(model, "col_gap", 0) or 0),
        "numeric": round(num / tot, 3) if tot else 0.0,
        "kv": kv,
        "sections": sec,
        "label_fill": round(labelled / max(1, n - start), 3),
        "period_cols": len(model.col_periods),
        "wide": w >= 2 * max(1, n),          # 扁而宽：OCR 拉平的表单常见形态
    }


def fingerprint(model):
    """结构指纹：列数 + 表头 + 前几行 + 行数档位。不用文件名，也不含题目。"""
    h = hashlib.sha1()
    h.update(f"{model.width}|{model.he}|{len(model.rows)//5}".encode())
    for r in range(0, min(len(model.rows), model.he + 2)):
        h.update(("|".join(model.text(r, c) for c in range(model.width))).encode("utf-8"))
    for r in range(model.he + 1, min(len(model.rows), model.he + 4)):
        h.update(("|".join(model.text(r, c)[:12] for c in range(model.width))).encode("utf-8"))
    return h.hexdigest()[:16]


def _rule_type(model, sg):
    """不花模型钱的第一判断：只认结构信号，宁可用 unknown 也不猜。"""
    if sg["no_header"]:
        if sg["kv"] >= 8:
            return ("horizontal_kv" if sg["wide"] and sg["rows"] <= 6 else "attribute_value"), 0.7
        if sg["col_gap"] > 0 or (sg["numeric"] >= 0.7 and sg["kv"] < 3):
            # 没表头、没键值、几乎全是数：列被吃掉或只剩一列序号，读不成表
            return "broken", 0.6
        return "unknown", 0.3
    if sg["he"] >= 2:
        return "multi_header", 0.75
    if sg["period_cols"] >= 2 and sg["numeric"] >= 0.3:
        return "financial", 0.75
    if sg["sections"] >= 3:
        return "sectioned", 0.7
    if sg["kv"] >= 10 and sg["rows"] <= 12:
        return "attribute_value", 0.6
    return "relational", 0.8


# ---------- 2 定型 ----------
def _view(model, max_rows=8):
    """给模型看的结构摘要：表头 + 列（带样例）+ 前几行，不带任何题目。"""
    lines = []
    for r in range(0, model.he + 1):
        lines.append(f"表头r{r}: " + " | ".join(model.text(r, c)[:18] for c in range(model.width)))
    lines.append("列：")
    for c in range(min(model.width, 30)):
        name = model.header_of(c) or "(无列名)"
        samples = []
        for r in range(model.he + 1, len(model.rows)):
            t = model.text(r, c)
            if t:
                samples.append(t[:18])
            if len(samples) >= 2:
                break
        lines.append(f"  c{c} {name[:24]}｜样例 {' / '.join(samples) or '空'}")
    lines.append("行（前几行）：")
    for r in range(model.he + 1, min(len(model.rows), model.he + 1 + max_rows)):
        vals = [model.text(r, c)[:14] for c in range(min(model.width, 12))]
        lines.append(f"  r{r} " + " | ".join(vals))
    lines.append(f"规模：{len(model.rows)} 行 × {model.width} 列")
    return "\n".join(lines)


def _blob(model):
    return _loose("|".join(model.text(r, c) for r in range(len(model.rows))
                           for c in range(model.width)))


def _verbatim(ev, blob):
    """证据必须能在表里逐字找到（只比字，不比分词）。"""
    return bool(ev) and len(ev) >= 2 and _loose(ev) in blob


def _cache_path(fp):
    return os.path.join(CACHE, fp + ".json")


def profile(model, force=False):
    """表的定型结果：{table_type, ops_supported, confidence, evidence, by}。

    一张表一次，指纹缓存。模型拿不准或证据不成立时，退回结构规则，并降置信度。
    """
    sg = signals(model)
    fp = fingerprint(model)
    if force:
        _PROFILES.pop(fp, None)
    if fp in _PROFILES:
        return _PROFILES[fp]
    fp_path = _cache_path(fp)
    if not force and os.path.exists(fp_path):
        try:
            with open(fp_path, encoding="utf-8") as f:
                d = json.load(f)
            if (isinstance(d, dict) and d.get("table_type") in TYPES
                    and d.get("ver") == VER):
                _PROFILES[fp] = d
                return d
        except Exception:
            pass

    rtype, rconf = _rule_type(model, sg)
    out = {"ver": VER, "fp": fp, "table_type": rtype, "confidence": rconf, "by": "rule",
           "ops_supported": [], "evidence": [], "note": "", "signals": sg}
    if _enabled():
        try:
            from ..shared import providers
            if providers.available():
                r = providers.text_call(PROMPT.format(view=_view(model)), model="qwen-plus",
                                        timeout=60, max_tokens=320)
                d = _parse(r["text"]) if r.get("ok") else None
                out = _merge(out, d, model, sg)
        except Exception as e:
            out["note"] = f"llm_error:{type(e).__name__}"
    try:
        os.makedirs(CACHE, exist_ok=True)
        with _LOCK:
            with open(fp_path, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=1)
    except Exception:
        pass
    _PROFILES[fp] = out
    return out


def _merge(rule_out, d, model, sg):
    """模型回答合进规则结论：证据不过字面校验就丢，置信度不够就只当参考。"""
    if not isinstance(d, dict):
        return rule_out
    tt = str(d.get("table_type") or "").strip()
    if tt not in TYPES:
        return rule_out
    blob = _blob(model)
    ev = [e for e in (d.get("evidence") or []) if isinstance(e, str)]
    good = [e for e in ev if _verbatim(e, blob)]
    try:
        conf = max(0.0, min(1.0, float(d.get("confidence") or 0)))
    except (TypeError, ValueError):
        conf = 0.0
    if not good:
        conf *= 0.5                     # 一条证据都落不回原文：不能信
    if len(good) < 2:
        conf *= 0.8
    ops = [o for o in (d.get("ops_supported") or []) if o in OPS]
    base = dict(rule_out)
    rtype = rule_out["table_type"]
    if tt == rtype:
        chosen, cf = tt, round(min(1.0, max(conf, rule_out["confidence"]) + 0.1), 2)
    elif conf >= 0.6:
        chosen, cf = tt, round(conf, 2)
    else:
        chosen, cf = rtype, round(min(rule_out["confidence"], 0.55), 2)
    base.update(table_type=chosen, confidence=cf,
                by="llm" if chosen == tt else "rule",
                ops_supported=ops, evidence=good[:4],
                llm_type=tt, llm_conf=round(conf, 2),
                note=(str(d.get("note") or "")[:60] if chosen == tt else ""))
    return base


# ---------- 3 操作判定（按题，代码） ----------
_COUNT = re.compile(r"(有几项|有几条|有多少项|有多少个|多少个|几项|数量|个数)")
_SUM = re.compile(r"(合计|总计|之和|总额|相加|\+)")
_DIFF = re.compile(r"(差额|差值|变动是多少|增减|净额|扣除|去除|不计算)")
_ARG = re.compile(r"(最高|最大|最低|最小)")
_LIST = re.compile(r"(列出所有|分别是|各是|分别为)")
_DESC = re.compile(r"(包括哪|由哪些|由那些|有哪些部分|哪几部分|分别包括|由哪|组成)")
_BOOL = re.compile(r"^(是否|有没有|能否)")


def ops_of(item, model):
    """这题要做什么操作。问句形态 + af + 族，纯代码判定，可回归。"""
    q = item.get("question") or ""
    af = item.get("af") or ""
    fam = item.get("family") or ""
    if fam == "structure" or af == "json":
        return ["structure"]
    if _BOOL.search(q):
        return ["boolean"]
    if _COUNT.search(q):
        return ["count"]
    if _DIFF.search(q):
        return ["diff"]
    if _SUM.search(q):
        return ["sum"]
    if _ARG.search(q) and af == "string":
        return ["argmax"]
    if _LIST.search(q) or af == "json_array":
        return ["list"]
    if _DESC.search(q):
        return ["describe"]
    try:
        from .normalize import ask_periods
        if len(ask_periods(q)) >= 2 and len(model.col_periods) >= 1:
            return ["period_values"]
    except Exception:
        pass
    return ["locate"]


# ---------- 4 选路 + 回灌 ----------
def _avail(m, item, model):
    if m == "colsem":
        try:
            from ..shared import providers
            return providers.available() and model.width >= 2 and bool(item.get("question"))
        except Exception:
            return False
    if m == "form":
        return model.width >= 3 and len(model.rows) >= 5
    if m == "pick":
        try:
            from ..shared import providers
            return providers.available() and model.width >= 2 and bool(item.get("question"))
        except Exception:
            return False
    if m == "code":
        try:
            from . import codepath
            return codepath._eligible(item)
        except Exception:
            return False
    return False


def _feedback(codes):
    """失败码 → 应该改成哪招、哪招不能再试。码只认前缀（后面带值）。"""
    fb = routes().get("feedback") or {}
    prefer, ban, notes = [], [], []
    for c in codes or []:
        key = str(c).split(":")[0]
        d = fb.get(key)
        tail = str(c)[len(key) + 1:] if ":" in str(c) else ""
        if d is None and not tail:
            continue
        if tail and "@" in tail:
            # 失败码带的候选分数：谁高就说明下一轮该先修谁（行 vs 列 vs 分区）
            try:
                pairs = [p.split("@") for p in tail.replace("，", ",").split(",") if "@" in p]
                best = max(pairs, key=lambda kv: float(kv[1]))
                notes.append(f"{key}→{best[0]}@{best[1]}最强")
            except Exception:
                pass
        if d is None:
            continue
        for m in d.get("prefer") or []:
            if m not in prefer:
                prefer.append(m)
        for m in d.get("ban") or []:
            if m not in ban:
                ban.append(m)
        if d.get("note"):
            notes.append(d["note"])
    return {"prefer": prefer, "ban": ban, "note": "；".join(notes[:2])}


def plan(item, model, issues=None):
    """返回 {op, methods, ttype, tconf, abstain, note}。methods 已按可用性与预算裁好。

    rule 永远先跑（它不在表里），这里只给“失败了接下来试什么”。
    """
    cfg = routes()
    pf = profile(model)
    sg = pf.get("signals") or signals(model)
    ttype = pf.get("table_type") or "unknown"
    tconf = float(pf.get("confidence") or 0)
    op = (ops_of(item, model) or ["locate"])[0]
    if op not in OPS:
        op = "locate"

    table = (cfg.get("routes") or {}).get(op) or {}
    base = table.get(ttype) or table.get("unknown") or ["pick"]
    methods = [m for m in base if _avail(m, item, model)]

    # 前置方法：列语义定位要排在模型“指格子”之前——先定列、再定格，
    # 列名是 2024E/无列名 时，词面匹配必错，指格子也会跟着错。
    for m in reversed((cfg.get("prepend") or {}).get(op) or []):
        if _avail(m, item, model) and m not in methods:
            methods.insert(0, m)

    fb = _feedback(issues)
    head = [m for m in fb["prefer"]
            if m not in fb["ban"] and _avail(m, item, model)]
    methods = head + [m for m in methods if m not in head and m not in fb["ban"]]

    # 表级证据不足：不让“描述/多期”这类只能靠分区的操作走模型
    sup = pf.get("ops_supported") or []
    if tconf >= 0.6 and sup and op in ("describe", "period_values") and op not in sup:
        methods = []

    abstain = tconf < float(cfg.get("abstain_conf") or 0.45)
    if abstain:
        methods = methods[:1]                   # 拿不准就只试最便宜的一招
    methods = methods[:int(cfg.get("budget") or 2)]
    return {"op": op, "methods": methods, "ttype": ttype, "tconf": round(tconf, 2),
            "abstain": abstain, "fp": pf.get("fp") or fingerprint(model),
            "note": fb["note"] or (pf.get("note") or "")}


def pick_worth(item, model):
    """该不该把这道题送进定位器：只有“结构损坏且定型很确定”才不送。"""
    try:
        pf = profile(model)
    except Exception:
        return True
    return not (pf.get("table_type") == "broken" and float(pf.get("confidence") or 0) >= 0.65)


def code_worth(item, why):
    """该不该给这道题留代码兜底的预算：表本身不成立时，写代码也读不到。"""
    if not why:
        return True
    head = str(why).split(":")[0]
    if head in ("E_grid_no_header", "E_grid_fragment", "E_no_grid", "E_no_table"):
        return False
    if head == "E_ung_no_section" and (item.get("af") or "") == "string":
        return True
    return True


# ---------- 5 档案 ----------
def note(item, plan_d, hit, why_in="", why_out="", ms=0, tried=None):
    """记一条分诊档案：表型/操作/信号/方法序列/命中/耗时。"""
    _ITEMS.append({
        "id": str(item.get("id")), "file": item.get("file"),
        "fp": plan_d.get("fp"), "ttype": plan_d.get("ttype"),
        "tconf": plan_d.get("tconf"), "op": plan_d.get("op"),
        "methods": plan_d.get("methods") or [], "hit": bool(hit),
        "why_in": (why_in or "")[:60], "why_out": (why_out or "")[:60],
        "tried": tried or [], "ms": int(ms),
    })


def flush():
    """把档案合并进 out/triage_archive.json（按 id 覆盖，保留历史轮次统计）。"""
    if not _ITEMS:
        return 0
    old = []
    if os.path.exists(ARCHIVE):
        try:
            with open(ARCHIVE, encoding="utf-8") as f:
                old = json.load(f)
        except Exception:
            old = []
    if isinstance(old, dict):
        old = old.get("items") or []
    new_by_id = {d["id"]: d for d in _ITEMS}
    merged = [new_by_id.pop(r.get("id"), r) for r in old]
    merged.extend(new_by_id.values())
    anc = len(old)
    tail = merged[anc:] if len(merged) > anc else []
    stats = {}
    for d in merged:
        k = f'{d.get("ttype")}/{d.get("op")}'
        s = stats.setdefault(k, {"n": 0, "hit": 0})
        s["n"] += 1
        s["hit"] += 1 if d.get("hit") else 0
    for k in stats:
        stats[k]["rate"] = round(stats[k]["hit"] / max(1, stats[k]["n"]), 2)
    payload = {"updated": time.strftime("%Y-%m-%d %H:%M:%S"),
               "total": len(merged), "hit": sum(1 for d in merged if d.get("hit")),
               "stats": stats, "items": merged}
    tmp = ARCHIVE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ARCHIVE)
    n = len(tail)
    _ITEMS.clear()
    return n


def main():
    """用法：
      python -m solver.triage 010.png     # 只看这一个文件的体检/定型/选路
      python -m solver.triage --stats     # 看档案汇总
    """
    import sys
    from .intake import ensure_grids
    from .model import build_model
    from .runner import load_items

    args = sys.argv[1:]
    if "--stats" in args:
        if not os.path.exists(ARCHIVE):
            print("没有档案")
            return
        with open(ARCHIVE, encoding="utf-8") as f:
            d = json.load(f)
        print(json.dumps({k: d[k] for k in ("updated", "total", "hit", "stats")},
                         ensure_ascii=False, indent=1))
        return
    only = next((a for a in args if not a.startswith("--")), None)
    items = [it for it in load_items() if not only or it.get("file") == only]
    grids, _info = ensure_grids(only) if only else ([], {})
    if not grids:
        print("没有网格")
        return
    from .scope import scope
    for g in grids:
        m = build_model(g)
        print("=" * 60)
        print(json.dumps({"page": m.page, "caption": m.caption[:40],
                          **signals(m)}, ensure_ascii=False))
        pf = profile(m)
        print(json.dumps({k: pf[k] for k in ("table_type", "confidence", "by", "note")},
                         ensure_ascii=False))
        for q in items:
            if scope(q, grids) is not g:
                continue
            p = plan(q, m)
            print(json.dumps({"id": q.get("id"), "op": p["op"], "ttype": p["ttype"],
                              "tconf": p["tconf"], "methods": p["methods"],
                              "abstain": p["abstain"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
