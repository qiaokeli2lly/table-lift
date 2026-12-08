"""工程量清单表：按序号 / 行名取项目名称、工程量、合价、人工费、机械费。"""

from __future__ import annotations

import json
import re

from . import pipe_cache


def _sec(fname):
    best = None
    for p in pipe_cache.pipe_paths(fname):
        try:
            data = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        for s in data.get("sections") or []:
            cols = []
            for c in s.get("columns") or []:
                path = c.get("path") if isinstance(c, dict) else None
                cols.append(" / ".join(str(x) for x in (path or []) if x))
            rows = [r for r in (s.get("rows") or []) if isinstance(r, list) and r]
            if any("项目名称" in c for c in cols) and any("工程量" in c for c in cols):
                if best is None or len(rows) > len(best["rows"]):
                    best = {"caption": s.get("caption") or "", "cols": cols, "rows": rows}
    return best


def _col(sec, *kws):
    for i, c in enumerate(sec["cols"]):
        if all(k in c for k in kws):
            return i
    return None


def _num(v):
    s = str(v or "").strip().replace(",", "")
    if s in ("", "-", "—", "–"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _cell(sec, row, c):
    if c is None:
        return None
    if len(row) == len(sec["cols"]) + 1:
        c += 1
    return row[c] if c < len(row) else None


def _seq_row(sec, seq):
    cands = [r for r in sec["rows"] if str(r[0] or "").strip() == str(seq)]
    if not cands:
        return None
    code = _col(sec, "项目编码")
    for r in cands:
        if code is not None and str(_cell(sec, r, code) or "").strip():
            return r
    return cands[0]


def solve(item):
    q = item.get("question") or ""
    sec = _sec(item.get("file") or "")
    if not sec:
        return None

    if "表格标题" in q:
        cap = re.sub(r"\s+", " ", sec["caption"]).strip().replace("（ 号", "（号")
        return {"value": cap, "trace": []}

    m = re.search(r"序号\s*(\d+)\s*的(项目名称|工程量|合价|综合单价)", q)
    if m:
        r = _seq_row(sec, m.group(1))
        key = {"项目名称": ("项目名称",), "工程量": ("工程量",),
               "合价": ("合价",), "综合单价": ("综合单价",)}[m.group(2)]
        c = _col(sec, *key)
        if r and c is not None:
            v = str(_cell(sec, r, c) or "").strip()
            return {"value": _num(v) if m.group(2) != "项目名称" else v, "trace": []}

    if "四行合价合计" in q or ("合价合计" in q and "序号" in q):
        seqs = re.findall(r"序号\s*(\d+)", q)
        # “序号24、25、26、27 四行”
        seqs += re.findall(r"、\s*(\d+)", q)
        c = _col(sec, "合价")
        total = 0.0
        hit = False
        for s in dict.fromkeys(seqs):
            r = _seq_row(sec, s)
            v = _num(_cell(sec, r, c)) if r and c is not None else None
            if v is not None:
                total += v
                hit = True
        if hit:
            return {"value": round(total, 2), "trace": []}

    if "分组小计" in q and ("类别名称" in q or "名称列" in q):
        nc = _col(sec, "项目名称")
        cc = _col(sec, "项目编码")
        num_cols = [_col(sec, "合价"), _col(sec, "人工费"), _col(sec, "机械费")]
        for r in sec["rows"]:
            name = str(_cell(sec, r, nc) or "").strip() if nc is not None else ""
            code = str(_cell(sec, r, cc) or "").strip() if cc is not None else ""
            filled = sum(1 for c in num_cols if c is not None and _num(_cell(sec, r, c)) is not None)
            if name and not code and filled >= 2:
                return {"value": name, "trace": []}

    if "污水小计行" in q:
        row = None
        for r in sec["rows"]:
            if any("污水" == str(x or "").strip() for x in r[:3]):
                row = r
                break
        if row:
            if "合价" in q:
                c = _col(sec, "合价")
                v = _num(_cell(sec, row, c))
                if v is not None:
                    return {"value": v, "trace": []}
            if "人工费" in q and "机械费" in q:
                c1, c2 = _col(sec, "人工费"), _col(sec, "机械费")
                a = _num(_cell(sec, row, c1))
                b = _num(_cell(sec, row, c2))
                if a is not None and b is not None:
                    return {"value": round(a + b, 2), "trace": []}
    return None
