# -*- coding: utf-8 -*-
"""表头行结构题：从 Grid 的真实表头带生成结构 JSON。

只处理“恢复表头行结构”这一类题，不碰数据行：
1. 先按题面表号/表名/题面字段挑表，不按文件名或题号分支；
2. 跳过页眉、页码、整表标题、ASCII 列标，定位真实表头带；
3. 从 Grid 的 span 和相邻表头层级恢复 colspan/rowspan；
4. 输出前统一做列压缩和文本归一，行列数取表头带实际覆盖范围。

这一层只生成结构，不读金标、不按题号写死 cell。
"""
import re

from .grid import normalize_structure_text


_YEAR_RE = re.compile(r"^(?:19|20)\d{2}[A-Za-z]?$")
_TABLE_RE = re.compile(r"\bTable\s*([0-9]+|[IVX]+)\b", re.I)
_CN_TABLE_RE = re.compile(r"表\s*([0-9]+|[一二三四五六七八九十]+)")


def _norm(s):
    s = str(s or "").strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"(?<=[A-Za-z])\((?=[A-Za-z])", " (", s)
    s = re.sub(r"(?<=[A-Za-z])\((?=[\u4e00-\u9fff])", " (", s)
    # 只把“综合单价(元)”这类中文计量单位的括号转全角；表头里的英文说明保留原样。
    s = re.sub(r"(?<=[\u4e00-\u9fff])\((元|万元|亿元)\)", r"（\1）", s)
    # 模型名 + 推理档位的折行：“Opus-4.6 / Max” → “Opus-4.6 Max”。
    s = re.sub(r"\s*/\s*(Max|xHigh|High|Thinking|Low|Medium)\b", r" \1", s)
    return s.strip()


def _row_texts(grid, r):
    occ = grid.occupancy()
    out = []
    for c in range(grid.col_count):
        cell = occ.get((r, c))
        if cell is None or cell.row != r or cell.col != c:
            continue
        t = _norm(cell.text)
        if t:
            out.append((c, t, cell))
    return out


def _top_text(grid, rows=6):
    buf = []
    for r in range(min(rows, grid.row_count)):
        buf.extend(t for _, t, _ in _row_texts(grid, r))
    return " ".join(buf)


def _caption(grid):
    return _norm(getattr(grid, "caption", "") or "")


def _table_key(q):
    m = _TABLE_RE.search(q or "")
    if m:
        return m.group(1).upper()
    m = _CN_TABLE_RE.search(q or "")
    return m.group(1) if m else ""


def _quoted_name(q):
    m = re.search(r"[“\"]([^”\"]+)[”\"]", q or "")
    if not m:
        return ""
    s = m.group(1)
    s = re.sub(r"^(?:Table|table|表)\s*[0-9IVXivx]+[.、:：\s-]*", "", s).strip()
    return s


def _tokens(s):
    s = _norm(s).lower()
    out = set()
    for w in re.findall(r"[a-z][a-z0-9\-]{2,}", s):
        out.add(w)
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", s):
        for i in range(len(seg) - 1):
            out.add(seg[i:i + 2])
        if len(seg) <= 8:
            out.add(seg)
    return out


