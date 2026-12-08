# -*- coding: utf-8 -*-
"""子问题分解 + 题型判定：只在“表上能落地的证据”范围内拆。

依据 EVA 的批评：分解不受证据约束，就会拆出表里根本不存在的子问题。
所以这里的每一步都做 grounding——拆出来的每个目标必须能指到具体的行/列/区域，
指不到就判“证据不足”，绝不交给模型自由发挥。

题型六判：structure / count / list / scalar / boolean / free，并与 af 强绑定。
"""
import re

from .expr import plan as _expr_plan
from .link import link, link_target
from .normalize import ask_periods

_COUNT = re.compile(r"(有几项|有几条|有多少项|有多少个|多少个|几项|数量|个数)")
_DESC = re.compile(r"(包括哪|由哪些|由那些|有哪些部分|哪几部分|分别包括|由哪|组成)")
_SUM = re.compile(r"(合计|总计|之和|总额|相加|\+)")
_ARG = re.compile(r"(最高|最大|最低|最小)")
_THR = re.compile(r"(不低于|不少于|高于|大于|超过|不超过|不高于|低于|小于|少于)\s*([\d.]+)\s*[%％]?")
_DIFF = re.compile(r"(差额|差值|变动是多少|增减|净额|扣除|去除|不计算)")
_LIST = re.compile(r"(列出所有|分别是|各是|分别为)")
_BOOL = re.compile(r"^(是否|有没有|能否)")
# “比例相同且均为 10%” / “并列且都是 15%”：一列里取等值行
_TIE = re.compile(r"(?:相同|一样|并列).{0,12}?(?:均为|都是|为|等于)\s*([\d.]+)\s*[%％]?")
# “哪类客户更高”：同一行两列比大小
_PAIR = re.compile(r"哪(?:类|个|种|边|方)")
_LOWHIGH = re.compile(r"(更高|更低|较高|较低)")


def answer_type(question, af, family="", links=None):
    """六型判定：先看 af（硬约束），再看问句形态。"""
    q = question or ""
    if af == "json" or family == "structure" or re.search(r"(恢复|还原).{0,40}结构", q):
        return "structure"
    if _BOOL.search(q):
        return "boolean"
    if _COUNT.search(q):
        return "count"
    if af == "json_array":
        return "list"
    if _DESC.search(q):
        return "list"
    if af == "number":
        return "scalar"
    if af == "string":
        return "free"
    return "scalar"


def _pos(text, question):
    i = (question or "").find(text or "")
    return i if i >= 0 else 10 ** 6


def _uniq(items, key):
    out, seen = [], set()
    for it in items or []:
        k = it.get(key)
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    return out


def _cat_scope(model, q):
    """题面点到大类名时，把极值/取行限制在该大类块内（061 的 Everyday Writing 等）。"""
    get = getattr(model, "category_scope", None)
    if not get:
        return {}
    sc = get(q)
    return {"r0": sc[0], "r1": sc[1]} if sc else {}


