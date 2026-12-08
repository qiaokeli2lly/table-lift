# -*- coding: utf-8 -*-
"""LLM 定位器：让 Qwen 在“编号视图”里只回答行号/列号，再由代码取数与计算。

为什么需要它：
300 道未解里 190 道是“定位不到”——问句没写字段名（97）、字段名表里没有（91）。
规则只能靠字面匹配，模型能做的是“读懂问句要哪个量，然后指位置”。
公开研究（RCI 的行列分别分类、TaPas 的选格+聚合、代码生成路线）的共同结论是：
语义交给模型、算术交给程序，比让模型直接报数稳得多。

三条省钱的硬约束（都是实测出来的）：
1. 同一张表只发一次卡片：N 道题打成一个请求（solve_batch），不逐题重发整表；
2. 只把规则预筛出的候选列（≤8）连同问句一起发（_shortlist），不把全表当搜索空间；
3. 结果落 cache/pick/{id}.json，重跑与回放不再调用模型。

硬约束：
1. 只输出位置与算子，绝不允许输出数值；
2. 坐标必须落在卡片里给出的 r/c 编号内，越界直接丢；
3. 结果走同一条 execute + verify，过不了校验就当没答。
"""
from ..paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)
import hashlib
import json
import os
import re

from ..shared import providers
from .textparse import parse_json_obj as _parse
from .execute import execute, ExecError, scale_value
from .verify import verify

CACHE = os.path.join(_CACHE_DIR, "pick")
MAX_ROWS = 45
MAX_CELL = 24
BATCH = 4
BATCH_TOK = 140


def _sig():
    """失败标记的版本键：定位链上任何一个文件改了，旧标记自动失效。

    以前 .none 一旦落盘就永久生效，代码改好了也不会重试——那会把改进锁死。
    """
    h = hashlib.sha1()
    base = os.path.dirname(os.path.abspath(__file__))
    for f in ("picker.py", "execute.py", "verify.py", "model.py", "link.py",
              "decompose.py", "pipeline_v2.py"):
        try:
            with open(os.path.join(base, f), "rb") as fh:
                h.update(fh.read())
        except OSError:
            pass
    return h.hexdigest()[:12]


SIG = _sig()

TYPES = {"value", "sum", "diff", "count", "list", "argmax", "describe",
         "boolean", "period_values", "none"}

_FIELDS = """{{"type":"value|sum|diff|count|list|argmax|describe|boolean|period_values|none",
 "row": 行号, "col": 列号, "row2": 第二个行号, "seg": 段号,
 "rows": [行号...], "section": "分区标题原文",
 "where_col": 列号, "where_value": "筛行条件原文（该列文本包含它；不给 where_col 就按行标签）",
 "periods": ["current","prior"], "key": "max|min",
 "confidence": 0~1, "note": "一句话说明取哪几格"}}"""

_RULES = """规则：
1. 只许指位置，不许写出任何数值答案。
2. 列 0 是行标签列，只有问“叫什么/是哪家”时才选它。
3. 坐标必须是视图里出现过的 r/c，不要自己编号。
4. 拿不准就输出 {{"type":"none"}}。
5. value=取一格；sum=多行求和；diff=两行相减；count=数条数；
   list=列出多格；argmax=某列最大/最小那一行；describe=某分区包含哪些；
   boolean=是否；period_values=同一行多个期别。
6. 格子里出现 ¶ 表示该格有多段，每段末尾的 ‹n› 就是段号；
   题目只要其中一段时，给 "seg": n；整格作答就不要给 seg。
7. 行多、行号容易数错时不要硬数：给 "where_value"（行标签或某列的原值）让代码找行，
   要指定按哪列筛就加 "where_col"；sum / value / diff 都支持。
8. 题目要两个字段（“金额和比例”“期末与期初”）：value 只取一格，
   用 list 或 period_values 给两格/两期，不要只给一个。"""

PROMPT = """下面是表格的编号视图，行号 r、列号 c 都已写好。
问题：{q}
答案形态：{af}；题型：{family}

只输出一个 JSON，不要解释、不要代码块：
{fields}

{rules}
{hi}
表格视图：
{card}
"""

