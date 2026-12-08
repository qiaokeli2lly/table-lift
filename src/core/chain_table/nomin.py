# -*- coding: utf-8 -*-
"""提名 + 确定性核验：让模型在“带行列编号的表视图”里指出是哪个格子，
程序回表取该格原文。模型因此无法编造表里没有的值。

核验项（任一不过就不采纳）：
  1) 坐标在范围内、格子非空、不是备注/说明列、不是超长段落
  2) 问“是什么”却回纯数字 → 多半选错格
  3) 问“变动/增减”，列名却不是变动列 → 选错列
  4) 序位题（第N名/最…）与算式题（差值/占比/…）单格答不了 → 不答
  5) 行标签+列名与问句没有任何二字交集 → 归属不可信
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import json, os, re

CACHE = os.path.join(_OUT_DIR, "cache", "nominate")

PROMPT = """下面是一张表格的程序化视图。行用 R 编号，列用 C 编号。
表头（可能多行）：
{header}

数据区（每行：行号 | 行标签 | 各列的值）：
{body}

问题：{question}

请在表中指出“该问题的答案所在的单元格”。规则：
1. 只回一个 JSON：{{"row": 行号整数, "col": 列号整数}}
2. 必须定位到**具体的一个格子**；如果答案需要计算，直接回 {{"none": true}}。
3. 如果表里根本没有这个信息，回 {{"none": true}}。
4. 不要输出答案文本，不要解释。
"""


def view(m, max_rows=45, max_cols=12):
    w = min(m.width, max_cols)
    he = max(0, m.he)
    head = " ; ".join("C%d=%s" % (c, (m.header_of(c) or "")[:24]) for c in range(w))
    body = []
    for r in range(he, min(len(m.rows), he + max_rows)):
        lab = (m.row_label(r) or "")[:24]
        vals = " | ".join((m.text(r, c) or "")[:22] for c in range(w))
        body.append("R%d | %s | %s" % (r, lab, vals))
    return head, "\n".join(body)


def parse_pos(txt):
    m = re.search(r"\{[^{}]*\}", txt or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except Exception:
        return None
    if d.get("none"):
        return None
    try:
        return int(d["row"]), int(d["col"])
    except Exception:
        return None


def _numlike(s):
    t = str(s or "").replace(",", "").replace("，", "").strip("%")
    try:
        float(t)
        return True
    except Exception:
        return False


_STOP = set("的了是在和与及或为请问提取多少哪个什么对应值表中该这那些")


def _bigrams(s):
    s = re.sub(r"[\s，,。？?：:；;“”\"'（）()\[\]【】/、|]+", "", s or "")
    return {s[i:i + 2] for i in range(len(s) - 1)} - _STOP


def verify(item, model, pos, value):
    q = item.get("question") or ""
    af = (item.get("af") or "").strip()
    if af == "string" and _numlike(value):
        return "num_as_text"
    if re.search(r"变动|变化|增减|增长|下降|差额", q):
        col = model.header_of(pos[1]) or ""
        if not re.search(r"变动|变化|增减|增长|下降|差额|增加|减少", col):
            return "op_col_missing"
    if re.search(r"第[一二三四五六七八九十\d]+名|排名|最[高低大小多]", q):
        return "needs_rank"
    if re.search(r"差值|之差|相差|减去|除以|乘以|占比|百分比|%|增长率|平均值|总和", q):
        return "needs_calc"
    ctx = (model.header_of(pos[1]) or "") + (model.row_label(pos[0]) or "")
    if not (_bigrams(q) & _bigrams(ctx)):
        return "no_ctx_match"
    return ""


def bad_col(model, c, val):
    name = model.header_of(c) or ""
    if name and any(k in name for k in ("备注", "说明", "注释", "Remarks", "Note")):
        return "annotation_col"
    if not val:
        return "empty_cell"
    if len(val) > 80:
        return "too_long"
    return ""


def nominate(item, model, force=False):
    qid = str(item["id"])
    fp = os.path.join(CACHE, "%s.json" % qid)
    if os.path.exists(fp) and not force:
        return json.load(open(fp, encoding="utf-8"))
    head, body = view(model)
    from ..shared import providers
    r = providers.text_call(
        PROMPT.format(header=head, body=body, question=item.get("question") or ""),
        model="qwen-plus", max_tokens=64)
    pos = parse_pos(r.get("text") or "") if r.get("ok") else None
    out = {"id": qid, "ok": False, "pos": list(pos) if pos else None,
           "raw": (r.get("text") or "")[:80], "why": ""}
    if not pos:
        out["why"] = "no_pos"
    else:
        r0, c0 = pos
        if not (0 <= r0 < len(model.rows) and 0 <= c0 < model.width):
            out["why"] = "out_of_range"
        else:
            val = model.text(r0, c0)
            bad = bad_col(model, c0, val) or verify(item, model, (r0, c0), val)
            out["value"] = val
            out["why"] = bad
            out["ok"] = not bad
    os.makedirs(CACHE, exist_ok=True)
    json.dump(out, open(fp, "w", encoding="utf-8"), ensure_ascii=False)
    return out


PROMPT_MANY = """下面是一张表格的程序化视图。行用 R 编号，列用 C 编号。
表头：
{header}

数据区（每行：行号 | 行标签 | 各列的值）：
{body}