def _key(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", str(s or "").lower())


def _resolve_rows(rows, question, model):
    """同一标签出现多次时按题面消歧：TOTAL vs Subtotal；<类别> 后最近的小计行。"""
    qk = _key(question)
    # 1) 题面明确要“TOTAL 行/row”（不是 Subtotal）：只留标签以 total 开头的行
    if re.search(r"(?:\btotal\b|总计)\s*(?:行|row)", question or "", re.I) \
            and "subtotal" not in qk:
        top = [r for r in rows
               if _key(r.get("label", "")).startswith("total")
               and "subtotal" not in _key(r.get("label", ""))]
        if top:
            rows = [top[0]] + [r for r in rows if r is not top[0]]
    # 2) 题面是“<类别> Subtotal”：先定类别行，再取它下面最近的小计行
    if ("subtotal" in _key(question) or "小计" in question) and model is not None:
        seen = {r["row"] for r in rows}
        for rr in range(max(0, model.he) + 1, len(model.rows)):
            lab = model.row_label(rr) or ""
            if ("subtotal" in _key(lab) or "小计" in lab) and rr not in seen:
                rows.append({"row": rr, "label": lab, "score": 2.9,
                             "kind": "row", "mention": "Subtotal"})
    subs = [r for r in rows
            if "subtotal" in _key(r.get("label", "")) or "小计" in (r.get("label") or "")]
    cats = [r for r in rows if r not in subs]
    if subs and cats:
        pre = question.split("Subtotal")[0] if "Subtotal" in question else question
        pk = _key(pre)

        def cat_score(r):
            lab = _key(r.get("label", ""))
            toks = [t for t in re.split(r"[^0-9a-z\u4e00-\u9fff]+", (r.get("label") or "").lower()) if t]
            hits = sum(1 for t in toks if len(t) >= 2 and _key(t) in pk)
            return (hits, len(lab), -_pos(r.get("mention", ""), question))

        cat = max(cats, key=cat_score)
        after = [s for s in subs if s["row"] > cat["row"]]
        pick = (min(after, key=lambda s: s["row"] - cat["row"]) if after
                else min(subs, key=lambda s: abs(s["row"] - cat["row"])))
        rows = [pick] + [r for r in rows if r is not pick]
    return rows


def _rows(links, question, model=None):
    rows = _uniq(links.get("rows") or [], "row")
    rows = sorted(rows, key=lambda d: (_pos(d.get("mention", ""), question), d["row"]))
    if model is not None and len(rows) > 1:
        rows = _resolve_rows(rows, question, model)
    return rows


def _cols(links, question):
    # 先按证据强度，再按问句里出现的先后：问句先提“住宅”不代表 Inland 就是主列，
    # “住宅客户 Total”里的 Total 才是落点（证据 4.1 > 1.4）。
    # 复合列按 (col, part) 去重：After ALL 与 After VP 是同一物理列的两个子列。
    seen, cols = set(), []
    for d in links.get("columns") or []:
        k = (d.get("col"), d.get("part"))
        if k in seen:
            continue
        seen.add(k)
        cols.append(d)
    return sorted(cols, key=lambda d: (-float(d.get("score") or 0),
                                       _pos(d.get("mention", ""), question), d["col"]))


def _secs(links):
    return _uniq(links.get("sections") or [], "section")


def _period_col(model, question, cols, period=None):
    """期别 → 列；没有期别就用链接到的第一列；再没有返回 None（执行器按行内首个数值找）。"""
    periods = [period] if period else ask_periods(question)
    for p in periods:
        got = model.columns_for_period(p)
        if got:
            return got[0]
    if cols:
        c = cols[0]["col"]
        # 第 0 列是行标签，不是取值列；交给执行器按行内首个数值列找
        return None if c == 0 else c
    return None


def _cp(cols, i=0):
    """列引用 → 取格参数：复合列带 part，普通列只有 col。"""
    if not cols or i >= len(cols):
        return {}
    c = cols[i]
    d = {"col": c.get("col")}
    if c.get("part") is not None:
        d["part"] = c["part"]
    return d


def _part_of_col(cols, col):
    """选中的 col 若是复合列的子列，返回它的段号。"""
    for c in cols or []:
        if c.get("col") == col and c.get("part") is not None:
            return c["part"]
    return None


def _sub(op, grounded=True, **kw):
    d = {"op": op, "grounded": bool(grounded)}
    d.update(kw)
    return d


def _done(typ, subs, notes, periods, rows, cols):
    return {"type": typ, "subs": subs, "notes": notes, "periods": periods,
            "rows": [r["row"] for r in rows], "cols": [c["col"] for c in cols]}


def _cand(links):
    """失败码带上“差一点”的候选：告诉下一轮是列没对上还是行没对上、差多少。

    以前只写 E_ung_no_col，路由器只能笼统地“换一招”；
    带上候选分数后，下一轮可以针对性改判（例如 row 0.71 明显高于 col 0.42 → 优先指行）。
    """
    name = {"column": "col", "row": "row", "cell": "cell", "section": "sec"}
    ms = [m for m in (links.get("mentions") or []) if m.get("kind") in name]
    ms = sorted(ms, key=lambda m: -float(m.get("score") or 0))[:2]
    if not ms:
        return ""
    return ":" + ",".join(f"{name[m['kind']]}@{round(float(m.get('score') or 0), 2)}"
                          for m in ms)


_MULTI = re.compile(r"按表中顺序列出|按表中顺序给出|依次列出|按顺序给出"
                    r"|的全部数据|的全部列|所有列|的顺序(?:返回|给出|排列|输出)")


def _fields(q):
    """拆出“A、B、C”形式的字段序列：冒号后 / 引号里带顿号的列表。"""
    m = re.search(r"[：:]\s*(.+)$", q)
    if not m:
        # “按照“住宅 Inland、住宅 Mild、…、商业 Total”的顺序返回”
        qm = re.search(r"[“\"]([^”\"]*[、，,][^”\"]*)[”\"]", q)
        if not qm:
            return []
        s = qm.group(1).strip(" 　。；;")
    else:
        s = m.group(1).strip(" 　。；;")
    out = []
    for p in re.split(r"[、，,/／]", s):
        p = re.sub(r"^(以及|和|及)", "", p.strip(" 　。；;、")).strip()
        if 1 <= len(p) <= 30:
            out.append(p)
    return out


def _single_row(model):
    """表里只有一行数据时，组合题默认就取这一行。"""
    rows = [r for r in range(max(0, model.he) + 1, len(model.rows))
            if any(model.text(r, c) for c in range(model.width))]
    return rows[0] if len(rows) == 1 else None


def _cover(a, b):
    """字段名与列名的覆盖度：完全包含记 1，否则按二元字组重叠算。"""
    na = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", a or "").lower()
    nb = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", b or "").lower()
    if not na or not nb:
        return 0.0
    if na in nb or nb in na:
        return 1.0
    ga = {na[i:i + 2] for i in range(len(na) - 1)} or {na}
    gb = {nb[i:i + 2] for i in range(len(nb) - 1)} or {nb}
    return len(ga & gb) / max(1, len(ga))


def _col_of(model, field):
    """字段名 → 列号。中文走词表按 token 命中数对齐，英文按列名覆盖度。"""
    try:
        cs = model.find_columns(field, top=3)
    except Exception:
        return None
    from . import lexicon
    if lexicon._has_cjk(field):
        qtok = {w for w in re.findall(r"[a-z]{3,}", lexicon.expand(field).lower())}
        best = None
        for c in cs or []:
            col = int(c["col"])
            words = {w for w in re.findall(r"[a-z]{3,}", str(model.header_of(col) or "").lower())}
            hit = len(qtok & words)
            if best is None or hit > best[0]:
                best = (hit, col)
        return best[1] if best and best[0] >= 1 else None
    for c in cs or []:
        col = int(c["col"])
        if _cover(field, model.header_of(col) or "") >= 0.5:
            return col
    return None


def decompose(question, model, af="", links=None, family="", item=None):
    """返回 {type, subs, ungrounded, notes}。subs 里每个算子都能被 execute 直接跑。"""
    q = question or ""
    links = links if links is not None else link(q, model)
    typ = answer_type(q, af, family, links)
    rows = _rows(links, q, model)
    cols = _cols(links, q)
    secs = _secs(links)
    cells = _uniq(links.get("cells") or [], "cell")
    periods = ask_periods(q)
    # 限定语是排除项，不是目标：“不考虑 Sample Size”不能把答案锁到样本量行
    lims = [x.strip() for x in re.findall(
        r"(?:不考虑|不计算|排除|不算|不含|不包括|扣除|去除)([^，,。？?；;]{2,14})", q) if x.strip()]
    if lims and rows:
        keep = [r for r in rows if not any(l in (r.get("label") or "") for l in lims)]
        rows = keep or rows
    subs, notes = [], []

    # ---- 列扫描族：先于题型分派，因为这几种问法在 scalar/list/free 里都会出现 ----
    m_pair, m_low = _PAIR.search(q), _LOWHIGH.search(q)
    if len(cols) >= 2 and m_pair and m_low and rows and typ not in ("count", "structure"):
        # “A 和 B 的 X，哪类更高”：同一行两列比大小
        subs.append(_sub("paircmp", row=rows[0]["row"],
                         cols=[cols[0]["col"], cols[1]["col"]],
                         key=("min" if m_low.group(1) in ("更低", "较低") else "max")))
        return _done(typ, subs, notes, periods, rows, cols)
    if _LIST.search(q) and rows and len(cols) >= 2 and not _MULTI.search(q):
        # “A 和 B 的 X 分别是多少”：同一行、多个组列，按问句里出现的先后排
        def _pos_of(c):
            m = c.get("mention") or ""
            i = q.find(m) if m else -1
            return i if i >= 0 else 10 ** 6
        order = sorted(cols, key=lambda c: (_pos_of(c), c["col"]))
        # 题面里的“总/Inland/Mild”指定了叶子列：先按叶子过滤，再每组取一列。
        # “住宅客户与小型商业客户的总样本量”问的是两组各自的 Total，不是 Inland。
        from . import lexicon as _lex
        leafs = {str(c.get("name") or "").split("/")[-1].strip().lower() for c in order}
        ltok = {w for w in re.findall(r"[a-z]{3,}", _lex.expand(q).lower())}
        want = leafs & ltok
        if len(want) == 1:
            w = next(iter(want))
            order = [c for c in order
                     if str(c.get("name") or "").split("/")[-1].strip().lower() == w] or order
        best_of, gpos = {}, {}
        for c in order:
            grp = str(c.get("name") or "").split("/")[0]
            gpos.setdefault(grp, _pos_of(c))
            if grp not in best_of or float(c.get("score") or 0) > float(best_of[grp].get("score") or 0):
                best_of[grp] = c
        pick = [best_of[g] for g in sorted(best_of, key=lambda g: (gpos[g], g))]
        subs.append(_sub("cells", items=[{"row": rows[0]["row"], "col": c["col"]}
                                         for c in pick[:6]]))
        return _done(typ, subs, notes, periods, rows, cols)
    if _SUM.search(q) and len(rows) == 1 and not [c for c in cols if float(c.get("score") or 0) >= 2.0] \
            and typ not in ("structure",):
        # “所有样本量，总计是多少”：一行跨列的合计（列向 sum 的另一条轴）。
        # 只有弱列线索（“样本量”顺带命中 Total 1.4）不算指定了列。
        subs.append(_sub("sum_row", row=rows[0]["row"]))
        return _done(typ, subs, notes, periods, rows, cols)


    if typ == "structure":
        subs.append(_sub("structure",
                         stype=(item or {}).get("sub") or "header",
                         partial=(item or {}).get("partial")))

    elif typ == "boolean":
        # 布尔题必须先落到一个具体值，再按问句判定（值由执行器取，判定由代码做）
        if rows:
            subs.append(_sub("boolean", row=rows[0]["row"],
                             col=_period_col(model, q, cols), question=q))
        else:
            subs.append(_sub("boolean", grounded=False,
                             ung="E_ung_no_row" + _cand(links), question=q))

    elif typ == "count":
        title = secs[0]["section"] if secs else ""
        # “属于X的产品有多少个”：X 是某一列里的值，计数必须带这个条件
        vals = _uniq(links.get("cells") or [], "text")
        where = ({"col": vals[0]["c"], "value": vals[0]["text"]} if vals else None)
        if where is None and rows and not title:
            # 行标签也能当条件（如按公司名计数），列取行标签所在的首列
            where = {"col": 0, "value": rows[0]["label"]}
        subs.append(_sub("count", title=title, where=where))

    elif typ == "list":
        fields = _fields(q) if _MULTI.search(q) else []
        if len(fields) >= 2:
            # 组合列举题：一个答案要按顺序给 N 个字段。以前被当成普通“列表题”，
            # 只取到一列，答案天然不完整。这里逐字段落列，缺一个就整题不答，
            # 不拿残缺数组充数。
            row = rows[0]["row"] if rows else _single_row(model)
            items, miss = [], []
            for f in fields:
                c = _col_of(model, f)
                if c is None:
                    miss.append(f)
                else:
                    items.append({"row": row, "col": c, "label": f})
            if (items and not miss and row is not None
                    and len({i["col"] for i in items}) == len(items)):
                subs.append(_sub("cells", items=items))
            else:
                if miss:
                    notes.append("缺字段:" + "/".join(miss[:3]))
                subs.append(_sub("cells", grounded=False,
                                 ung="E_ung_no_col" + _cand(links), items=[]))
        elif _ARG.search(q) and cols:
            # “比例最高的选项是什么？比例是多少？”：一个答案要标签+值
            m_arg = _ARG.search(q)
            subs.append(_sub("argmax_pair", **{**_cp(cols), "col": cols[0]["col"]},
                             key=("min" if m_arg.group(1) in ("最低", "最小") else "max"),
                             **_cat_scope(model, q)))
        elif _TIE.search(q) and cols:
            m_tie = _TIE.search(q)
            subs.append(_sub("ties", **_cp(cols), value=float(m_tie.group(1))))
        elif len(cols) >= 2 and _PAIR.search(q) and _LOWHIGH.search(q) and rows:
            subs.append(_sub("paircmp", row=rows[0]["row"],
                             cols=[cols[0]["col"], cols[1]["col"]],
                             key=("min" if _LOWHIGH.search(q).group(1) in ("更低", "较低") else "max")))
        elif _LIST.search(q) and rows and len(cols) >= 2 and not _MULTI.search(q):
            # “A 和 B 的 X 分别是多少”：同一行、多个组列，按问句里出现的先后排
            order = sorted(cols, key=lambda c: (q.find(c.get("mention") or "") if c.get("mention")
                                                and q.find(c.get("mention") or "") >= 0 else 10 ** 6))
            items = [{"row": rows[0]["row"], "col": c["col"]} for c in order[:6]]
            subs.append(_sub("cells", items=items))
        elif _THR.search(q):
            m_thr = _THR.search(q)
            subs.append(_sub("filter", **_cp(cols),
                             cmp=m_thr.group(1), thr=float(m_thr.group(2))))
        elif _DESC.search(q):
            title = secs[0]["section"] if secs else (rows[0]["label"] if rows else "")
            subs.append(_sub("describe", grounded=bool(title),
                             ung="E_ung_no_section" + _cand(links),
                             title=title))
        elif len(periods) >= 2 and rows:
            subs.append(_sub("period_values", row=rows[0]["row"], periods=periods))
        elif len(periods) >= 2 and secs:
            subs.append(_sub("section_values", title=secs[0]["section"],
                             periods=periods))
        elif secs and not rows:
            subs.append(_sub("section_values", title=secs[0]["section"],
                             periods=periods or [None]))
        elif rows:
            subs.append(_sub("cells", items=[
                {"row": r["row"], "col": _period_col(model, q, cols),
                 "label": r["label"]} for r in rows]))
        else:
            subs.append(_sub("cells", grounded=False,
                             ung="E_ung_no_row" + _cand(links), items=[]))

    elif typ == "scalar" and (esub := _expr_plan(q, model, rows, links)):
        # 受限算式：多期合计 / 多行合计，编译成 refs+formula，逐格可复算
        subs.append(esub)
        notes.extend(esub.get("notes") or [])

    elif typ == "scalar":
        lim = re.findall(r"(?:不计算|扣除|去除|不含|不包括)([^，,。？?；;]{2,14})", q)
        lim_rows = [r for r in rows if r.get("mention") in lim]
        main_rows = [r for r in rows if r not in lim_rows]
        if _DIFF.search(q) and (len(main_rows) + len(lim_rows)) >= 2:
            a = (main_rows or rows)[0]
            b = (lim_rows or [r for r in rows if r is not a])[0]
            col = _period_col(model, q, cols)
            pt = _part_of_col(cols, col)
            subs.append(_sub("diff", a={"row": a["row"]}, b={"row": b["row"]},
                             col=col, **({"part": pt} if pt is not None else {})))
        elif (_DIFF.search(q) and len(rows) == 1 and len(cols) >= 2
              and cols[0]["col"] != cols[1]["col"]):
            # 同一行、两个不同的列相减：按问句里出现的顺序定 a/b
            def _cpos(d):
                # 先看 mention 在问句里的位置；mention 相同（都写成 Before ALL）时
                # 退到列名里的组名（After / Before）在问句里的位置。
                p0 = _pos(d.get("mention", ""), q)
                ql = (q or "").lower()
                alt = [ql.find(t.lower()) for t in re.split(r"[/\s]+", str(d.get("name") or ""))
                       if len(t) >= 3 and ql.find(t.lower()) >= 0]
                return (p0, min(alt) if alt else p0)
            cc = sorted(cols[:2], key=_cpos)
            subs.append(_sub("col_diff", row=rows[0]["row"],
                             a=_cp(cc, 0), b=_cp(cc, 1)))
        elif _DIFF.search(q) and len(rows) == 1:
            col = _period_col(model, q, cols)
            pt = _part_of_col(cols, col)
            subs.append(_sub("period_diff", row=rows[0]["row"],
                             col=col, **({"part": pt} if pt is not None else {}),
                             periods=(periods[:2] if len(periods) >= 2
                                      else ["current", "prior"])))
        elif _SUM.search(q) and len(rows) >= 2:
            subs.append(_sub("sum", rows=[r["row"] for r in rows],
                             col=_period_col(model, q, cols), periods=periods))
        elif rows:
            _col = _period_col(model, q, cols)
            _pt = _part_of_col(cols, _col)
            subs.append(_sub("cell", row=rows[0]["row"],
                             col=_col, **({"part": _pt} if _pt is not None else {}), periods=periods))
        elif cells:
            # 链路只落到某个格子（横排键值、实体单元格）：直接取同格或右侧值
            subs.append(_sub("cell", row=cells[0]["r"], col=cells[0]["c"],
                             periods=periods))
        else:
            subs.append(_sub("cell", grounded=False,
                             ung=(("E_ung_no_row" if cols else "E_ung_no_col")
                                  + _cand(links)),
                             row=None, col=_period_col(model, q, cols), periods=periods))

    else:  # free
        if _ARG.search(q):
            subs.append(_sub("argmax", **_cp(cols),
                             key=("min" if _ARG.search(q).group(1) in ("最低", "最小") else "max"),
                             **_cat_scope(model, q)))
        elif rows:
            _col = _period_col(model, q, cols)
            _pt = _part_of_col(cols, _col)
            subs.append(_sub("cell", row=rows[0]["row"],
                             col=_col, **({"part": _pt} if _pt is not None else {}), periods=periods))
        elif cells and cols:
            # 实体落在某个格子里（如“扣子”在产品名一列），目标是它同一行的属性列
            subs.append(_sub("cell", row=cells[0]["r"], **_cp(cols)))
        elif cells:
            # 横排键值：值就在标签右边那一格
            subs.append(_sub("cell", row=cells[0]["r"], col=cells[0]["c"]))
        elif secs:
            subs.append(_sub("describe", title=secs[0]["section"]))
        else:
            subs.append(_sub("describe", grounded=False,
                             ung="E_ung_no_section" + _cand(links), title=""))

    # 无法验证的限定语：保留提醒，不假装执行
    for w in ("不计算", "扣除", "去除", "不含"):
        if w in q:
            notes.append(f"limiter:{w}（执行器未建模的限定语，答案可能偏大）")

    if links.get("ungrounded"):
        notes.append("ungrounded:" + "、".join(links["ungrounded"][:5]))

    return {"type": typ, "subs": subs, "notes": notes,
            "periods": periods, "rows": [r["row"] for r in rows],
            "cols": [c["col"] for c in cols]}


# ---------- 自查：不执行，只看分解是否落地 ----------
def grounded_ratio(dec):
    subs = dec.get("subs") or []
    if not subs:
        return 0.0
    return round(sum(1 for s in subs if s.get("grounded", True)) / len(subs), 2)


def explain(dec):
    parts = [f"type={dec['type']}"]
    for s in dec["subs"]:
        kv = ",".join(f"{k}={v}" for k, v in s.items() if k not in ("op", "grounded"))
        parts.append(f"  {s['op']}({kv})" + ("" if s.get("grounded", True) else " [未落地]"))
    return "\n".join(parts)