PROMPT_BATCH = """下面是同一张表的编号视图，行号 r、列号 c 都已写好。
共有 {n} 道题，请逐条给位置。只输出一个 JSON，不要解释、不要代码块：
{{"answers":[{{"id":"题号", + 下面这些字段}}]}}

每道题的字段：
{fields}

{rules}
{hi}
题目：
{qs}

表格视图：
{card}
"""


def _clip(t):
    t = (t or "").strip()
    return t[:MAX_CELL] + "…" if len(t) > MAX_CELL else t


def _cell_view(model, r, c):
    """格内文本；多段时用 ¶ 连接并标段号，供模型按段定位。

    SEG=0 时关闭，视图与整格版本完全一致；默认开启。
    """
    t = model.text(r, c)
    if os.environ.get("SEG", "1") == "0" or "\n" not in t:
        return _clip(t)
    parts = [p.strip()[:MAX_CELL] for p in t.splitlines() if p.strip()]
    return "¶".join(f"{p}‹{i}›" for i, p in enumerate(parts))


def _card(model, hint=None):
    """把表压成“编号视图”：表头行 + 列清单（带样例）+ 行清单（带标签与数值）。

    hint：规则预筛出的候选列号；给定时非候选列只留列名、不带样例，
    把模型的搜索空间压到候选上，同时不隐藏任何列的存在。
    """
    hint = list(hint or [])
    lines = []
    for r in range(0, model.he + 1):
        cells = [_cell_view(model, r, c) for c in range(model.width)]
        lines.append(f"r{r} 表头: " + " | ".join(cells))
    if hint:
        names = " / ".join(f"c{c} {_clip(model.header_of(c)) or '(无列名)'}" for c in hint)
        lines.append(f"候选列（规则预筛，可能不全）：{names}")
    lines.append("列：")
    for c in range(model.width):
        name = model.header_of(c) or "(无列名)"
        if hint and c not in hint:
            lines.append(f"  c{c} {name}｜（未预筛）")
            continue
        samples = []
        for r in range(model.he + 1, len(model.rows)):
            t = _cell_view(model, r, c)
            if t:
                samples.append(t)
            if len(samples) >= 3:
                break
        lines.append(f"  c{c} {name}｜样例 {' / '.join(samples) or '空'}")
    lines.append("行：")
    data_rows = len(model.rows) - (model.he + 1)
    if data_rows <= MAX_ROWS:
        for r in range(model.he + 1, len(model.rows)):
            label = _clip(model.row_label(r))
            # 每格都带列号：不给列号时模型只看见“预计无法收回”这个值，
            # 不知道它在 c4，于是只能硬数行号或选错列（006 的“预计无法收回”题）。
            vals = [f"c{c} {_cell_view(model, r, c)}"
                    for c in range(1, model.width) if model.text(r, c)]
            tail = " | ".join(vals)
            lines.append(f"  r{r} {label}｜{tail}")
    else:
        # 长表不再截断：行标签全部列出（不漏行），数值只展开候选列；
        # TabBridge 的错误分析里，“漏行/漏列”是子表方法最常见的错误，
        # 截断等于我们主动制造这一类错误。
        show = [c for c in hint[:6] if 0 < c < model.width]
        if not show:
            show = [c for c in range(1, min(model.width, 5))]
        lines.append(f"  （共 {data_rows} 行，行标签全列；数值只展开候选列 {show}，"
                     "其余列请直接指行号，值由代码去取）")
        for r in range(model.he + 1, len(model.rows)):
            label = _clip(model.row_label(r))
            vals = []
            if r - (model.he + 1) < 120:      # 极长表只给前 120 行的候选列数值
                vals = [f"c{c} {_cell_view(model, r, c)}" for c in show
                        if model.text(r, c)]
            tail = ("｜" + " | ".join(vals)) if vals else ""
            lines.append(f"  r{r} {label}{tail}")
        if data_rows > 120:
            lines.append(f"  （r{model.he + 121} 以后只列行标签，数值需按行号取）")
    return "\n".join(lines)


