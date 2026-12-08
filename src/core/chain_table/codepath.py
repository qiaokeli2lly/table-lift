# -*- coding: utf-8 -*-
"""代码路径：让 Qwen 写一段纯 Python 取数计算，由本地解释器执行。

适用对象：规则路径已经失败、但表其实是能读的那批（格式/运算类缺口）。
做法来自三条公开结论：
- TaPas：不生成逻辑式，直接选格子 + 聚合算子；
- 注释式代码生成：分步 pandas 比端到端心算稳；
- DP + PyAgent 投票：语义理解交给模型、算术交给解释器，二者互补。

约束（写死在代码里，不靠提示词）：
1. 只在规则路径返回 None 时调用，绝不覆盖已有答案；
2. 生成的代码先过 AST 白名单，再在隔离子进程里跑，超时即弃；
3. 结果必须能被 evidence 里的原格复算，否则丢弃——不给“模型心算的数”开口子；
4. 同一题只调一次，结果落 cache/code/{id}.json，重跑不重复计费。
"""
from ..paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)
import ast
import hashlib
import json
import os
import re
import subprocess
import sys

from ..shared import providers
from .textparse import parse_json_obj as _parse
from .flat import parse_num

CACHE = os.path.join(_CACHE_DIR, "code")
MAX_ROWS = 80
MAX_COLS = 24
ALLOWED_IMPORTS = {"math", "re", "statistics", "fractions", "decimal"}
BANNED_NAMES = {"eval", "exec", "open", "compile", "__import__", "input",
                "globals", "locals", "vars", "getattr", "setattr", "delattr"}


def _sig():
    """失败标记的版本键：代码链改动后，旧的 .none 自动作废，题目重新获得机会。"""
    h = hashlib.sha1()
    base = os.path.dirname(os.path.abspath(__file__))
    for f in ("codepath.py", "_code_run.py", "execute.py", "verify.py",
              "model.py", "pipeline_v2.py"):
        try:
            with open(os.path.join(base, f), "rb") as fh:
                h.update(fh.read())
        except OSError:
            pass
    return h.hexdigest()[:12]


SIG = _sig()

PROMPT = (
    "下面是一张表格（二维数组，第 0 行是表头；空字符串表示该格为空），以及一个中文问题。\n"
    "请写一个纯 Python 函数 answer(rows)，从 rows 里取出需要的数并算出答案。\n\n"
    "只输出 JSON，不要解释、不要代码块标记：\n"
    '{"code": "def answer(rows):\\n    ...\\n    return 答案", '
    '"evidence": [[行号, 列号], ...], "note": "一句话说明取的是哪几格"}\n\n'
    "规则：\n"
    "1) 只能出现 def answer(rows): 及其函数体；可 import math、re、statistics。\n"
    "2) 禁止读写文件、联网、eval/exec/open、多线程。\n"
    "3) evidence 列出实际读过的格子（行、列均从 0 开始，含表头行），至少一格。\n"
    "4) 所有数字必须来自 rows，不要凭记忆补数；读不到就 return \"\"。\n"
    "5) 答案形态按题目要求：{af}。\n\n"
    "题目：{q}\n"
    "表格：\n{rows}"
)


def _matrix(model):
    rows = []
    for r in range(min(len(model.rows), MAX_ROWS)):
        rows.append([model.text(r, c) for c in range(min(model.width, MAX_COLS))])
    return rows


def _safe(code):
    """AST 白名单：只允许函数定义、基本表达式、指定 import。"""
    if not code or len(code) > 4000:
        return False
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.Import):
                mods = [(a.name or "").split(".")[0] for a in node.names]
            else:
                mods = [(node.module or "").split(".")[0]]
            if any(m not in ALLOWED_IMPORTS for m in mods):
                return False
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            return False
        if isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            return False
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            return False
    return True


def _run(code, rows):
    runner = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_code_run.py")
    payload = json.dumps({"code": code, "rows": rows}, ensure_ascii=False)
    try:
        p = subprocess.run([sys.executable, "-I", runner], input=payload.encode("utf-8"),
                           capture_output=True, timeout=20)
    except Exception:
        return None
    if p.returncode != 0 or not p.stdout:
        return None
    try:
        line = p.stdout.decode("utf-8", "ignore").strip().splitlines()[-1]
        d = json.loads(line)
    except Exception:
        return None
    if not d.get("ok"):
        return None
    v = d.get("value")
    if isinstance(v, str) and len(v) > 200:
        return None
    if isinstance(v, list) and len(v) > 50:
        return None
    return v