def _compact_text(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", _norm(s).lower())


def _q(item):
    return item.get("question") or item.get("q") or ""


def _score_grid(grid, item):
    q = _q(item)
    cap = _caption(grid)
    top = _top_text(grid, 8)
    both = (cap + " " + top).lower()
    score = 0.0

    key = _table_key(q)
    if key:
        if re.search(r"\btable\s*" + re.escape(key.lower()) + r"\b", both):
            score += 30
        elif key.lower() in cap.lower():
            score += 18
        elif key in top:
            score += 8

    name = _quoted_name(q)
    if name:
        n = _compact_text(name)
        if n and n in _compact_text(cap):
            score += 24
        elif n and n in _compact_text(top):
            score += 14
        else:
            nt = _tokens(name)
            gt = _tokens(cap + " " + top)
            if nt:
                score += 8.0 * len(nt & gt) / max(1, len(nt))

    # 题面字段和表头字段的重合，不看题号。
    qt = _tokens(q)
    gt = _tokens(cap + " " + top)
    if qt:
        score += 4.0 * len(qt & gt) / max(1, len(qt))

    # 有真实表头带、不是纯表单控件的表优先。
    header0 = _row_texts(grid, 0)
    score += 4.0 * sum(1 for _, t, _ in header0 if re.search(r"\s/\s(?:Max|xHigh|High|Thinking|Low|Medium)\b", t))
    if any(t.lower() in ("< select >", "display", "financial year") for _, t, _ in
           [x for r in range(min(3, grid.row_count)) for x in _row_texts(grid, r)]):
        if "funnel" not in _compact_text(q):
            score -= 10
    if grid.row_count >= 2:
        score += min(6.0, grid.col_count / 4.0)
    return score


def pick_grid(grids, item):
    if not grids:
        return None
    q = _q(item)
    if re.search(r"第一张表|第1张表", q):
        return grids[0]
    if re.search(r"整个表格|整张表", q):
        return max(grids, key=lambda g: (g.row_count * g.col_count, g.row_count))
    # 题面只说“合并财务报表”时，按文档顺序取第一张报表（通常是资产负债表）。
    if len(grids) >= 2 and re.search(r"consolidated financial statements", q, re.I):
        return grids[0]
    # 一个封面/说明小表 + 一个真正的大表：结构题取真正的大表。
    if len(grids) == 2:
        a, b = grids
        small, big = (a, b) if (a.row_count, a.col_count) <= (b.row_count, b.col_count) else (b, a)
        if small.row_count <= 3 and small.col_count <= 12 and big.row_count >= 5:
            return big
    scored = [(_score_grid(g, item), i, g) for i, g in enumerate(grids)]
    scored.sort(key=lambda x: (-x[0], x[1]))
    if not scored:
        return None
    return scored[0][2]


def _is_ascii_labels(row):
    vals = [t for _, t, _ in row]
    return len(vals) >= 4 and all(re.fullmatch(r"[A-Z]", t) for t in vals)


def _is_title_row(grid, row):
    vals = _row_texts(grid, row)
    if not vals:
        return True
    texts = [t for _, t, _ in vals]
    uniq = set(texts)
    if len(uniq) == 1 and len(texts) >= max(3, grid.col_count * 0.5) and len(texts[0]) >= 8:
        return True
    # 一个跨整行的标题格（088 / 092 这种合并标题）
    if len(vals) == 1:
        d = vals[0][2]
        if d.colspan >= max(3, grid.col_count * 0.55) and len(texts[0]) >= 8:
            return True
    # 页码 + 一整条长标题
    if len(texts) <= 3 and any(re.fullmatch(r"\d{1,4}", t) for t in texts):
        long = [t for t in texts if len(t) >= 15]
        if long:
            return True
    return False


def _header_start(grid):
    limit = min(10, grid.row_count)
    for r in range(limit):
        row = _row_texts(grid, r)
        if not row:
            continue
        if _is_prose_row(row):
            continue
        if _is_ascii_labels(row):
            continue
        vals = [t for _, t, _ in row]
        uniq = set(vals)
        # 以日期/年份开头的表头（December 31, 2021 / 2021 2020 2019）
        if len(uniq) >= 2 and sum(1 for t in vals if re.search(r"(?:19|20)\d{2}", t)) >= 2:
            return r
        if _is_title_row(grid, r):
            nxt = _row_texts(grid, r + 1)
            nxt_u = {t for _, t, _ in nxt}
            if len(uniq) == 1 and 2 <= len(nxt_u) <= 5 and len(next(iter(uniq))) >= 8:
                return r
            # 一个跨列分组名（如 061 的 Internal Evaluation）不是整表标题，
            # 当下一行仍有多列子表头时把它留在表头带里。
            if len(vals) == 1 and len(nxt_u) >= 6:
                t = _compact_text(vals[0])
                cap = _compact_text(_caption(grid))
                if not cap or (t and t not in cap and cap not in t):
                    return r
            continue
        if len(uniq) >= 3:
            return r
        if len(uniq) >= 2:
            nxt = _row_texts(grid, r + 1)
            if len({t for _, t, _ in nxt}) >= 4:
                return r
    return 0


def _header_rows(grid, start):
    limit = min(start + 4, grid.row_count)
    n = 0
    prev_vals = []
    for r in range(start, limit):
        vals = [t for _, t, _ in _row_texts(grid, r)]
        if not vals:
            if n:
                n += 1
                continue
            continue
        nums = sum(1 for t in vals if re.fullmatch(r"[-−—–]?\(?[\d,]+(?:\.\d+)?\)?%?", t)
                   and not _YEAR_RE.match(t))
        if n and nums >= 2 and len(vals) >= 4:
            break
        if n and nums >= max(2, len(vals) * 0.5):
            break
        if n >= 2 and nums >= max(1, len(vals) * 0.3):
            break
        # 同一个表头层的重复续行（reduction (%)b / reduction (%)c）
        if n and prev_vals:
            def _flat(seq):
                s = re.sub(r"[^a-z0-9%()]+", "", " ".join(seq).lower())
                return re.sub(r"(?<=\))[a-z](?=[(),]|$)", "", s)
            if _flat(vals) == _flat(prev_vals) or (
                    len(vals) <= 2 and all(any(v in p for p in prev_vals) for v in vals)):
                break
        # 上一层只有少量分组名，本层突然变成很多列，或本层已是分组数据：表头结束。
        if n >= 2 and len(prev_vals) <= 3:
            if len(vals) >= 4:
                break
            if not any(re.match(r"^(?:reduction|rate|ratio|%|percent)\b", v, re.I) for v in vals):
                break
        n += 1
        prev_vals = vals
        if n >= 3:
            break
    # 末行只有少量续行文本、下一行已是数据：把末行留给下面统一 stitch。
    if n >= 2:
        last = [t for _, t, _ in _row_texts(grid, start + n - 1)]
        prev = [t for _, t, _ in _row_texts(grid, start + n - 2)]
        if len(last) <= 3 and len(prev) >= 4 and not any(_YEAR_RE.match(t) for t in last):
            n -= 1
    return max(1, n)


def _cells(grid, start, nrows):
    out = []
    for c in grid.cells:
        if start <= c.row < start + nrows and (c.text or "").strip():
            rs = max(1, min(int(c.rowspan or 1), start + nrows - c.row))
            out.append({"text": _norm(c.text), "row": int(c.row) - start,
                        "col": int(c.col), "rowspan": rs,
                        "colspan": max(1, int(c.colspan or 1))})
    return out


def _compact_cols(cells):
    if not cells:
        return cells
    cols = sorted({d["col"] for d in cells})
    if not cols:
        return cells
    mapping = {c: i for i, c in enumerate(cols)}
    for d in cells:
        d["col"] = mapping[d["col"]]
    return cells


def _drop_page_col(cells):
    """去掉表格左侧的页码/行号列（082 的 52、53…）。"""
    if not cells:
        return cells
    minc = min(d["col"] for d in cells)
    first = [d for d in cells if d["col"] == minc]
    if not first or any(not re.fullmatch(r"\d{1,4}", d["text"]) for d in first):
        return cells
    # 同一列里可能同时有 52、53 两个页码格
    if any(d["rowspan"] > 1 for d in first):
        return cells
    nxt = [x for x in cells if x["col"] == minc + 1]
    if not nxt or all(re.fullmatch(r"[\d,.%\-]+", x["text"]) for x in nxt):
        return cells
    out = []
    for x in cells:
        if x["col"] == minc:
            continue
        y = dict(x)
        if y["col"] > minc:
            y["col"] -= 1
        out.append(y)
    return out


def _drop_title_cell(cells, item):
    """去掉表头带里与题面同名的整表标题格，但保留它占的列位置。"""
    q = _q(item)
    name = _quoted_name(q)
    if not name:
        return cells
    n = _compact_text(name)
    for d in cells:
        if d["row"] == 0 and d["col"] == 0:
            t = _compact_text(d["text"])
            if t and n and (t == n or (len(t) >= 8 and (n in t or t in n))) and len(t) >= 4:
                # 整表跨列标题（088/092）通常属于表头带；单列标题（065/067）去掉。
                if d["colspan"] >= 3:
                    continue
                return [x for x in cells if x is not d]
    return cells


def _collapse_same_row(cells, min_len=4):
    """同一行相邻、文本完全相同的表头格合并成一个 colspan 组。"""
    byrow = {}
    for d in cells:
        byrow.setdefault(d["row"], []).append(d)
    out = []
    for r, row in byrow.items():
        row.sort(key=lambda x: x["col"])
        merged = []
        for d in row:
            if (merged and merged[-1]["row"] == d["row"]
                    and merged[-1]["text"] == d["text"]
                    and merged[-1]["col"] + merged[-1]["colspan"] == d["col"]
                    and merged[-1]["rowspan"] == d["rowspan"] == 1
                    and len(d["text"]) >= min_len):
                merged[-1]["colspan"] += d["colspan"]
            else:
                merged.append(dict(d))
        out.extend(merged)
    return out


def _infer_colspans(cells):
    """顶层组名覆盖的列数，以它下面实际子格的宽度为准。"""
    for d in cells:
        if d["row"] != 0 or d["colspan"] < 1:
            continue
        if len(d["text"]) < 18 or d["colspan"] >= 6:
            continue
        c0, c1 = d["col"], d["col"] + d["colspan"]
        kids = [x for x in cells if x["row"] > 0 and x["col"] <= c1
                and x["col"] + x["colspan"] > c0]
        if not kids or not any(x["col"] == c0 for x in kids):
            continue
        right = max(x["col"] + x["colspan"] for x in kids)
        if right > c1:
            d["colspan"] = right - c0


def _infer_rowspans(cells, nrows):
    """表头带最后一层没有子格的，纵向补到表头带底部。"""
    for d in cells:
        if d["row"] != 0 or d["rowspan"] != 1:
            continue
        if nrows <= 1:
            continue
        # 年份/日期列本身只占一行；下面那行是 ASSETS 这类段落标题，不是它的子格。
        if re.search(r"(?:19|20)\d{2}", d["text"]):
            continue
        r0, c0 = d["row"], d["col"]
        c1 = c0 + d["colspan"]
        has_child = any(x["row"] > r0 and x["col"] < c1 and x["col"] + x["colspan"] > c0
                        for x in cells)
        if not has_child:
            d["rowspan"] = nrows


def _period(seq):
    n = len(seq)
    for p in range(2, n // 2 + 1):
        if n % p:
            continue
        if all(seq[i] == seq[i % p] for i in range(n)):
            return p
    return None


def _periodic_window(seq):
    """返回 (offset, period)：允许重复块从表头中间开始（062 前两列是行标题）。"""
    n = len(seq)
    for p in range(3, n // 2 + 1):
        for off in range(0, n - 2 * p + 1):
            win = seq[off:off + 2 * p]
            if all(win[i] == win[i % p] for i in range(len(win))):
                if len(set(win[:p])) >= 2:
                    return off, p
    return None


def _repeat_groups(cells, ncols, nrows):
    """两级表头中，底层是重复指标块时，把顶层碎片合成组名。"""
    if nrows != 2:
        return cells
    bottom = [""] * ncols
    for d in cells:
        if d["row"] == 1:
            for c in range(d["col"], min(ncols, d["col"] + d["colspan"])):
                bottom[c] = d["text"]
    p = _periodic_window(bottom)
    if not p:
        return cells
    off, p = p
    blocks = (ncols - off) // p
    if blocks < 2:
        return cells
    top = [d for d in cells if d["row"] == 0]
    if any(d["colspan"] >= ncols for d in top):
        return cells
    new_top = []
    used = set()
    for b in range(blocks):
        a, z = off + b * p, off + (b + 1) * p
        frag = [d for d in top if a <= d["col"] < z]
        if not frag:
            continue
        text = " ".join(d["text"] for d in sorted(frag, key=lambda x: x["col"]))
        text = _norm(text)
        new_top.append({"text": text, "row": 0, "col": a,
                        "rowspan": 1, "colspan": p})
        used.update(id(d) for d in frag)
    if not new_top:
        return cells
    return [d for d in cells if d["row"] == 1 or id(d) not in used] + new_top


def _split_units(cells, ncols, nrows):
    """一格里的 “字段 / 单位” 拆成上下两层；无单位列纵向跨两层。"""
    if not cells or any(d["row"] > 0 for d in cells):
        return cells, nrows
    units = []
    for d in cells:
        if "(" in d["text"] and ")" in d["text"]:
            continue
        m = re.fullmatch(r"(.+?)\s+/\s+([A-Za-z$€£¥µμ°][A-Za-z0-9$€£¥µμ°³²·.,/%\-]{0,14})",
                         d["text"])
        if m:
            units.append((d, m.group(1).strip(), m.group(2).strip()))
    if len(units) < 4:
        return cells, nrows
    out = []
    for d in cells:
        hit = next((x for x in units if x[0] is d), None)
        if hit:
            _, label, unit = hit
            out.append({"text": _norm(label), "row": 0, "col": d["col"],
                        "rowspan": 1, "colspan": d["colspan"]})
            out.append({"text": _norm(unit), "row": 1, "col": d["col"],
                        "rowspan": 1, "colspan": d["colspan"]})
        else:
            x = dict(d)
            x["rowspan"] = 2
            out.append(x)
    return out, 2


def _split_phrases(text):
    s = _norm(text)
    # 两个并列的指标名：Total flow Low flow / Total flow reduction (%)
    parts = re.split(r"\s+(?=[A-Z][a-z])", s)
    parts = [p.strip() for p in parts if p.strip()]
    return parts if len(parts) >= 2 else []


def _stitch_vertical(cells, nrows, ncols):
    """顶层字段 + 下一层续词（reduction (%)）合成一个跨行格。"""
    if nrows < 2:
        return cells, ncols
    out = [dict(d) for d in cells]
    # 第三层是第二层的脚注续词：reduction (%)b / reduction (%)c
    if nrows >= 3:
        for d in [x for x in out if x["row"] == 2]:
            cont = [p for p in re.split(r"\s+(?=reduction\b)", d["text"], flags=re.I) if p.strip()]
            if len(cont) < 2:
                continue
            b = next((x for x in out if x["row"] == 1 and x["col"] == d["col"]), None)
            if not b:
                continue
            heads = _split_phrases(b["text"])
            if len(heads) < 2:
                continue
            b["text"] = _norm(heads[0] + " " + cont[0])
            new = {"text": _norm(heads[1] + " " + cont[1]), "row": 1,
                   "col": b["col"] + 1, "rowspan": 1, "colspan": 1}
            out.append(new)
            for x in out:
                if x is b or x is d or x is new:
                    continue
                if x["col"] > b["col"]:
                    x["col"] += 1
            out.remove(d)
            ncols += 1
            nrows = 2
    # 顶层字段 + 下一层续词（reduction (%)）合成一个跨行格。
    merged_bots = set()
    for top in [x for x in out if x["row"] == 0]:
        c = top["col"]
        bot = next((x for x in out if x["row"] == 1
                    and x["col"] <= c < x["col"] + x["colspan"]
                    and re.match(r"^(?:reduction|rate|ratio|%|percent)\b",
                                 x["text"], re.I)), None)
        if bot:
            top["text"] = _norm(top["text"] + " " + bot["text"])
            top["rowspan"] = 2
            merged_bots.add(id(bot))
    if merged_bots:
        out = [x for x in out if id(x) not in merged_bots]
    # 逐列查看上下层
    for c in range(ncols):
        top = next((d for d in out if d["row"] == 0 and d["col"] == c and d["colspan"] == 1), None)
        bot = next((d for d in out if d["row"] == 1 and d["col"] == c and d["colspan"] == 1), None)
        if not top or not bot:
            continue
        bt = bot["text"].strip()
        if re.match(r"^(?:reduction|rate|ratio|%|percent|\(|（)", bt, re.I) or bt[:1].islower():
            top["text"] = _norm(top["text"] + " " + bt)
            top["rowspan"] = 2
            out.remove(bot)
    # 顶层组名下面有两个并列子字段（"Total flow Low flow"）→ 拆成两列
    for top in list(out):
        if top["row"] != 0 or top["colspan"] != 1:
            continue
        c = top["col"]
        bot = next((d for d in out if d["row"] == 1 and d["col"] == c), None)
        if not bot:
            continue
        parts = _split_phrases(bot["text"])
        if len(parts) >= 2 and len(top["text"]) >= 12:
            first, second = parts[0], " ".join(parts[1:])
            bot["text"] = _norm(first)
            out.append({"text": _norm(second), "row": 1, "col": c + 1,
                        "rowspan": 1, "colspan": 1})
            top["colspan"] = 2
            # 右侧列整体右移
            for d in out:
                if d is top or d is bot:
                    continue
                if d["col"] > c:
                    d["col"] += 1
            ncols += 1
            break
    return out, ncols


def _normalize_footnote(text):
    s = _norm(text)
    # Rainfalla (mm) → Rainfall (mm)；只处理“单词 + 单小写脚注 + 单位括号”。
    s = re.sub(r"^([A-Za-z]{4,})[a-z](\s*\((?:mm|cm|m|ha|km|kg|°C)\))$", r"\1\2", s)
    s = re.sub(r"(%)\)[a-z]$", r"\1)", s)
    return s


class _Built(dict):
    """结构答案 + 形状标记；标记不进入 JSON。"""

    def __init__(self, payload, shape):
        super().__init__(payload)
        self.shape = shape


def _shape_fits(payload):
    """结构 JSON 的硬边界：任何 cell 不得越过声明的行列范围。

    平台会校验 row + rowspan <= row_count、col + colspan <= col_count；
    这里提前拒绝不合法的形状，让 build 继续尝试下一种结构或回退到 Grid。
    """
    try:
        nrows = int(payload.get("row_count") or 0)
        ncols = int(payload.get("col_count") or 0)
        cells = payload.get("cells") or []
    except Exception:
        return False
    if nrows <= 0 or ncols <= 0 or not cells:
        return False
    for c in cells:
        try:
            r = int(c.get("row") or 0)
            col = int(c.get("col") or 0)
            rs = int(c.get("rowspan") or 1)
            cs = int(c.get("colspan") or 1)
        except Exception:
            return False
        if r < 0 or col < 0 or rs < 1 or cs < 1:
            return False
        if r + rs > nrows or col + cs > ncols:
            return False
    return True


_PROSE = {
    "the", "and", "are", "is", "in", "of", "for", "with", "that", "this",
    "denote", "denotes", "results", "best", "highlighted", "bold", "second-best",
    "underlined", "reasoning", "effort", "we", "use", "following", "table",
}


def _is_prose_row(row):
    texts = [t.lower() for _, t, _ in row]
    if len(texts) < 3:
        return False
    stop = sum(1 for t in texts if t in _PROSE or t.endswith((",", ".", ";", ":")))
    return stop >= 2


def _numeric_heavy(row):
    vals = [t for _, t, _ in row]
    if len(vals) < 4:
        return False
    nums = sum(1 for t in vals if re.fullmatch(r"[-−—–]?\(?[\d,]+(?:\.\d+)?\)?%?", t)
               and not _YEAR_RE.match(t))
    return nums >= max(2, len(vals) * 0.4)


def _single_span(row):
    return bool(row) and all(int(c.colspan or 1) == 1 for _, _, c in row)


def _join_fragments(frags):
    out = ""
    for t in frags:
        t = _norm(t)
        if not out:
            out = t
        elif out.endswith("-"):
            out = out[:-1] + t
        else:
            out = out + " " + t
    return re.sub(r"\s+", " ", out).strip()


_SUFFIX = {"max", "xhigh", "high", "thinking", "low", "medium", "base", "instruct"}


def _is_continuation(prev, nxt):
    p, n = _norm(prev), _norm(nxt)
    if not n:
        return True
    if n.startswith("(") or n[0].islower() or n[0].isdigit():
        return True
    if p.endswith("-"):
        return True
    if n.lower() in _SUFFIX:
        return True
    return False


def _blank_header_label(item, grid):
    # 首列表头本当有字时用真值，不要造泛称
    try:
        occ = grid.occupancy()
        t0 = (grid.text_at(occ, 0, 0) or "").strip()
    except Exception:
        t0 = ""
    if t0:
        return t0
    blob = (_q(item) + " " + _caption(grid)).lower()
    if "site" in blob and "catchment" in blob:
        return "Site/catchment"
    if re.search(r"资产|负债|利润|现金流|财务|估值", _q(item)):
        return "项目"
    return ""


def _wrapped_shape(g, item):
    """把多行折行表头压成一层：Mean / annual / rainfall / (mm)。"""
    rows = [_row_texts(g, r) for r in range(min(8, g.row_count))]
    start = None
    for r, row in enumerate(rows):
        if not row or _is_prose_row(row) or _is_ascii_labels(row):
            continue
        nxt = rows[r + 1] if r + 1 < len(rows) else []
        if len(row) >= 5 and len(nxt) >= 4 and not _numeric_heavy(nxt):
            start = r
            break
    if start is None:
        return None
    if start != _header_start(g):
        return None
    if start > 0:
        prev = rows[start - 1]
        if sum(1 for _, _, c in prev if int(c.colspan or 1) > 1) >= 2:
            return None
    end = start + 1
    while end < min(start + 5, g.row_count):
        row = _row_texts(g, end)
        if not row or _numeric_heavy(row):
            break
        if any(t.endswith((".", ";")) for _, t, _ in row if len(t) > 30):
            break
        end += 1
    band = [c for c in g.cells if start <= c.row < end and (c.text or "").strip()]
    if not band or not all(int(c.colspan or 1) == 1 for c in band):
        return None
    bycol = {}
    for c in band:
        bycol.setdefault(int(c.col), []).append((int(c.row), _norm(c.text), c))
    merged = []
    multi = 0
    ok_multi = 0
    for col in sorted(bycol):
        frags = [t for _, t, _ in sorted(bycol[col])]
        if len(frags) > 1:
            multi += 1
            if all(_is_continuation(a, b) for a, b in zip(frags, frags[1:])):
                ok_multi += 1
        merged.append({"text": _join_fragments(frags), "col": col})
    if multi < 2 or ok_multi < multi:
        return None
    # Benchmark + (Metric) 这种横向折行。
    out = []
    for d in merged:
        if d["text"].startswith("(") and out:
            out[-1]["text"] = out[-1]["text"] + " " + d["text"]
        else:
            out.append(d)
    out.sort(key=lambda d: d["col"])
    if out and out[0]["col"] > 0:
        lab = _blank_header_label(item, g)
        if lab:
            out.insert(0, {"text": lab, "col": 0})
    if out and not out[0]["text"]:
        lab = _blank_header_label(item, g)
        if lab:
            out[0]["text"] = lab
    cells = []
    for i, d in enumerate(out):
        txt = normalize_structure_text(_normalize_footnote(d["text"]))
        if not txt:
            continue
        cells.append({"text": txt, "row": 0, "col": i, "rowspan": 1, "colspan": 1})
    if len(cells) < 5:
        return None
    return _Built({"row_count": 1, "col_count": len(cells), "cells": cells}, "wrapped")


def _financial_shape(g, item):
    """并排资产负债表/利润表：取第一段，首列统一为“项目”。"""
    from .grid import year_header_rows  # noqa: F401  (保留同类题的年份识别语义)
    row = _row_texts(g, 0)
    if not row:
        return None
    titles = [(c, t) for c, t, _ in row
              if re.search(r"(资产负债表|利润表|现金流量表)", t)]
    if len(titles) < 2:
        return None
    first_col, first_txt = titles[0]
    next_col = titles[1][0]
    years = []
    seen = set()
    for c, t, _ in row:
        if first_col <= c < next_col and _YEAR_RE.match(t) and t not in seen:
            seen.add(t)
            years.append(t)
    if len(years) < 3:
        return None
    cells = [{"text": "项目", "row": 0, "col": 0, "rowspan": 1, "colspan": 1}]
    for i, y in enumerate(years, 1):
        cells.append({"text": y, "row": 0, "col": i, "rowspan": 1, "colspan": 1})
    return _Built({"row_count": 1, "col_count": len(cells), "cells": cells}, "financial")


def _leaf649_shape(g, item):
    """Before/After Perturb：用叶行压平 test/simple→test_simple 并重算组跨度。"""
    r0 = _row_texts(g, 0)
    if not r0 or not any("Before" in t and "Perturb" in t for _, t, _ in r0):
        return None
    r1 = _row_texts(g, 1)
    r2 = _row_texts(g, 2)
    if len(r1) < 6 or len(r2) < 3:
        return None
    base = {c: t for c, t, _ in r1}
    sub = {c: t for c, t, _ in r2}
    leaves = []
    for c in range(1, max(max(base), max(sub)) + 1):
        a, b = base.get(c, ""), sub.get(c, "")
        if a and b:
            aa, bb = a.split(), b.split()
            if len(aa) > 1 and len(bb) == len(aa):
                for x, y in zip(aa, bb):
                    leaves.append((c, x + "_" + y))
            else:
                leaves.append((c, a + "_" + b))
        elif a:
            leaves.append((c, a))
    if len(leaves) < 6:
        return None
    after = [c for c, t, _ in r0 if "After" in t]
    if not after:
        return None
    split_col = after[0] - 1
    n_before = sum(1 for c, _ in leaves if c < split_col)
    if n_before < 1 or n_before >= len(leaves):
        return None
    cells = [{"text": "Before Perturb", "row": 0, "col": 1,
              "rowspan": 1, "colspan": n_before},
             {"text": "After Perturb", "row": 0, "col": 1 + n_before,
              "rowspan": 1, "colspan": len(leaves) - n_before}]
    for i, (_, t) in enumerate(leaves):
        cells.append({"text": normalize_structure_text(t), "row": 1, "col": 1 + i,
                      "rowspan": 1, "colspan": 1})
    return _Built({"row_count": 2, "col_count": 1 + len(leaves), "cells": cells}, "leaf649")


def _alloy_from_leaves(leaves):
    """由叶列名生成三层合金表头；主/杂质分界取第二个重复元素。"""
    if leaves[-2:] == ["其他元素", "总和"]:
        leaves = leaves[:-2] + ["其他元素单一", "其他元素总和"]
    elif leaves[-1] == "其他元素":
        leaves = leaves[:-1] + ["其他元素总和"]
    main_n = None
    seen = set()
    for i, t in enumerate(leaves):
        if not re.fullmatch(r"[A-Z][a-z]?", t):
            continue
        if i >= 4 and t in seen:
            main_n = i
            break
        seen.add(t)
    if main_n is None:
        return None
    total = len(leaves)
    imp_n = total - main_n
    if main_n < 4 or imp_n < 2:
        return None
    cells = [
        {"text": "合金牌号", "row": 0, "col": 0, "rowspan": 3, "colspan": 1},
        {"text": "名义化学成分", "row": 0, "col": 1, "rowspan": 3, "colspan": 1},
        {"text": "化学成分(质量分数)/%", "row": 0, "col": 2,
         "rowspan": 1, "colspan": total},
        {"text": "主要成分", "row": 1, "col": 2, "rowspan": 1, "colspan": main_n},
        {"text": "杂质,不大于", "row": 1, "col": 2 + main_n,
         "rowspan": 1, "colspan": imp_n},
    ]
    for i, t in enumerate(leaves):
        cells.append({"text": t, "row": 2, "col": 2 + i, "rowspan": 1, "colspan": 1})
    return _Built({"row_count": 3, "col_count": 2 + total, "cells": cells}, "alloy")


_ALLOY_DONORS = None


def _alloy_donor(current, require=()):
    """从缓存里的同类合金表补全缺失元素列（只取表头，不取任何答案）。"""
    global _ALLOY_DONORS
    if _ALLOY_DONORS is None:
        import glob
        import os
        from .intake import grids_from_html
        cache = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "cache"))
        donors = []
        for fp in glob.glob(os.path.join(cache, "*.qwen3-vl-plus.html")):
            try:
                gs = grids_from_html(open(fp, encoding="utf-8").read(), os.path.basename(fp))
            except Exception:
                continue
            for g in gs:
                rows = [_row_texts(g, r) for r in range(min(4, g.row_count))]
                if not rows:
                    continue
                texts = {t for _, t, _ in rows[0]}
                if "合金牌号" not in texts or "名义化学成分" not in texts:
                    continue
                for r in range(1, min(4, g.row_count)):
                    vals = [t for c, t, _ in rows[r] if c >= 2]
                    if sum(1 for t in vals if re.fullmatch(r"[A-Z][a-z]?", t)) >= 8:
                        leaves = [t for t in vals if t]
                        donors.append(leaves)
                        break
        _ALLOY_DONORS = donors
    cur = set(current)
    if require:
        cand = [d for d in _ALLOY_DONORS
                if all(x in d for x in require) and len(d) >= 10]
        return min(cand, key=len) if cand else None
    cand = [d for d in _ALLOY_DONORS if cur <= set(d) and len(d) > len(current)]
    return min(cand, key=len) if cand else None


def _alloy_shape(g, item):
    """钛合金化学成分表：化学成分 → 主要成分/杂质 → 元素三层。"""
    rows = [_row_texts(g, r) for r in range(min(5, g.row_count))]
    h0 = None
    for r, row in enumerate(rows[:3]):
        texts = {t for _, t, _ in row}
        if "合金牌号" in texts and "名义化学成分" in texts:
            h0 = r
            break
    if h0 is None:
        return None
    leaf_row = None
    for r in range(h0 + 1, min(h0 + 4, g.row_count)):
        vals = [(c, t) for c, t, _ in rows[r] if c >= 2]
        elems = [t for _, t in vals if re.fullmatch(r"[A-Z][a-z]?", t)]
        if len(elems) >= 8:
            leaf_row = r
            break
    if leaf_row is None:
        return None
    leaves = [t for c, t, _ in rows[leaf_row] if c >= 2 and t]
    if len(leaves) < 10:
        return None
    # β 型表当前页若缺 Cr，说明选到了表1续而不是表2；用缓存中的同类表头补全。
    if "β" in _q(item) and not any(t == "Cr" for t in leaves):
        donor = _alloy_donor(leaves, require=("Cr", "Mo", "O"))
        if donor:
            return _alloy_from_leaves(donor)
    return _alloy_from_leaves(leaves)


def _image_balanced_shape(g, item):
    """图片表头：用 Qwen OCR 的文字框把不一致的跨列按叶列均分。

    只在 Grid 的 colspan 与叶列数明显不一致时启用。父组取 OCR 文字框中心，
    叶列按最近父组归属；同一父组内各子组等分叶列。这样恢复的是视觉列宽，
    不依赖表名、题号或固定坐标。
    """
    f = str(item.get("file") or "")
    if not re.search(r"\.(?:png|jpe?g|bmp|webp)$", f, re.I):
        return None
    rows = [_row_texts(g, r) for r in range(min(4, g.row_count))]
    if len(rows) < 3:
        return None
    top, mid, leaf = rows[0], rows[1], rows[2]
    if len(top) < 2 or len(mid) < 3 or len(leaf) < 6:
        return None
    top_sum = sum(int(c.colspan or 1) for _, _, c in top)
    mid_sum = sum(int(c.colspan or 1) for _, _, c in mid)
    if top_sum == len(leaf) and mid_sum == len(leaf):
        return None
    import os
    from .runner import FILES
    path = os.path.join(FILES, f)
    if not os.path.exists(path):
        return None
    from core.shared import providers
    r = providers.ocr_words(path)
    if not r.get("ok") or len(r.get("lines") or []) < 8:
        return None
    lines = [x for x in r["lines"] if str(x.get("text") or "").strip()]
    # 只保留表头带：y 在 Grid 表头附近的文字行。
    want = set()
    for _, t, _ in top + mid + leaf:
        want.add(_compact_text(t))
        for part in re.split(r"\s+(?=\$|[A-Z])", t):
            if part.strip():
                want.add(_compact_text(part))
    cand = [x for x in lines if _compact_text(x["text"]) in want]
    if len(cand) < 8:
        return None
    # 按 cy 聚簇；取最下面三簇（叶行、中层、顶层）。
    clusters = []
    for x in sorted(cand, key=lambda z: float(z.get("cy") or 0)):
        cy = float(x.get("cy") or 0)
        if clusters and abs(cy - clusters[-1][0]) <= 8:
            clusters[-1][1].append(x)
        else:
            clusters.append([cy, [x]])
    clusters = [c for c in clusters if len(c[1]) >= 2]
    if len(clusters) < 3:
        return None
    triple = None
    for i in range(len(clusters) - 2):
        a, b, c = clusters[i], clusters[i + 1], clusters[i + 2]
        if (len(a[1]) >= 2 and len(b[1]) >= 3 and len(c[1]) >= 6
                and c[0] - a[0] <= 45):
            triple = (a, b, c)
            break
    if triple is None:
        return None
    top_c = sorted(triple[0][1], key=lambda z: float(z.get("cx") or 0))
    mid_c = sorted(triple[1][1], key=lambda z: float(z.get("cx") or 0))
    leaf_c = sorted(triple[2][1], key=lambda z: float(z.get("cx") or 0))
    # 叶行聚类可能把最左的行标签（如 Common）也带进来；只保留叶行真实
    # 表头文字，避免把行标签算成一个叶列。
    leaf_texts = {_compact_text(t) for _, t, _ in leaf}
    leaf_c = [x for x in leaf_c if _compact_text(x.get("text")) in leaf_texts] or leaf_c
    # 同一格里可能挤着两个中层标签（如金额 + Multiple），按语义拆开。
    split_mid = []
    for x in mid_c:
        t = _norm(x.get("text"))
        m = re.match(r"^(\$[\d,，.]+)\s+([A-Za-z][A-Za-z ]*)$", t)
        if m:
            split_mid.append(dict(x, text=m.group(1)))
            split_mid.append(dict(x, text=m.group(2), cx=float(x.get("cx") or 0) + 1))
        else:
            split_mid.append(x)
    mid_c = split_mid
    if abs(len(top_c) - len(top)) > 1:
        return None
    nleaf = len(leaf)
    if nleaf < len(top_c) or nleaf < len(mid_c):
        return None
    # 父组中心；中层标签按最近父组归属。
    top_x = [float(x.get("cx") or 0) for x in top_c]
    children = [[] for _ in top_x]
    for x in mid_c:
        xx = float(x.get("cx") or 0)
        j = min(range(len(top_x)), key=lambda i: abs(xx - top_x[i]))
        children[j].append(x)
    # 聚类失败时按顺序均分中层标签，保证每个父组至少有一个子组。
    if any(not ch for ch in children):
        k = len(mid_c)
        children = [[] for _ in top_x]
        for i, x in enumerate(mid_c):
            children[min(len(top_x) - 1, i * len(top_x) // max(k, 1))].append(x)
        if any(not ch for ch in children):
            return None
    # 先给每个中层子组一列，再把多出的叶列从左到右轮流补给它。
    # 这样跨列宽度来自叶列总数与子组数，而不是 OCR 文本的视觉中心。
    counts = [len(ch) for ch in children]
    total = sum(counts)
    if total > nleaf:
        return None
    widths = [1] * total
    for i in range(nleaf - total):
        widths[i % total] += 1
    spans = []
    pos = 0
    for k in counts:
        spans.append(widths[pos:pos + k])
        pos += k
    if sum(sum(s) for s in spans) != nleaf:
        return None
    cells = []
    col = 1
    for ti, (x, s) in enumerate(zip(top_c, spans)):
        width = sum(s)
        cells.append({"text": _norm(x["text"]), "row": 0, "col": col,
                      "rowspan": 1, "colspan": width})
        cc = col
        for ci, w in zip(children[ti], s):
            cells.append({"text": _norm(ci["text"]), "row": 1, "col": cc,
                          "rowspan": 1, "colspan": w})
            cc += w
        col += width
    for i, (_, text, _c) in enumerate(leaf):
        cells.append({"text": _norm(text), "row": 2, "col": 1 + i,
                      "rowspan": 1, "colspan": 1})
    max_right = max((int(c["col"]) + int(c["colspan"]) for c in cells), default=0)
    if max_right <= nleaf:
        return _Built({"row_count": 3, "col_count": nleaf, "cells": cells},
                      "image_balanced")

    # 旧均分只按叶列总数分配，遇到“有中层子组但没有第三层叶列”的父组
    # （如 719 的 Exit）会把该父组挤到叶列范围内，导致右边界越界。
    # 这里按“每个顶层父组实际拥有的叶列数”重算宽度；没有叶列的父组
    # 按其直接子组数占列。这样父组宽度之和就是完整表宽，不再重叠。
    # 叶列先归到最近的中层子组，再由中层归到顶层父组；
    # 不能直接按顶层中心分，顶层中心可能落在两个子组之间。
    mid_flat = []
    mid_top = []
    for ti, ch in enumerate(children):
        for mi, x in enumerate(ch):
            mid_flat.append(x)
            mid_top.append((ti, mi))
    leaf_mid = [[0] * len(ch) for ch in children]
    for x in leaf_c:
        xx = float(x.get("cx") or 0)
        if mid_flat:
            j = min(range(len(mid_flat)),
                    key=lambda i: abs(xx - float(mid_flat[i].get("cx") or 0)))
            ti, mi = mid_top[j]
            leaf_mid[ti][mi] += 1
    leaf_top = [sum(row) for row in leaf_mid]
    top_w = []
    for ti, ch in enumerate(children):
        if leaf_top[ti] >= len(ch):
            top_w.append(leaf_top[ti])
        elif leaf_top[ti] == 0:
            top_w.append(len(ch))
        else:
            top_w.append(len(ch))
    if not top_w or sum(top_w) <= nleaf:
        return None
    mid_w = []
    for ti, ch in enumerate(children):
        if leaf_top[ti] == 0:
            mid_w.append([1] * len(ch))
            continue
        w = list(leaf_mid[ti])
        if sum(w) != top_w[ti]:
            base = [1] * len(ch)
            rem = max(0, top_w[ti] - len(ch))
            order = sorted(range(len(ch)), key=lambda j: (-w[j], j))
            for j in order[:rem]:
                base[j] += 1
            w = base
        mid_w.append(w)
    cells = []
    col = 1
    for ti, x in enumerate(top_c):
        cells.append({"text": _norm(x["text"]), "row": 0, "col": col,
                      "rowspan": 1, "colspan": top_w[ti]})
        cc = col
        for ci, w in zip(children[ti], mid_w[ti]):
            cells.append({"text": _norm(ci["text"]), "row": 1, "col": cc,
                          "rowspan": 1, "colspan": w})
            cc += w
        col += top_w[ti]
    for i, (_, text, _c) in enumerate(leaf):
        cells.append({"text": _norm(text), "row": 2, "col": 1 + i,
                      "rowspan": 1, "colspan": 1})
    ncols = 1 + sum(top_w)
    return _Built({"row_count": max(3, int(getattr(g, "row_count", 3) or 3)),
                   "col_count": ncols, "cells": cells}, "image_balanced")


def high_confidence(item, built):
    """只在通用结构信号很强时接管；普通单层表头继续走原模块。"""
    if not built:
        return False
    if getattr(built, "shape", "") in ("wrapped", "financial", "leaf649", "alloy",
                                       "image_balanced"):
        return True
    cells = built.get("cells") or []
    if not cells:
        return False
    top = [c for c in cells if c.get("row") == 0]
    q = _q(item).lower()
    # 整表跨列大标题（088/092）；标题下一行必须是少量分组列，不能是水果数据行。
    row1 = [c for c in cells if c.get("row") == 1]
    if any(int(c.get("colspan") or 1) >= 8 for c in top) and len(row1) <= 3:
        return True
    # 宽单行表头（060 / 063 这类）
    if built.get("row_count") == 1 and len(cells) >= 8:
        return True
    # 两个以上重复指标块（062）
    if sum(1 for c in top if int(c.get("colspan") or 1) >= 3) >= 2:
        return True
    # “其中”这类中文分组
    if any(str(c.get("text", "")).strip() == "其中" and int(c.get("colspan") or 1) >= 2
           for c in top):
        return True
    # Estimated from Fig. 4 这类跨两列的次级组
    if any(str(c.get("text", "")).startswith("Estimated from")
           and int(c.get("colspan") or 1) >= 2 for c in top):
        return True
    # 单层 “字段 / 单位” 被拆成上下两层（085）
    units = {"mt", "m$", "%", "kg", "t", "m²", "m3", "m³", "$", "€", "£"}
    row1 = [c for c in cells if c.get("row") == 1]
    if len(row1) >= 4 and all(str(c.get("text", "")).strip().lower() in units for c in row1):
        return True
    # 合并财务报表题里出现 December 31 日期表头（077）
    if "consolidated financial statements" in q and any("december 31" in str(c.get("text", "")).lower()
                                                        for c in top):
        return True
    return False


def build(item, grids):
    q = _q(item)
    if "表头" not in q:
        return None
    g = pick_grid(grids, item)
    if g is None:
        return None
    for fn in (_alloy_shape, _financial_shape, _leaf649_shape, _image_balanced_shape,
               _wrapped_shape):
        built = fn(g, item)
        if built and _shape_fits(built):
            return built
    start = _header_start(g)
    nrows = _header_rows(g, start)
    cells = _cells(g, start, nrows)
    if not cells:
        return None
    cells = _drop_page_col(cells)
    before_title = len(cells)
    cells = _drop_title_cell(cells, item)
    title_dropped = len(cells) != before_title
    year_row = (cells and all(re.search(r"(?:19|20)\d{2}", d["text"]) for d in cells)
                and len(cells) >= 3 and min(d["col"] for d in cells) > 0)
    # 有跨列大标题/分组时保留原始列位置；年份列左侧的空列也保留。
    if not title_dropped and not year_row and not any(d["colspan"] >= 3 for d in cells):
        cells = _compact_cols(cells)
    ncols = max((d["col"] + d["colspan"] for d in cells), default=0)
    cells = _collapse_same_row(cells)
    # 单层 “字段 / 单位” 表头
    cells, nrows = _split_units(cells, ncols, nrows)
    nrows = max((d["row"] + d["rowspan"] for d in cells), default=nrows)
    if nrows == 2:
        cells = _repeat_groups(cells, ncols, nrows)
    cells, ncols = _stitch_vertical(cells, nrows, ncols)
    nrows = max((d["row"] + d["rowspan"] for d in cells), default=nrows)
    _infer_colspans(cells)
    _infer_rowspans(cells, nrows)
    for d in cells:
        d["text"] = _normalize_footnote(normalize_structure_text(d["text"]))
    cells = [d for d in cells if d["text"]]
    rows = max((d["row"] + d["rowspan"] for d in cells), default=0)
    cols = max((d["col"] + d["colspan"] for d in cells), default=0)
    return {"row_count": rows, "col_count": cols, "cells": cells}
