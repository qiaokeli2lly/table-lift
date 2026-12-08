# -*- coding: utf-8 -*-
"""统一校验层（步骤 5）：六项检查，不过就不提交。

1 格式：af 是硬契约（number/json_array/json/string），不合就不交；
2 越界：每个证据坐标必须落在表内；
3 可溯：字符串答案必须能在原文里找到，数值必须能由证据复算；
4 复算：sum/diff/period_diff 用证据里的原值重算一遍，必须与答案一致；
5 单位：表是万元、问句要元，却没换算 → 判失败；
6 交叉：单元格取值再走一条独立路径（行标签搜 vs 坐标），不一致就降级。

另外负责“不可解”的出口：所有失败都带原因码，绝不 Silent Empty。
"""
import re

from .flat import parse_num
from .normalize import ask_unit
from .execute import fmt_num

_AGG_WORDS = ("合计", "总计", "小计", "总额")
# 表里的占位符：不是数字，但是该格的原文，数字题也可以原样作答
_PLACEHOLDER = {"--", "-", "—", "–", "/", "n/a", "N/A", "NA", "n.a.", "†", "‡"}


def _in_bounds(model, r, c):
    return isinstance(r, int) and isinstance(c, int) and \
        0 <= r < len(model.rows) and 0 <= c < model.width


def check_format(value, af):
    issues = []
    if af == "number":
        if isinstance(value, bool) or parse_num(value) is None:
            # 占位符是表里的真实内容（“--”“n/a”）：问“值是什么”时就该原样答，
            # 不能因为它是数字题就判格式错，否则这类格永远答不出来。
            if str(value).strip() not in _PLACEHOLDER:
                issues.append("F_FORMAT_NUMBER")
    elif af == "json_array":
        if not isinstance(value, list):
            issues.append("F_FORMAT_ARRAY")
        elif any(v in (None, "") for v in value):
            issues.append("F_ARRAY_HAS_EMPTY")
    elif af == "json":
        if not isinstance(value, dict):
            issues.append("F_FORMAT_JSON")
    elif af == "string":
        if not isinstance(value, str) or not value.strip():
            issues.append("F_FORMAT_STRING")
    return issues


def check_bounds(model, trace):
    # 表外文本（页脚/页眉，r=c=-1 且标了 external）不参与越界判定：
    # 它不是格子，值已经在 trace.raw 里留了原文，可复核。
    bad = [t for t in trace or []
           if not (t.get("external") and str(t.get("raw") or "").strip())
           and not _in_bounds(model, t.get("r"), t.get("c"))]
    return ["F_OUT_OF_BOUNDS"] if bad else []


def check_trace(model, out, question=""):
    """字符串答案要能落回原文；纯计算结果由 check_recompute 管。"""
    if out.get("op") in ("sum", "sum_row", "diff", "col_diff", "period_diff", "count", "structure",
                         "code", "expr", "duration", "cols_where",
                         "ties", "paircmp", "argmax_pair"):
        return []
    if out.get("scaled"):          # 已做单位换算，原文里当然找不到换算后的数
        return []
    vals = out.get("value")
    vals = vals if isinstance(vals, list) else [vals]
    texts = {str(c["text"]).strip() for c in model.cells}
    texts |= {str(t.get("raw", "")).strip() for t in out.get("trace") or []}
    issues = []
    for v in vals:
        if isinstance(v, dict):
            continue
        s = str(v).strip()
        if not s:
            issues.append("F_EMPTY_VALUE")
            continue
        if s in texts:
            continue
        n = parse_num(s)
        if n is not None and any(parse_num(t) == n for t in texts if parse_num(t) is not None):
            continue
        issues.append(f"F_NOT_IN_SOURCE:{s[:20]}")
    return issues


