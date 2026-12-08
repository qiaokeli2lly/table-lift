# -*- coding: utf-8 -*-
"""算子执行器（步骤 4）：每个子问题只允许“指位置 + 运算”，值一律从原文取。

算子：cell / period_values / section_values / cells / sum / diff / period_diff
      / count / describe / extract / boolean / structure

原则（沿用 ops.py）：
- 模型与上层只给位置，不给数字；
- 取不到就抛 ExecError，带上原因码，由 verify 决定是空答还是重试；
- 单位不擅自换算，只有问句明确要求别的单位时才换算，且记录 scaled。
"""
import re

from .flat import parse_num, section_items
from . import agg
from .normalize import ask_unit, scale_of

_AGG_WORDS = ("合计", "总计", "小计", "总额")


class ExecError(Exception):
    pass


def fmt_num(v):
    """数值输出：整数不带小数点，其余保留两位（不补千分位，便于评测对齐）。"""
    if isinstance(v, bool):
        return "是" if v else "否"
    if v is None:
        return ""
    if isinstance(v, int) or (isinstance(v, float) and abs(v - round(v)) < 1e-9):
        return str(int(round(v)))
    return f"{v:.6f}".rstrip("0").rstrip(".")


def _raw(model, r, c):
    t = model.text(r, c)
    if t:
        return t
    # 合并格/错位：向左右各探一格
    for dc in (-1, 1, 2, -2):
        c2 = c + dc
        if 0 <= c2 < model.width:
            t2 = model.text(r, c2)
            if t2:
                return t2
    return ""


def _row_numeric_cols(model, r):
    out = []
    for c in range(model.width):
        t = model.text(r, c)
        if t and parse_num(t) is not None:
            out.append(c)
    return out


def pick_col(model, r, col=None, periods=None):
    """列选择优先级：显式列 > 期别轴 > 该行第一个数值列。"""
    if col is not None:
        return col
    for p in periods or []:
        got = model.columns_for_period(p)
        if got:
            return got[0]
    nums = _row_numeric_cols(model, r)
    if nums:
        return nums[0]
    # 键值纵表：标签右侧第一格
    for c in range(1, model.width):
        if model.text(r, c):
            return c
    raise ExecError("no_value_column")


def _aligned_col(model, r, col, periods):
    """行内错位的通用修正：某行缺了附注列，数值整体左移一格。

    若该行的数值列与整表数值列不一致但数量相同，就按期别序号取第 n 个数值格。
    """
    if col is None:
        return col
    nums = _row_numeric_cols(model, r)
    gnum = model.numeric_cols
    if not nums or not gnum or nums == gnum or len(nums) != len(gnum):
        return col
    if col not in gnum:
        return col
    return nums[min(gnum.index(col), len(nums) - 1)]


def _part_of(raw, part):
    """复合列取段：一格装两个逻辑值（"57.4 14.0%"），part 指第几段。"""
    segs = [s for s in re.split(r"\s+", str(raw).strip()) if s]
    if len(segs) <= 1:
        return raw
    i = int(part)
    if not (0 <= i < len(segs)):
        raise ExecError(f"part_out_of_range:{part}/{len(segs)}")
    return segs[i]


def _cell(model, r, col=None, periods=None, seg=None, part=None):
    c = pick_col(model, r, col, periods)
    c = _aligned_col(model, r, c, periods)
    raw = _raw(model, r, c)
    if not raw:
        raise ExecError(f"empty_cell:{r},{c}")
    if part is not None:
        raw = _part_of(raw, part)
    _ptag = part
    if seg is not None:
        parts = [p.strip() for p in raw.splitlines() if p.strip()]
        if not (0 <= int(seg) < len(parts)):
            raise ExecError(f"seg_out_of_range:{seg}/{len(parts)}")
        raw = parts[int(seg)]
    return raw, {"r": r, "c": c, "raw": raw, "num": parse_num(raw),
                 "seg": seg, "part": _ptag}


def _is_sample_row(lab):
    """样本量行（Sample Size / 样本量 / n=297）：它是基数，不是任何比例题的取值。"""
    s = str(lab or "").strip().lower()
    return s.startswith("sample") or s.startswith("样本") or s in ("n", "n=") \
        or re.match(r"^n\s*[=＝]\s*\d", s) is not None