def _shortlist(model, q, k=8):
    """规则先算候选列：列名重合 + 列指纹 + 语义描述，取前 k 个。

    这一步不产生答案，只缩小模型要看的地方——把 3k token 的全表变成 300 token 的候选。
    """
    from .link import link_columns

    scores = {}
    try:
        for c, s, _name in link_columns(q, model.cols, top=5):
            scores[c] = max(scores.get(c, 0.0), float(s))
    except Exception:
        pass
    for c in range(model.width):
        s = max(scores.get(c, 0.0),
                1.3 * model.fingerprint_score(q, c),
                1.0 * model.sem_score(q, c))
        if s > 0:
            scores[c] = s
    ranked = sorted(scores.items(), key=lambda t: (-t[1], t[0]))[:k]
    return [c for c, s in ranked if s > 0]


def _hint_block(model, q):
    cand = _shortlist(model, q)
    if not cand or len(cand) >= model.width:
        return "", []
    names = " / ".join(f"c{c} {_clip(model.header_of(c)) or '(无列名)'}" for c in cand)
    return f"规则预筛的候选列（优先在这几列里选）：{names}\n", cand


def _int(v):
    """容忍 "r6" / "c6" / "第6行" 这类写法，只取数字。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    m = re.search(r"-?\d+", str(v or ""))
    return int(m.group()) if m else None


def _sub(op, **kw):
    d = {"op": op, "grounded": True}
    d.update(kw)
    return d


def _norm_text(t):
    return re.sub(r"\s+", "", str(t or "")).lower()


def _where_rows(model, ans):
    """按筛行条件取行号：where_col 列的文本含 where_value；不给列就按行标签。

    存在的原因：行多时让模型自己数行号经常数错（006 的“预计无法收回”在
    计提理由列、不是行标签，模型给了 sum 却只算了一行），模型只需指出
    “哪一列、什么值”，行号由代码找，值仍从原文取。
    """
    wv = str(ans.get("where_value") or "").strip()
    if not wv:
        return []
    wc = _int(ans.get("where_col"))
    key = _norm_text(wv)
    if not key:
        return []
    hits = []
    for r in range(model.he + 1, len(model.rows)):
        t = (model.text(r, wc) if wc is not None and 0 <= wc < model.width
             else model.row_label(r))
        if key in _norm_text(t):
            hits.append(r)
    return hits


def _is_label_cell(model, r, c, q):
    """选中的格子是不是题目字段名本身（标签格），而不是它对应的值。

    横向键值表（"Transport time 用车时间 | 2020年5月20日"）里，
    模型常把标签格当成答案；此时值在右邻，需要代码改指。
    """
    try:
        from .aliases import phrases
        ps = phrases(q or "")
    except Exception:
        return False
    if not ps:
        return False
    txt = _norm_text(model.text(r, c))
    if not txt:
        return False
    for p in ps:
        np = _norm_text(p)
        if np and (txt == np or txt.startswith(np) or txt.endswith(np)):
            return True
    return False


def _shift_to_value(model, row, col, q):
    """选中标签格时，沿本行向右找第一个非空格作为值。"""
    c2 = col + 1
    while c2 < model.width and not _norm_text(model.text(row, c2)):
        c2 += 1
    return c2 if c2 < model.width else col


def _seg_after_label(model, r, c):
    """一格里写成“标签:\\n\\n值”时（表单常见），只取冒号后的那一段。

    046.jpg 的 Car reason 格整格是 “Car reason(用车事由):\\n\\n公务出行”，
    取整格会把标签当答案。按段取则值仍是原文，可复核。
    """
    parts = [p.strip() for p in (model.text(r, c) or "").splitlines() if p.strip()]
    if len(parts) >= 2 and parts[0].rstrip().endswith((":", "：")):
        return 1
    return None


def _to_dec(model, q, af, family, ans):
    """把模型给的位置翻成 execute 能跑的算子；不合法返回 None。"""
    t = str(ans.get("type") or "").strip()
    if t not in TYPES or t == "none":
        return None
    row, col, row2 = _int(ans.get("row")), _int(ans.get("col")), _int(ans.get("row2"))
    rows = [_int(x) for x in (ans.get("rows") or []) if _int(x) is not None]
    cols = [_int(x) for x in (ans.get("cols") or []) if _int(x) is not None]
    periods = [p for p in (ans.get("periods") or []) if p in ("current", "prior")]
    section = str(ans.get("section") or "").strip()
    key = "min" if str(ans.get("key") or "").lower() == "min" else "max"

    def ok_r(r):
        return r is not None and 0 <= r < len(model.rows)

    def ok_c(c):
        return c is not None and 0 <= c < model.width

    subs = []
    ranked = False
    if t == "value":
        if not (ok_r(row) and ok_c(col)):
            hits = _where_rows(model, ans)
            if len(hits) != 1:
                return None
            row = hits[0]
        if not (ok_r(row) and ok_c(col)):
            return None
        if _is_label_cell(model, row, col, q):
            col = _shift_to_value(model, row, col, q)
        # “District 1 第一名学校”：列由模型给，行由代码按 分组值 + 排名 算，
        # 不让模型数行（排行榜里行号一多必错，critic 也看不出谁对）。
        try:
            from . import rankq
            rk = rankq.solve(model, q, col)
        except Exception:
            rk = None
        if rk:
            row, ranked = rk["row"], True
        seg = _int(ans.get("seg")) if os.environ.get("SEG", "1") == "1" else None
        if seg is not None:
            try:
                n_seg = len(model.grid.segs(model.occ, row, col + model.c0))
            except Exception:
                n_seg = 0
            if not (0 <= seg < n_seg):
                seg = None          # 越界段号按整格处理，别让一个坏段号废掉整题
        subs.append(_sub("cell", row=row, col=col, seg=seg, periods=periods))
    elif t == "sum":
        rows = [r for r in rows if ok_r(r)]
        if not rows:
            rows = _where_rows(model, ans)
        if not rows or not ok_c(col):
            return None
        subs.append(_sub("sum", rows=rows, col=col, periods=periods))
    elif t == "diff":
        if not (ok_r(row) and ok_r(row2)):
            hits = _where_rows(model, ans)
            if len(hits) >= 2:
                row, row2 = hits[0], hits[1]
        if not (ok_r(row) and ok_r(row2)):
            return None
        subs.append(_sub("diff", a={"row": row}, b={"row": row2},
                         col=col if ok_c(col) else None))
    elif t == "count":
        where = None
        wc, wv = _int(ans.get("where_col")), str(ans.get("where_value") or "").strip()
        if ok_c(wc) and wv:
            where = {"col": wc, "value": wv}
        subs.append(_sub("count", title=section, where=where))
    elif t == "list":
        if section:
            subs.append(_sub("describe", title=section))
        else:
            rows = [r for r in rows if ok_r(r)]
            if not rows:
                return None
            # 模型常把多个目标给成 rows 与 cols 两条平行数组（它按“第 i 个格”看），
            # 只要成对合法就按格逐个取；只给单列时沿用一列多行。
            if cols:
                items = []
                for i, r in enumerate(rows):
                    c = cols[i] if i < len(cols) else cols[-1]
                    if ok_c(c):
                        items.append({"row": r, "col": c, "seg": _seg_after_label(model, r, c),
                                      "label": model.row_label(r)})
                if not items:
                    return None
                subs.append(_sub("cells", items=items))
            elif ok_c(col):
                subs.append(_sub("cells", items=[{"row": r, "col": col,
                                                  "label": model.row_label(r)} for r in rows]))
            else:
                return None
    elif t == "argmax":
        if not ok_c(col):
            return None
        subs.append(_sub("argmax", col=col, key=key))
    elif t == "describe":
        if not section:
            return None
        subs.append(_sub("describe", title=section))
    elif t == "boolean":
        if not ok_r(row):
            return None
        subs.append(_sub("boolean", row=row, col=col if ok_c(col) else None, question=q))
    elif t == "period_values":
        if not ok_r(row):
            return None
        if len(periods) >= 2:
            subs.append(_sub("period_values", row=row, periods=periods))
        elif len(cols) >= 2:
            # 期别概念没对上，但模型给了同一行的两列：按两格取，语义仍是“多期”
            items = [{"row": row, "col": c, "label": model.row_label(row)}
                     for c in cols[:4] if ok_c(c)]
            if len(items) < 2:
                return None
            subs.append(_sub("cells", items=items))
        else:
            return None

    if not subs:
        return None
    return {"type": "rank_pick" if ranked else t, "subs": subs, "notes": [],
            "periods": periods,
            "rows": [row] if row is not None else [], "cols": [col] if col is not None else []}


def _apply(model, item, ans):
    """模型回答 → (dec, outs)；任一子问题执行失败就返回 None。"""
    q = (item.get("question") or "").strip()
    dec = _to_dec(model, q, item.get("af") or "", item.get("family") or "", ans)
    if not dec:
        return None
    # 只拦“明确说没把握”的计划；模型没写 confidence 不等于没把握，
    # 交给后面的 execute + verify 判（值不在原文、格式不符照样会被拦下）。
    raw_conf = ans.get("confidence")
    if raw_conf is not None:
        try:
            if float(raw_conf) < 0.3:
                return None
        except (TypeError, ValueError):
            pass
    outs = []
    af = item.get("af") or ""
    for s in dec["subs"]:
        try:
            o = execute(s, model, q, af)
            o["value"], o["scaled"] = scale_value(o["value"], model, q)
            iss, cf = verify(model, o, item, s)
        except ExecError:
            return None
        outs.append({"sub": s, "out": o, "issues": iss, "conf": cf})
    if any(o["out"] is None for o in outs):
        return None
    _learn(item, model, dec)
    return dec, outs


def _learn(item, model, dec):
    """定位成功后把“问句里的说法 → 列名”记进别名词典（只记引号内的字段名）。"""
    cols = [c for c in (dec.get("cols") or []) if c]
    if not cols:
        return
    try:
        from . import aliases
    except Exception:
        return
    head = model.header_of(cols[0])
    if not head:
        return
    for p in aliases.phrases(item.get("question") or ""):
        aliases.learn(p, head)


def _grid_fp(model):
    """网格指纹：同一道题在不同网格上的计划不能混用（重识别后坐标会错位）。"""
    h = hashlib.sha1()
    h.update(f"{model.width}|{model.he}|{len(model.rows)//5}".encode())
    for r in range(0, min(len(model.rows), model.he + 2)):
        h.update("|".join(model.text(r, c) for c in range(model.width)).encode("utf-8"))
    return h.hexdigest()[:8]


def _key(item, model=None):
    k = re.sub(r"[^0-9A-Za-z_-]", "_", str(item.get("id")))
    if os.environ.get("SEG", "1") == "1":
        k += ".seg"          # 段视图的缓存独立，不污染整格视图
    # 定位链代码一改，旧计划就可能是旧语义的产物（比如 sum 还不支持 where 时
    # 模型只能硬数行号），必须重问；否则改进会被旧缓存锁死。
    k += "." + SIG
    return f"{k}.{_grid_fp(model)}" if model is not None else k


def _cache_get(item, model=None):
    fp = os.path.join(CACHE, _key(item, model) + ".json")
    if not os.path.exists(fp):
        return None
    try:
        with open(fp, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _none_path(item, model=None):
    return os.path.join(CACHE, _key(item, model) + ".none")


def _mark_none(item, model=None):
    """批里明确没给出计划 → 落标记，单题重试时不再重复调用模型（省钱）。

    标记里带代码指纹：定位链改动后旧标记自动作废，题目会重新获得一次机会。
    """
    os.makedirs(CACHE, exist_ok=True)
    with open(_none_path(item, model), "w", encoding="utf-8") as f:
        json.dump({"sig": SIG}, f)


def _none_marked(item, model=None):
    fp = _none_path(item, model)
    if not os.path.exists(fp):
        return False
    try:
        with open(fp, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = None
    if isinstance(d, dict) and d.get("sig") == SIG:
        return True
    try:
        os.remove(fp)          # 旧版本的失败标记：作废，让它重试
    except OSError:
        pass
    return False


def _cache_put(item, ans, model=None):
    os.makedirs(CACHE, exist_ok=True)
    with open(os.path.join(CACHE, _key(item, model) + ".json"), "w", encoding="utf-8") as f:
        json.dump(ans, f, ensure_ascii=False, indent=1)
    if os.path.exists(_none_path(item, model)):
        os.remove(_none_path(item, model))


def _usable(item, model):
    q = (item.get("question") or "").strip()
    return bool(q) and model.width >= 2


def solve(item, model):
    """单题：返回 (dec, outs) 或 None。缓存优先，不再重复调用模型。"""
    if not _usable(item, model):
        return None
    ans = _cache_get(item, model)
    if ans is None:
        if _none_marked(item, model) or not providers.available():
            return None
        q = (item.get("question") or "").strip()
        hint_txt, _cand = _hint_block(model, q)
        prompt = PROMPT.format(q=q[:300], af=item.get("af") or "string",
                               family=item.get("family") or "",
                               fields=_FIELDS, rules=_RULES, hi=hint_txt,
                               card=_card(model, _cand))
        r = providers.text_call(prompt, model="qwen-plus", max_tokens=400)
        if not r.get("ok"):
            return None
        ans = _parse(r["text"])
        if not ans:
            return None
        _cache_put(item, ans, model)
    return _apply(model, item, ans)


def solve_batch(items, model):
    """同表多题一次调用：{id: (dec, outs) | None}。

    卡片只发一次，题目打成一列；缓存逐题落盘，后续单题调用直接复用。
    """
    out = {}
    todo = []
    for it in items:
        if not _usable(it, model):
            out[str(it.get("id"))] = None
            continue
        ans = _cache_get(it, model)
        if ans is not None:
            out[str(it.get("id"))] = _apply(model, it, ans)
        else:
            todo.append(it)

    if not todo or not providers.available():
        for it in todo:
            out[str(it.get("id"))] = None
        return out

    # 卡片里的候选列取本批所有问句候选的并集，一张卡照顾多题
    cand = []
    for it in todo:
        for c in _shortlist(model, it.get("question") or ""):
            if c not in cand:
                cand.append(c)
    cand = cand[:10]

    for i in range(0, len(todo), BATCH):
        chunk = todo[i:i + BATCH]
        qs = "\n".join(
            f'- id={it.get("id")}｜问题：{(it.get("question") or "")[:200]}'
            f'｜答案形态：{it.get("af") or "string"}｜题型：{it.get("family") or ""}'
            for it in chunk)
        hint = ""
        if cand and len(cand) < model.width:
            names = " / ".join(f"c{c} {_clip(model.header_of(c)) or '(无列名)'}" for c in cand)
            hint = f"规则预筛的候选列（优先在这几列里选）：{names}\n"
        prompt = PROMPT_BATCH.format(n=len(chunk), fields=_FIELDS, rules=_RULES,
                                     hi=hint, qs=qs, card=_card(model, cand))
        r = providers.text_call(prompt, model="qwen-plus", timeout=180,
                                max_tokens=BATCH_TOK * len(chunk) + 120)
        data = _parse(r["text"]) if r.get("ok") else None
        answers = (data or {}).get("answers") or []
        by_id = {}
        for k, a in enumerate(answers):
            if not isinstance(a, dict):
                continue
            aid = str(a.get("id") or "").strip()
            if aid:
                by_id[aid] = a
            elif k < len(chunk):
                by_id[str(chunk[k].get("id"))] = a
        for it in chunk:
            a = by_id.get(str(it.get("id")))
            if not a:
                # 同一次请求里其他题有回答、这道没有（或整批格式失败）：
                # 一律落标记，不再逐题重发整表——重发正是之前慢和贵的原因
                _mark_none(it, model)
                out[str(it.get("id"))] = None
                continue
            a.pop("id", None)
            _cache_put(it, a, model)
            out[str(it.get("id"))] = _apply(model, it, a)
    return out
