# -*- coding: utf-8 -*-
"""归属核对（critic）：只查“这个值是不是这个问题要的那个格”，不重算答案。

为什么要单独一层：
现有六项校验能保证“值在原文、格式对、能复算”，但保证不了“行/列对得上”。
实测里出现过把参考文献当 catchment、把温度范围当“能不能制冷”的答案——都过了校验。
文献把这类错叫 data referencing error（Incorrect Citation：混淆行列 / 取错值），
主张加一个独立的 critic 去查引用，而不是让生成端自查。

做法（DoubleTake 的结论：用原题重读会重复同一个错误，问一个聚焦事实更有效）：
- 只给问题、答案、答案所在行/列的摘录，不给整表；
- 只问一件事：行与列是不是问题所问的对象；
- 三档：match / mismatch / unsure；unsure 不删答案，只记录。

约束：
1 模型不重算、不猜答案，只做判定；
2 缓存交给 shared/llmgate 统一管（key = 完整 prompt 哈希），本模块不再自建；
3 只作用于“本轮新解”的题，已解的不动。
"""
from ..shared import providers
from ..shared import llmgate
from .textparse import parse_json_obj as _parse

PROMPT = """你是表格答案核对员。下面给出问题、系统给出的答案、以及答案所在行/列的摘录（只摘相关部分）。

只判断一件事：答案所在的那一行与那一列，是不是问题所问的对象。

只输出一个 JSON，不要解释、不要代码块：
{{"verdict":"match|mismatch|unsure","confidence":0~1,"reason":"20 字以内"}}

判定标准：
- match：行对应问题问的实体/项目，列对应问题问的属性；
- mismatch：有明确冲突（问 A 属性的值却取到 B 列；问甲的值却取到乙行）；
- unsure：信息不足，无法判断。

规则：
1 如果判断依据只是“摘录里没有看到那一行/那一列”，必须给 unsure，不要给 mismatch；
2 不要重新计算，不要给出你猜测的正确答案；
3 只依据下面的摘录判断，不要引入表外知识；
4 verdict 只能是这三个词之一；
5 表头格写成两行时，第一行是列名，第二行是副标题（主题/说明）。题目问该列的主题/副标题时，
  答案取副标题属于 match，不要判成“取到列名”。

问题：{q}
答案：{ans}
摘录：
{ctx}
"""


def _ctx(model, ev):
    """摘录：表头 + 涉及列的列名 + 涉及行的整行（限量）。"""
    lines = []
    for r in range(0, model.he + 1):
        cells = []
        for c in range(model.width):
            t = model.text(r, c)
            if not t:
                continue
            parts = [p.strip() for p in t.splitlines() if p.strip()]
            if len(parts) > 1:      # 表头格两行：列名 + 副标题（主题/说明）
                cells.append(f"c{c}:{parts[0]}（副标题：{' '.join(parts[1:])[:20]}）")
            else:
                cells.append(f"c{c}:{t[:16]}")
        if cells:
            lines.append("表头：" + " | ".join(cells))
    # 复合列：（列号, 段号）→ 子列名。摘录里必须写"After Perturb/ALL"，
    # 只写物理列名 "After Perturb/ALL V P" 会让核对员判"没有 After ALL 列"。
    parts = getattr(model, "parts", None) or {}
    cols = {}
    for e in ev:
        if isinstance(e, dict) and isinstance(e.get("c"), int):
            cols.setdefault(e["c"], e.get("part"))
    for c, part in sorted(cols.items())[:4]:
        name = (model.header_of(c) or "").strip() or "(无列名)"
        if part is not None and parts.get(c) and 0 <= int(part) < len(parts[c]):
            grp = "/".join(name.split("/")[:-1])
            name = (grp + "/" + parts[c][int(part)]).strip("/")
        lines.append(f"第 {c} 列：列名={name[:40]}")
    rows = sorted({e["r"] for e in ev})
    for r in rows[:3]:
        vals = [f"c{c}:{model.text(r, c)[:18]}" for c in range(model.width)
                if model.text(r, c)]
        lines.append(f"第 {r} 行：行标签={(model.row_label(r) or '(无)')[:30]}；"
                     + " | ".join(vals[:10]))
    return "\n".join(lines)


def check(item, model, rec):
    """返回 {"verdict","reason","by"}。拿不准或调不通一律 unsure，绝不误删答案。"""
    ev = [e for e in (rec.get("evidence") or [])
          if isinstance(e, dict) and isinstance(e.get("r"), int)
          and isinstance(e.get("c"), int)]
    ans = rec.get("answer")
    if not ev or ans in (None, "", []):
        return {"verdict": "match", "reason": "no_evidence", "by": "skip"}

    # 无 key 时 warm/clean 直接放弃；replay 不一样——它靠缓存回放，
    # 提前 return 会把 gate 挡在外面，等于偷偷放行。所以让 gate 去抛 ReplayMiss。
    if not providers.available() and llmgate.mode() != "replay":
        return {"verdict": "unsure", "reason": "no_key", "by": "skip"}
    prompt = PROMPT.format(q=(item.get("question") or "")[:260],
                           ans=str(ans)[:60], ctx=_ctx(model, ev))
    r = providers.text_call(prompt, model="qwen-plus", timeout=45, max_tokens=120)
    d = _parse(r["text"]) if r.get("ok") else None
    verdict = str((d or {}).get("verdict") or "").strip().lower()
    if verdict not in ("match", "mismatch", "unsure"):
        verdict = "unsure"
    try:
        conf = max(0.0, min(1.0, float((d or {}).get("confidence") or 0)))
    except (TypeError, ValueError):
        conf = 0.0
    return {"verdict": verdict, "confidence": round(conf, 2),
            "reason": str((d or {}).get("reason") or "")[:40], "by": "llm"}