def check_recompute(out):
    op = out.get("op")
    trace = out.get("trace") or []
    if out.get("scaled"):
        return []
    if op == "col_diff":
        # 同行两列相减：结果必须等于 trace 里两格之差
        nums = [t.get("num") for t in trace[:2]]
        if len(nums) != 2 or any(n is None for n in nums):
            return ["F_RECOMPUTE_NO_NUM"]
        v = out.get("value")
        if not isinstance(v, (int, float)) or abs(nums[0] - nums[1] - v) > 1e-6:
            return ["F_RECOMPUTE_DIFF"]
    if op == "sum":
        nums = [t.get("num") for t in trace]
        if any(n is None for n in nums):
            return ["F_RECOMPUTE_NO_NUM"]
        v = out.get("value")
        if not isinstance(v, (int, float)) or abs(sum(nums) - v) > 1e-6:
            return ["F_RECOMPUTE_SUM"]
    if op == "sum_row":
        nums = [t.get("num") for t in trace]
        if not nums or any(n is None for n in nums):
            return ["F_RECOMPUTE_NO_NUM"]
        v = out.get("value")
        if not isinstance(v, (int, float)) or abs(sum(nums) - v) > 1e-6:
            return ["F_RECOMPUTE_SUM"]
    if op == "ties":
        want = out.get("value")
        nums = [t.get("num") for t in trace]
        if not isinstance(want, list) or len(want) < 2 or any(n is None for n in nums):
            return ["F_RECOMPUTE_TIES"]
    if op == "paircmp":
        nums = [t.get("num") for t in trace if t.get("num") is not None]
        if len(nums) != 2 or abs(nums[0] - nums[1]) < 1e-12:
            return ["F_RECOMPUTE_PAIR"]
    if op == "expr":
        from .expr import evaluate
        nums = [t.get("num") for t in trace]
        if not nums or any(n is None for n in nums):
            return ["F_RECOMPUTE_NO_NUM"]
        try:
            v2 = evaluate(out.get("formula") or "", nums)
        except Exception:
            return ["F_RECOMPUTE_SUM"]
        v = out.get("value")
        if not isinstance(v, (int, float)) or abs(v2 - v) > 1e-6:
            return ["F_RECOMPUTE_SUM"]
    if op == "duration":
        from .axis import duration_minutes
        raw = (trace[0].get("raw") if trace else "") or ""
        m = duration_minutes(raw)
        v = out.get("value")
        unit = out.get("unit") or "minutes"
        want = None if m is None else (m / 60.0 if unit == "hours" else float(m))
        if want is None or not isinstance(v, (int, float)) or abs(want - v) > 1e-6:
            return ["F_RECOMPUTE_DURATION"]
    if op in ("diff", "period_diff"):
        nums = [t.get("num") for t in trace]
        if len(nums) >= 2 and all(n is not None for n in nums):
            v = out.get("value")
            if not isinstance(v, (int, float)) or abs((nums[0] - nums[1]) - v) > 1e-6:
                return ["F_RECOMPUTE_DIFF"]
        else:
            return ["F_RECOMPUTE_NO_NUM"]
    return []


def check_unit(model, out, question):
    want = ask_unit(question)
    if not want or not model.units or want == model.units:
        return []
    if out.get("scaled"):
        return []
    v = out.get("value")
    if isinstance(v, (int, float)) or parse_num(v) is not None:
        return ["F_UNIT_NOT_CONVERTED"]
    return []


def _clean_label(s):
    """行标签归一：去掉勾选符、竖线、空白和首尾标点，再去重找行。

    084.png 的标签实际写作“✓ | Ferric Nitrate”，原样拿去 find_rows 找不到同一行，
    于是 6 道取对了值的题被判 F_CROSS_ROW。
    """
    s = re.sub(r"[✓✔☑□■●○◆◇·•|｜\s\u3000]+", " ", s or "")
    return s.strip(" .:：,，、-—_")


def check_cross(model, out, sub):
    """单元格取值走第二条路：按行标签重新找行，看是否同一行。"""
    if out.get("op") != "cell" or sub.get("row") is None:
        return []
    trace = out.get("trace") or []
    if not trace:
        return []
    r = trace[0].get("r")
    raw = model.row_label(sub["row"])
    label = _clean_label(raw)
    if not label:
        return []
    alt = [x["row"] for x in model.find_rows(label, top=3)]
    if not alt:
        alt = [x["row"] for x in model.find_rows(raw, top=3)]
    if alt and r not in alt:
        return ["F_CROSS_ROW"]
    return []


def confidence(out, issues):
    base = 0.85 if out.get("op") in ("cell", "period_values", "cells") else 0.8
    if out.get("op") in ("sum", "diff", "period_diff"):
        base = 0.9
    if out.get("op") in ("describe", "count"):
        base = 0.75
    if out.get("op") == "code":
        base = 0.7
    base = min(base, float(out.get("conf") or base))
    base -= 0.25 * len(issues)
    return round(max(0.0, min(1.0, base)), 2)


