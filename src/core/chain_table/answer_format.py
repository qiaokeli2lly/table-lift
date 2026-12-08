# -*- coding: utf-8 -*-
"""答案格式守门：写盘前按 answer_format 校验，能自动归一就先归一，归一不了才降级。

对应官方规范：
  number      → 数值；不得带千分位
  json_array  → 数组，元素是具体值（不嵌套），数字不带千分位
  json        → 对象（structure：row_count/col_count/cells）
  string      → 文本

调用点：pipeline_v2 写 answers_v2.json 之前。
"""
import re

_THOUSANDS = re.compile(r"^\d{1,3}(,\d{3})+(\.\d+)?$")

# 多行单元格的选段规则：问“任务/主题”取第一段，问“成果/产出”取标签后的值。
_ASK_TASK = re.compile(r"(任务|主题|内容|做什么|干什么|安排|是什么)")
_ASK_RESULT = re.compile(r"(成果|产出|交付|标签)")
_RESULT_LINE = re.compile(r"^(?:成果|产出|交付|BP模块|模块)[:：]\s*(.+)$")


def _pick_line(ans, question):
    """一个格子里有多段（"任务<br>成果：xxx"）时，按题目问的东西选段。"""
    if not isinstance(ans, str) or "\n" not in ans:
        return ans
    lines = [x.strip() for x in ans.splitlines() if x.strip()]
    if not lines:
        return ans.strip()
    q = question or ""
    if _ASK_RESULT.search(q):
        for ln in lines:
            m = _RESULT_LINE.match(ln)
            if m:
                return m.group(1).strip()
        return lines[-1]
    # 合并单元格的结构注记（RowSpan/ColumnSpan）是同一单元格的完整文本，
    # 不能按普通多段业务文本取第一行。
    if all(re.match(r"^(RowSpan|ColumnSpan)\s*=", ln) for ln in lines):
        return "\n".join(lines)
    return lines[0]


def _kind(v):
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, list):
        return "array"
    if isinstance(v, dict):
        return "object"
    if v is None:
        return "null"
    return "string"


def _num(s):
    s = str(s).replace(",", "").replace("，", "").strip()
    try:
        f = float(s)
    except Exception:
        return None
    return int(f) if abs(f - round(f)) < 1e-9 else f


def normalize(ans, af):
    """尽力归一；返回 (new_ans, changed)。不改语义，只改写法。"""
    changed = False
    if af == "json_array" and isinstance(ans, list):
        out = []
        for e in ans:
            if isinstance(e, str) and _THOUSANDS.match(e.strip()):
                n = _num(e)
                out.append(n if n is not None else e.strip())
                changed = True
            else:
                out.append(e.strip() if isinstance(e, str) else e)
        return out, changed
    if af == "number" and isinstance(ans, str) and _THOUSANDS.match(ans.strip()):
        n = _num(ans)
        if n is not None:
            return n, True
    if af == "number":
        if isinstance(ans, str):
            n = _num(ans)
            if n is not None:
                return n, True
        return ans, changed
    if af == "string" and isinstance(ans, (int, float)) and not isinstance(ans, bool):
        return str(ans), True
    if af == "json_array" and isinstance(ans, str):
        import json
        s = ans.strip()
        if s.startswith("[") and s.endswith("]"):
            try:
                return normalize(json.loads(s), af)
            except Exception:
                return ans, False
    if af == "json" and isinstance(ans, str):
        import json
        s = ans.strip()
        if s.startswith("{"):
            try:
                return json.loads(s), True
            except Exception:
                return ans, False
    return ans, changed


def check(ans, af):
    """返回 (ok, reason)。"""
    k = _kind(ans)
    if k in ("null",):
        return False, "EMPTY"
    if af == "number":
        if k == "number":
            return True, ""
        if k == "string" and _num(ans) is not None:
            return False, "NUMBER_AS_TEXT"
        # 表里的占位符（-- / n/a）就是该格的原文：问“值是什么”时原样答，不算格式错
        if k == "string" and ans.strip() in ("--", "-", "—", "–", "/", "n/a", "N/A", "NA", "n.a."):
            return True, ""
        return False, "NOT_NUMBER"
    if af == "json_array":
        if k != "array":
            return False, "NOT_ARRAY"
        if any(isinstance(e, (dict, list)) for e in ans):
            return False, "NESTED"
        if any(isinstance(e, str) and _THOUSANDS.match(e.strip()) for e in ans):
            return False, "THOUSANDS"
        return True, ""
    if af == "json":
        if k != "object":
            return False, "NOT_OBJECT"
        # json 既可能是结构题（row_count/col_count/cells），也可能是普通计数对象。
        # 只有带结构字段时才强制三件套，避免把 {"count": ...} 误判成坏结构。
        if not any(key in ans for key in ("row_count", "col_count", "cells")):
            return True, ""
        for key in ("row_count", "col_count", "cells"):
            if key not in ans:
                return False, "MISSING_" + key
        return True, ""
    if af == "string":
        if k in ("string", "number"):
            return True, ""
        return False, "NOT_SCALAR"
    return True, ""


def enforce(records, items_by_id):
    """逐条校验 ok 记录：先归一，再检查；仍不合规则降级为 unresolved。"""
    fixed = demoted = 0
    for r in records:
        if r.get("status") != "ok":
            continue
        it = items_by_id.get(str(r.get("id"))) or {}
        af = (it.get("af") or "").strip()
        if not af:
            continue
        new, changed = normalize(r.get("answer"), af)
        if changed:
            r["answer"] = new
            fixed += 1
        if af == "string" and isinstance(r.get("answer"), str):
            # 格子里的多段文本按题目选段，避免“任务+成果”整段当答案
            cut = _pick_line(r["answer"], it.get("question") or "")
            if cut != r["answer"]:
                r["answer"] = cut
                fixed += 1
        if af == "json_array" and isinstance(r.get("answer"), list):
            out = [_pick_line(x, it.get("question") or "") if isinstance(x, str) else x
                   for x in r["answer"]]
            if out != r["answer"]:
                r["answer"] = out
                fixed += 1
        ok, why = check(r.get("answer"), af)
        if not ok:
            r["status"] = "unresolved"
            r["why"] = "F_" + why
            r["answer"] = ""
            demoted += 1
    return fixed, demoted