def _close(a, b):
    return abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b))


def _traceable(value, model, ev):
    """答案必须能由 evidence 里的原格复算出来。"""
    cells = [model.text(r, c) for r, c in ev]
    nums = [n for n in (parse_num(t) for t in cells) if n is not None]
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        v = float(value)
        cands = list(nums) + [sum(nums), len(nums),
                              len([t for t in cells if t.strip()])]
        if len(nums) >= 2:
            cands.append(nums[0] - nums[1])
        if nums:
            cands.append(sum(nums) / len(nums))
        return any(_close(v, float(c)) for c in cands if c is not None)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return False
        texts = {t.strip() for t in cells} | {model.row_label(r) for r, _ in ev}
        if any(s in t for t in texts if t):
            return True
        n = parse_num(s)
        return n is not None and any(_close(n, x) for x in nums)
    if isinstance(value, list):
        return bool(value) and all(_traceable(v, model, ev) for v in value)
    return False


def _mark_bad(path):
    """失败的题落个标记：同一题不再每次运行都重写一遍代码。

    标记带代码指纹，代码改进后自动失效，不会把题目永久锁死。
    """
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"sig": SIG}, f)
    except Exception:
        pass


def _bad_marked(path):
    if not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = None
    if isinstance(d, dict) and d.get("sig") == SIG:
        return True
    try:
        os.remove(path)
    except OSError:
        pass
    return False


def _eligible(item):
    """只让“代码真的能帮上”的题进这条路，别把查一句话的题也丢进去。

    数值/数组题：代码算比让模型心算稳，放行；
    字符串题：只有计算、计数、数组、取表这几类才值得写代码，纯查词一律不试。
    """
    af = item.get("af") or "string"
    fam = item.get("family") or ""
    if fam in ("meta", "structure"):
        return False
    if af in ("number", "json_array"):
        return True
    return fam in ("calc", "count", "array")


def _solve(item, model):
    """返回可直接过 verify 的 out 字典，失败返回 None。"""
    if not providers.available() or not _eligible(item):
        return None
    af = item.get("af") or "string"
    if af not in ("number", "string", "json_array"):
        return None
    rows = _matrix(model)
    if len(rows) < 2 or len(rows[0]) < 2:
        return None

    os.makedirs(CACHE, exist_ok=True)
    key = re.sub(r"[^0-9A-Za-z_-]", "_", str(item.get("id")))
    fp = os.path.join(CACHE, key + ".json")
    bad = os.path.join(CACHE, key + ".none")
    if _bad_marked(bad):
        return None
    data = None
    if os.path.exists(fp):
        try:
            data = json.load(open(fp, encoding="utf-8"))
        except Exception:
            data = None
    if data is None:
        body = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
        prompt = PROMPT.replace("{af}", af).replace("{q}", (item.get("question") or "")[:400])
        prompt = prompt.replace("{rows}", body)
        r = providers.text_call(prompt, model="qwen-plus", max_tokens=900)
        if not r.get("ok"):
            return None
        data = _parse(r["text"])
        if not data:
            return None
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)

    code = data.get("code") or ""
    if not _safe(code):
        return None
    ev = []
    for pair in (data.get("evidence") or []):
        try:
            r0, c0 = int(pair[0]), int(pair[1])
        except Exception:
            continue
        if 0 <= r0 < len(model.rows) and 0 <= c0 < model.width:
            ev.append((r0, c0))
    if not ev:
        return None
    val = _run(code, rows)
    if val in (None, "", []):
        return None
    if not _traceable(val, model, ev):
        return None
    trace = [{"r": r0, "c": c0, "raw": model.text(r0, c0),
              "num": parse_num(model.text(r0, c0))} for r0, c0 in ev[:8]]
    return {"value": val, "trace": trace, "op": "code", "conf": 0.7,
            "code": code, "note": (data.get("note") or "")[:80]}


def solve(item, model):
    """对外入口：_solve 失败就落 .none 标记，避免每次运行重写一遍代码。

    网络/配置类失败不落标记（那是环境问题，不是这道题不行）。
    """
    if not providers.available():
        return None
    key = re.sub(r"[^0-9A-Za-z_-]", "_", str(item.get("id")))
    try:
        out = _solve(item, model)
    except Exception:
        out = None
    if out is None and _eligible(item):
        os.makedirs(CACHE, exist_ok=True)
        _mark_bad(os.path.join(CACHE, key + ".none"))
    return out