题目要求按顺序取出下列 {n} 个字段的值：
{fields}

请为每个字段各指出一个单元格。只回一个 JSON 数组，元素形如
{{"field": "字段原文", "row": 行号, "col": 列号}}
规则：必须逐个定位到**具体的格子**；某个字段在表里找不到就回 {{"field": "...", "none": true}}。
不要输出答案文本，不要解释。
"""


def nominate_many(item, model, fields, force=False):
    """多字段提名：一问多值（数组题）。缺任一字段就整题不答。"""
    qid = str(item["id"])
    fp = os.path.join(CACHE, "%s.multi.json" % qid)
    if os.path.exists(fp) and not force:
        return json.load(open(fp, encoding="utf-8"))
    head, body = view(model)
    from ..shared import providers
    r = providers.text_call(
        PROMPT_MANY.format(header=head, body=body, n=len(fields),
                           fields="\n".join("- " + f for f in fields)),
        model="qwen-plus", max_tokens=400)
    out = {"id": qid, "ok": False, "items": [], "why": ""}
    if not r.get("ok"):
        out["why"] = "llm_fail"
    else:
        m = re.search(r"\[.*\]", r.get("text") or "", re.S)
        data = []
        if m:
            try:
                data = json.loads(m.group(0))
            except Exception:
                data = []
        if len(data) != len(fields):
            out["why"] = "count_mismatch"
        else:
            vals, bad = [], ""
            for d in data:
                if d.get("none"):
                    bad = "none_field"
                    break
                try:
                    r0 = int(float(str(d.get("row")).strip(" \"'")))
                    c0 = int(float(str(d.get("col")).strip(" \"'")))
                except Exception:
                    bad = "bad_pos"
                    break
                if not (0 <= r0 < len(model.rows) and 0 <= c0 < model.width):
                    bad = "out_of_range"
                    break
                v = model.text(r0, c0)
                b2 = bad_col(model, c0, v)
                if b2:
                    bad = b2
                    break
                vals.append({"row": r0, "col": c0, "value": v,
                             "field": str(d.get("field") or "")})
            if not bad:
                out.update({"ok": True, "items": vals})
            else:
                out["why"] = bad
    os.makedirs(CACHE, exist_ok=True)
    json.dump(out, open(fp, "w", encoding="utf-8"), ensure_ascii=False)
    return out


PROMPT_LIST = """下面是一张表格的程序化视图。行用 R 编号，列用 C 编号。
表头：
{header}

数据区（每行：行号 | 行标签 | 各列的值）：
{body}

题目：{question}

题目要求给出**某一列里若干个连续/离散行的值**。请指出是哪一列、哪几行。
只回一个 JSON：{{"col": 列号, "rows": [行号, ...]}}
规则：行按表内顺序；不确定就回 {{"none": true}}；不要输出答案文本。
"""


def nominate_list(item, model, force=False):
    """列枚举题（“列出所有…”“包括哪些部分”）：给列号+行号列表，程序逐格取值。"""
    qid = str(item["id"])
    fp = os.path.join(CACHE, "%s.list.json" % qid)
    if os.path.exists(fp) and not force:
        return json.load(open(fp, encoding="utf-8"))
    head, body = view(model)
    from ..shared import providers
    r = providers.text_call(
        PROMPT_LIST.format(header=head, body=body, question=item.get("question") or ""),
        model="qwen-plus", max_tokens=200)
    out = {"id": qid, "ok": False, "items": [], "why": ""}
    if not r.get("ok"):
        out["why"] = "llm_fail"
    else:
        m = re.search(r"\{.*\}", r.get("text") or "", re.S)
        d = {}
        if m:
            try:
                d = json.loads(m.group(0))
            except Exception:
                d = {}
        if d.get("none") or "col" not in d or "rows" not in d:
            out["why"] = "no_pos"
        else:
            try:
                c0 = int(float(str(d["col"]).strip(" \"'")))
                rows = [int(float(str(x).strip(" \"'"))) for x in d["rows"]]
            except Exception:
                rows, c0 = [], -1
            if not (0 <= c0 < model.width) or len(rows) < 2:
                out["why"] = "bad_pos"
            else:
                items, bad = [], ""
                for r0 in sorted(set(rows)):
                    if not (0 <= r0 < len(model.rows)):
                        bad = "out_of_range"
                        break
                    v = model.text(r0, c0)
                    b2 = bad_col(model, c0, v)
                    if b2:
                        bad = b2
                        break
                    items.append({"row": r0, "col": c0, "value": v})
                if not bad:
                    out.update({"ok": True, "items": items})
                else:
                    out["why"] = bad
    os.makedirs(CACHE, exist_ok=True)
    json.dump(out, open(fp, "w", encoding="utf-8"), ensure_ascii=False)
    return out


def try_solve(item, model):
    """给 pipeline 用的兜底：只在单值题上补，返回 answer 或 None。"""
    af = (item.get("af") or "").strip()
    if af not in ("number", "string"):
        return None
    try:
        o = nominate(item, model)
    except Exception:
        return None
    if not o.get("ok"):
        return None
    val = str(o.get("value") or "").strip()
    if af == "number":
        from .answer_format import _num
        n = _num(val)
        return n if n is not None else None
    return val if val and len(val) <= 60 else None