def _key_col(model, exclude):
    """计数单位列：除条件列外、填充率高且文本短（不是描述列）的靠前列。"""
    best, best_fill = None, 0.0
    rows = list(range(max(0, model.he + 1), len(model.rows)))
    total = max(1, len(rows))
    for c in range(model.width):
        if c == exclude:
            continue
        texts = [model.text(r, c) for r in rows if model.text(r, c)]
        if not texts:
            continue
        if sum(len(t) for t in texts) / len(texts) > 40:   # 长文本是描述列
            continue
        fill = len(texts) / total
        if fill >= 0.6 and fill > best_fill:
            best, best_fill = c, fill
    return best


def _pin_period(sub, model, question):
    """题面只点了一个年份、表里有该年份列 → 列必须落在这一列。

    模型给的计划常把列写成 1（第一列），英文年份题就全答成 2012 列（080 的 770/771）。
    """
    if sub.get("op") != "cell":
        return sub
    ys = set(re.findall(r"(?:19|20)\d{2}", question or ""))
    if len(ys) != 1:
        return sub
    got = model.columns_for_period(next(iter(ys)))
    if not got:
        return sub
    return dict(sub, col=got[0])


def execute(sub, model, question="", af=""):
    """返回 {value, trace, op, unit, scaled}。值类型按算子决定（str/float/list）。"""
    sub = _pin_period(sub, model, question)
    op = sub.get("op")
    trace = []

    if op == "structure":
        from .solvers import solve_structure
        # 表头题按“模型判定的表头带”裁：he 是表头最后一行的下标，+1 才是行数。
        # 不能再用 grid.guess_header_rows：069 会只回第 0 行，漏掉叶子列名行。
        stype = sub.get("stype") or ("partial" if sub.get("partial") else "full")
        hr = None
        if stype == "header" and getattr(model, "header_rows", None) is not None \
                and model.header_rows >= 0:
            hr = int(model.header_rows) + 1
        payload, conf, det = solve_structure(model.grid, stype, hr, sub.get("partial"))
        return {"value": payload, "trace": [], "op": op, "conf": conf,
                "detail": det}

    if op == "cell":
        if sub.get("row") is None:
            raise ExecError("row_missing")
        raw, t = _cell(model, sub["row"], sub.get("col"), sub.get("periods"),
                       sub.get("seg"), sub.get("part"))
        trace.append(t)
        return {"value": raw, "trace": trace, "op": op}

    if op == "period_values":
        vals = []
        for p in sub.get("periods") or []:
            cols = model.columns_for_period(p)
            if not cols:
                raise ExecError(f"period_col_missing:{p}")
            raw, t = _cell(model, sub["row"], cols[0], part=sub.get("part"))
            vals.append(raw)
            trace.append(t)
        return {"value": vals, "trace": trace, "op": op}

    if op == "section_values":
        title = sub.get("title") or ""
        rows = section_items(model.rows, model.he, model.width, title) if title else []
        rows = [r for r in rows if (r.label or "").strip()]
        if not rows:
            raise ExecError(f"section_empty:{title}")
        periods = sub.get("periods") or [None]
        out = []
        if len(periods) == 1:
            p = periods[0]
            for row in rows:
                if any(w in (row.label or "") for w in _AGG_WORDS):
                    continue
                try:
                    raw, t = _cell(model, row.r, None, [p] if p else None)
                except ExecError:
                    continue
                out.append(raw)
                trace.append(t)
        else:
            for row in rows:
                if any(w in (row.label or "") for w in _AGG_WORDS):
                    continue
                pair = []
                for p in periods:
                    cols = model.columns_for_period(p)
                    if not cols:
                        continue
                    raw, t = _cell(model, row.r, cols[0])
                    pair.append(raw)
                    trace.append(t)
                if pair:
                    out.append(" / ".join(pair))
        if not out:
            raise ExecError(f"section_values_empty:{title}")
        return {"value": out, "trace": trace, "op": op}

    if op == "cells":
        vals = []
        for it in sub.get("items") or []:
            if it.get("row") is None:
                raise ExecError("row_missing")
            raw, t = _cell(model, it["row"], it.get("col"), sub.get("periods"), it.get("seg"),
                           it.get("part", sub.get("part")))
            vals.append(raw)
            trace.append(t)
        if not vals:
            raise ExecError("cells_empty")
        return {"value": vals, "trace": trace, "op": op}

    if op == "sum":
        total, col = 0.0, sub.get("col")
        for r in sub.get("rows") or []:
            raw, t = _cell(model, r, col, sub.get("periods"), part=sub.get("part"))
            num = t.get("num")
            if num is None:
                raise ExecError(f"non_numeric:{raw}")
            total += num
            trace.append(t)
        return {"value": total, "trace": trace, "op": op}

    if op == "sum_row":
        # 行内跨列合计：与 sum（列内跨行）互为另一条轴
        r = sub.get("row")
        if not isinstance(r, int):
            raise ExecError("sum_row_no_row")
        cols = sub.get("cols") or model.numeric_cols or []
        total, trace, used = 0.0, [], 0
        for c in cols:
            raw = model.text(r, c)
            n = parse_num(raw)
            if n is None:
                continue
            total += n
            used += 1
            trace.append({"r": r, "c": c, "raw": raw, "num": n})
        if not used:
            raise ExecError("sum_row_empty")
        return {"value": total, "trace": trace, "op": op}

    if op == "expr":
        from .expr import evaluate
        nums = []
        for it in sub.get("refs") or []:
            raw, t = _cell(model, it["row"], it.get("col"), it.get("periods"))
            if t.get("num") is None:
                raise ExecError(f"expr_non_numeric:{raw}")
            nums.append(t["num"])
            trace.append(t)
        try:
            v = evaluate(sub.get("formula") or "", nums)
        except ZeroDivisionError:
            raise ExecError("expr_div0")
        except Exception:
            raise ExecError("expr_eval")
        return {"value": v, "trace": trace, "op": op,
                "formula": sub.get("formula")}

    if op == "diff":
        a_raw, ta = _cell(model, sub["a"]["row"], sub["a"].get("col", sub.get("col")),
                          sub.get("periods"), part=sub["a"].get("part", sub.get("part")))
        b_raw, tb = _cell(model, sub["b"]["row"], sub["b"].get("col", sub.get("col")),
                          sub.get("periods"), part=sub["b"].get("part", sub.get("part")))
        if ta.get("num") is None or tb.get("num") is None:
            raise ExecError("diff_non_numeric")
        trace += [ta, tb]
        return {"value": ta["num"] - tb["num"], "trace": trace, "op": op}

    if op == "col_diff":
        # 同一行、两个不同的列相减（Before ALL − After ALL），与 diff（两行同列）相对
        a_raw, ta = _cell(model, sub["row"], sub["a"].get("col"), part=sub["a"].get("part"))
        b_raw, tb = _cell(model, sub["row"], sub["b"].get("col"), part=sub["b"].get("part"))
        if ta.get("num") is None or tb.get("num") is None:
            raise ExecError("diff_non_numeric")
        trace += [ta, tb]
        return {"value": ta["num"] - tb["num"], "trace": trace, "op": op}

    if op == "period_diff":
        periods = sub.get("periods") or ["current", "prior"]
        # 题面点了两个年份、表里就是年份列 → 按题面顺序算差（080 的 777）
        ys = []
        for y in re.findall(r"(?:19|20)\d{2}", question or ""):
            if y not in ys:
                ys.append(y)
        if len(ys) == 2 and all(model.columns_for_period(y) for y in ys):
            periods = ys
        vals = []
        for p in periods[:2]:
            cols = model.columns_for_period(p)
            if not cols:
                raise ExecError(f"period_col_missing:{p}")
            raw, t = _cell(model, sub["row"], cols[0], part=sub.get("part"))
            if t.get("num") is None:
                raise ExecError("period_diff_non_numeric")
            vals.append(t["num"])
            trace.append(t)
        return {"value": vals[0] - vals[1], "trace": trace, "op": op}

    if op == "duration":
        from .axis import row_interval, fmt_iv
        r = sub.get("row")
        if not isinstance(r, int) or not (0 <= r < len(model.rows)):
            r = None
            key = str(sub.get("text") or "").strip()
            if key:
                from .axis import _norm
                for rr in range(model.he + 1, len(model.rows)):
                    row_txt = _norm(" ".join(model.text(rr, c)
                                             for c in range(model.width)))
                    if _norm(key) in row_txt:
                        r = rr
                        break
        if r is None:
            raise ExecError("duration_row_missing")
        iv = row_interval(model, r)
        if not iv:
            raise ExecError("duration_no_interval")
        unit = str(sub.get("unit") or "minutes")
        minutes = iv[1] - iv[0]
        return {"value": minutes / 60.0 if unit == "hours" else float(minutes),
                "trace": [{"r": r, "c": 0, "raw": fmt_iv(iv), "num": minutes}],
                "op": op, "unit": unit}

    if op == "cols_where":
        from .axis import cols_with, header_main, _norm
        text = str(sub.get("text") or "").strip()
        r = sub.get("row")
        cols = cols_with(model, text, r if isinstance(r, int) else None)
        if not cols:
            raise ExecError("cols_where_empty")
        vals, trace = [], []
        for c in cols:
            c = int(c)
            name = header_main(model, c) or (model.header_of(c) or "").strip()
            if name and name not in vals:
                vals.append(name)
            for rr in ([r] if isinstance(r, int) else range(model.he + 1, len(model.rows))):
                if _norm(text) in _norm(model.text(rr, c)):
                    trace.append({"r": rr, "c": c,
                                  "raw": model.text(rr, c)[:40], "num": None})
                    break
        return {"value": vals, "trace": trace, "op": op}

    if op == "count":
        title = sub.get("title") or ""
        where = sub.get("where")
        if where:
            from .grid import norm as _n
            from .flat import is_divider
            want = _n(where.get("value"))
            col = where.get("col")
            key = _key_col(model, col)
            names, filled, r = [], "", max(0, model.he + 1)
            while r < len(model.rows):
                row = model.rows[r]
                if row.cells and not is_divider(row, model.width):
                    t = model.text(r, col, sub.get("part"))
                    if t:                       # 合并格：向下继承
                        filled = t
                    # 明细行：条件列左侧任一列有内容才算一行，
                    # 只有描述列在延续的合并行不重复计数
                    span = (col if col is not None else model.width - 1)
                    ident = any((model.text(r, c) or "").strip()
                                for c in range(0, span + 1))
                    if ident and want and want in _n(filled):
                        names.append(model.text(r, key) or model.row_label(r))
                r += 1
            return {"value": len(names), "trace": [], "op": op, "items": names}
        n, names = agg.count_items(model.grid, model.rows, model.he, model.width, title)
        return {"value": n, "trace": [], "op": op, "items": names}

    if op == "filter":
        cmp, thr = sub.get("cmp"), sub.get("thr")
        col = sub.get("col")
        if col is None:
            gnum = model.numeric_cols
            col = gnum[-1] if gnum else None
        if col is None or cmp is None:
            raise ExecError("filter_no_column")
        ops = {"不低于": lambda a, b: a >= b, "不少于": lambda a, b: a >= b,
               "高于": lambda a, b: a > b, "大于": lambda a, b: a > b,
               "超过": lambda a, b: a > b, "不超过": lambda a, b: a <= b,
               "不高于": lambda a, b: a <= b, "低于": lambda a, b: a < b,
               "小于": lambda a, b: a < b, "少于": lambda a, b: a < b}
        f = ops.get(cmp)
        if not f:
            raise ExecError(f"filter_cmp:{cmp}")
        from . import lexicon
        ratio = lexicon.is_ratio(question)
        hits, trace = [], []
        for r in range(max(0, model.he + 1), len(model.rows)):
            lab = model.row_label(r)
            if not lab or any(w in lab for w in ("合计", "总计", "小计")):
                continue
            if ratio and _is_sample_row(lab):
                # 比例题的取值域是百分比行，样本量（n=297）不是比例，混进来就是 243 那种错
                continue
            raw = model.text(r, col)
            n = parse_num(raw)
            if n is None:
                continue
            if f(n, thr):
                hits.append(lab)
                trace.append({"r": r, "c": col, "raw": raw, "num": n})
        if not hits:
            raise ExecError("filter_empty")
        return {"value": hits, "trace": trace, "op": op}

    if op == "ties":
        # “比例相同且均为 10%”：在一列里找出所有等于给定值的行
        col, val = sub.get("col"), sub.get("value")
        if col is None or val is None:
            raise ExecError("ties_no_col")
        tol = float(sub.get("tol") or 1e-9)
        hits, trace = [], []
        for r in range(max(0, model.he + 1), len(model.rows)):
            lab = model.row_label(r)
            if not lab or _is_sample_row(lab):
                continue
            raw = model.text(r, col)
            n = parse_num(raw)
            if n is None or abs(n - float(val)) > tol:
                continue
            hits.append(lab)
            trace.append({"r": r, "c": col, "raw": raw, "num": n})
        if len(hits) < 2:
            raise ExecError(f"ties_lt2:{hits}")
        return {"value": hits, "trace": trace, "op": op}

    if op == "paircmp":
        # 同一行两列比大小，答“哪一列更高/更低”（246）
        row, cols = sub.get("row"), sub.get("cols") or []
        if not isinstance(row, int) or len(cols) < 2:
            raise ExecError("paircmp_no_pair")
        key = sub.get("key") or "max"
        got = []
        for c in cols[:2]:
            raw, t = _cell(model, row, c)
            if t.get("num") is None:
                raise ExecError(f"paircmp_non_numeric:{raw}")
            got.append((c, t)) 
            trace.append(t)
        (ca, ta), (cb, tb) = got
        win = ca if ((ta["num"] > tb["num"]) == (key == "max")) else cb
        name = model.header_of(win) or model.text(0, win)
        parts = [p for p in str(name).split("/") if p.strip()]
        leafs = set()
        for c in (ca, cb):
            ps = [p for p in str(model.header_of(c) or "").split("/") if p.strip()]
            leafs.add(ps[-1] if ps else "")
        # 两列只有叶子不同（Inland/Mild/Total）时答上一级组名（Residential/Small Commercial）
        if len(parts) > 1 and len(leafs) == 1:
            name = parts[0]
        trace.append({"r": 0, "c": win, "raw": str(name)})
        return {"value": name, "trace": trace, "op": op}

    if op == "argmax":
        key = sub.get("key") or "max"
        col = sub.get("col")
        if col is None:
            gnum = model.numeric_cols
            col = gnum[-1] if gnum else None
        if col is None:
            raise ExecError("no_numeric_column")
        from . import lexicon
        ratio = lexicon.is_ratio(question)
        best, best_row, trace = None, None, []
        r0 = sub.get("r0") if isinstance(sub.get("r0"), int) else max(0, model.he + 1)
        r1 = sub.get("r1") if isinstance(sub.get("r1"), int) else len(model.rows) - 1
        for r in range(r0, min(r1, len(model.rows) - 1) + 1):
            if any(w in (model.row_label(r) or "") for w in ("合计", "总计", "小计")):
                continue
            if ratio and _is_sample_row(model.row_label(r)):
                continue
            t = _raw(model, r, col)
            if sub.get("part") is not None:
                t = _part_of(t, sub.get("part"))
            n = parse_num(t)
            if n is None:
                continue
            if best is None or (n > best if key == "max" else n < best):
                best, best_row = n, r
        if best_row is None:
            raise ExecError("argmax_empty")
        lab = model.row_label(best_row) or model.text(best_row, col)
        _best_raw = _raw(model, best_row, col)
        if sub.get("part") is not None:
            _best_raw = _part_of(_best_raw, sub.get("part"))
        trace.append({"r": best_row, "c": col, "raw": _best_raw, "num": best})
        return {"value": lab, "trace": trace, "op": op}

    if op == "argmax_pair":
        # 极值题的“两问”形态：选项 + 该选项的值（“最高的是什么？是多少？”）
        key = sub.get("key") or "max"
        col = sub.get("col")
        if col is None:
            raise ExecError("argmax_pair_no_col")
        from . import lexicon
        ratio = lexicon.is_ratio(question)
        best = best_row = None
        r0 = sub.get("r0") if isinstance(sub.get("r0"), int) else max(0, model.he + 1)
        r1 = sub.get("r1") if isinstance(sub.get("r1"), int) else len(model.rows) - 1
        for r in range(r0, min(r1, len(model.rows) - 1) + 1):
            lab = model.row_label(r)
            if not lab or any(w in lab for w in ("合计", "总计", "小计")):
                continue
            if _is_sample_row(lab):
                continue
            n = parse_num(model.text(r, col))
            if n is None:
                continue
            if best is None or (n > best if key == "max" else n < best):
                best, best_row = n, r
        if best_row is None:
            raise ExecError("argmax_pair_empty")
        lab = model.row_label(best_row)
        raw = model.text(best_row, col)
        trace.append({"r": best_row, "c": col, "raw": raw, "num": best})
        return {"value": [lab, raw], "trace": trace, "op": op}

    if op == "argmax_col":
        # 行内找最大/最小列，返回列名（"哪一年最高"）：与 argmax 正好是另一个轴。
        r = sub.get("row")
        if not isinstance(r, int):
            raise ExecError("argmax_col_no_row")
        key = sub.get("key") or "max"
        best = bestc = None
        for c in (model.numeric_cols or []):
            n = parse_num(model.text(r, c))
            if n is None:
                continue
            if best is None or (n > best if key == "max" else n < best):
                best, bestc = n, c
        if bestc is None:
            raise ExecError("argmax_col_empty")
        val = model.header_of(bestc) or model.text(0, bestc)
        trace.append({"r": r, "c": bestc, "raw": model.text(r, bestc), "num": best})
        # 返回值是列名（年份），得让它出现在证据里，校验才认（F_NOT_IN_SOURCE）
        trace.append({"r": 0, "c": bestc, "raw": str(val)})
        return {"value": val, "trace": trace, "op": op}

    if op == "describe":
        title = sub.get("title") or ""
        rows = section_items(model.rows, model.he, model.width, title) if title else []
        rows = [r for r in rows if (r.label or "").strip()]
        if not rows:
            raise ExecError(f"section_empty:{title}")
        labels = []
        for row in rows:
            lab = re.sub(r"^(其中|减[:：]|加[:：])", "", (row.label or "").strip())
            if any(w in lab for w in _AGG_WORDS):
                continue
            labels.append(lab)
        if not labels:
            raise ExecError(f"describe_empty:{title}")
        return {"value": labels, "trace": [{"r": r.r, "c": 0, "raw": r.label}
                                           for r in rows], "op": op}

    if op == "extract":
        pairs = []
        for cell in model.cells:
            if cell["is_label"] or cell["num"] is None:
                continue
            pairs.append({"row": cell["row_label"], "col": cell["col_path"],
                          "value": cell["text"]})
        if not pairs:
            raise ExecError("extract_empty")
        return {"value": pairs, "trace": [], "op": op}

    if op == "boolean":
        if sub.get("row") is None:
            raise ExecError("row_missing")
        raw, t = _cell(model, sub["row"], sub.get("col"), sub.get("periods"))
        trace.append(t)
        q = question or ""
        m = re.search(r"(大于|小于|不低于|不超过|等于)\s*(-?[\d,\.]+)", q)
        if m and t.get("num") is not None:
            num, v = t["num"], float(m.group(2).replace(",", ""))
            ok = {"大于": num > v, "小于": num < v, "不低于": num >= v,
                  "不超过": num <= v, "等于": abs(num - v) < 1e-9}[m.group(1)]
            return {"value": "是" if ok else "否", "trace": trace, "op": op}
        return {"value": raw, "trace": trace, "op": op}

    raise ExecError(f"unknown_op:{op}")


def scale_value(value, model, question):
    """只在这个条件下换算：问句明确要求单位，且与表单位不同。返回 (value, scaled)。"""
    want = ask_unit(question)
    if not want or not model.units or want == model.units:
        return value, False
    f = scale_of(model.units) / scale_of(want)
    if isinstance(value, list):
        out = []
        for v in value:
            n = parse_num(v)
            out.append(fmt_num(n * f) if n is not None else v)
        return out, True
    if isinstance(value, (int, float)):
        return fmt_num(value * f), True
    n = parse_num(value)
    if n is not None:
        return fmt_num(n * f), True
    return value, False