def verify(model, out, item, sub=None):
    """返回 (issues, conf)。issues 为空才算通过。"""
    af = item.get("af") or "string"
    q = item.get("question") or ""
    issues = []
    issues += check_format(out.get("value"), af)
    issues += check_bounds(model, out.get("trace"))
    issues += check_trace(model, out, q)
    issues += check_recompute(out)
    issues += check_unit(model, out, q)
    if sub:
        issues += check_cross(model, out, sub)
    # 计数为 0 多半是条件没匹配上，不能当正常答案交
    if out.get("op") == "count" and out.get("value") == 0:
        issues.append("F_COUNT_ZERO")
    # 去重保序
    seen, uniq = set(), []
    for i in issues:
        if i not in seen:
            seen.add(i)
            uniq.append(i)
    return uniq, confidence(out, uniq)


def _clean_scalar(v):
    """字符串答案统一空白：换行/制表/连续空格压成一个空格。

    例外：两个 Span 注解是结构文本，保留 RowSpan 与 ColumnSpan 之间的换行，
    避免把 ``RowSpan="3"\\nColumnSpan="2"`` 压成不可区分的单行。
    """
    s = str(v).replace("\xa0", " ").replace("\u3000", " ")
    s = re.sub(r"\s+", " ", s).strip()
    m = re.fullmatch(r'(RowSpan="\d+")\s+(ColumnSpan="\d+")', s)
    if m:
        return m.group(1) + "\n" + m.group(2)
    m = re.fullmatch(r'(ColumnSpan="\d+")\s+(RowSpan="\d+")', s)
    if m:
        return m.group(2) + "\n" + m.group(1)
    return s


def as_answer(item, out):
    """按 af 序列化最终答案。"""
    v = out.get("value")
    af = item.get("af") or "string"
    if af == "json":
        return v if isinstance(v, dict) else {}
    if af == "json_array":
        if isinstance(v, list):
            # 数值元素保留数值类型：数组题金标是 [2806, ...] 而不是 ["2806", ...]
            return [x if isinstance(x, (int, float)) else _clean_scalar(x) for x in v]
        return []
    if af == "number":
        if isinstance(v, (int, float)):
            return fmt_num(v)
        n = parse_num(v)
        return fmt_num(n) if n is not None else _clean_scalar(v)
    return "" if v is None else _clean_scalar(v)


def unresolved(item, why, tried=None):
    return {"id": str(item.get("id")), "answer": "",
            "af": item.get("af") or "", "family": item.get("family") or "",
            "status": "unresolved", "why": why, "tried": tried or [],
            "evidence": [], "checks": [why], "conf": 0.0}


def record(item, out, model, issues, conf, dec):
    # 结构题统一过不变量守卫：越界裁剪、局部范围过滤、合并冲突去重。
    # 这一步不生成答案，只拒绝“JSON 合法但表结构不合法”的输出。
    val = out.get("value")
    if (item.get("af") == "json" and isinstance(val, dict)
            and isinstance(val.get("cells"), list)):
        try:
            from .structure_guard import sanitize
            clean = sanitize(val, item.get("question") or "")
            if clean != val:
                out = dict(out)
                out["value"] = val = clean
                dec = dict(dec or {})
                dec["notes"] = (dec.get("notes") or []) + ["via:structure_guard"]
        except Exception:
            pass
    ok = not issues and out.get("value") not in (None, "", [])
    return {
        "id": str(item.get("id")), "answer": as_answer(item, out) if ok else "",
        "af": item.get("af") or "", "family": item.get("family") or "",
        "type": dec.get("type"), "status": "ok" if ok else "unresolved",
        "why": "" if ok else (issues[0] if issues else "empty_value"),
        "checks": issues, "conf": conf,
        "evidence": [{"r": t.get("r"), "c": t.get("c"), "raw": t.get("raw"),
                      "part": t.get("part")}
                     for t in (out.get("trace") or [])][:8],
        "table": {"page": model.page, "caption": model.caption[:60],
                  "units": model.units},
        "notes": dec.get("notes") or [],
    }
