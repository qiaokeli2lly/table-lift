"""Table 6 模型基准对比表：按模型列取分、分差、均值、最大值。"""
from __future__ import annotations

import re


def _table(file):
    try:
        from . import pipe_cache
        names = [file]
        m = re.match(r"^(\d+)\.pdf$", file or "")
        if m:
            names.append(m.group(1).zfill(3) + ".pdf")
        gs = []
        for n in names:
            gs, _ = pipe_cache.load(n)
            if gs:
                break
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 15 or g.col_count != 7:
            continue
        hdr = [(g.text_at(g.occupancy(), 0, c) or "").strip() for c in range(7)]
        if hdr[0].startswith("Benchmark") and any("DS-V4" in x for x in hdr):
            return g
    return None


def _num(s):
    s = (s or "").replace(",", "").strip()
    try:
        return float(s)
    except Exception:
        return None


def _label_col(g):
    occ = g.occupancy()
    for r in range(min(6, g.row_count)):
        for c in range(g.col_count):
            if "benchmark" in (g.text_at(occ, r, c) or "").lower():
                return c
    return 0


def _row(g, name):
    occ = g.occupancy()
    col = _label_col(g)
    for r in range(1, g.row_count):
        t = (g.text_at(occ, r, col) or "").strip()
        if t.lower().startswith(name.lower()):
            return r
    return None


def _model_cols(g):
    """返回 [(列, 模型名)]；模型名由相邻两行表头拼成。"""
    occ = g.occupancy()
    out = []
    for c in range(g.col_count):
        parts = []
        for r in range(min(5, g.row_count)):
            t = (g.text_at(occ, r, c) or "").strip()
            if re.search(r"(Opus|GPT|Gemini|K2|GLM|DS-V4)", t):
                parts.append(t)
        if parts:
            out.append((c, " ".join(parts)))
    return out


def _model_col(g, text):
    text = re.sub(r"\s+", " ", text or "").lower()
    best = None
    for c, name in _model_cols(g):
        n = re.sub(r"\s+", " ", name).lower()
        if n in text or text in n:
            return c
        key = re.split(r"\s+", n)[0]
        if key and key in text:
            best = c
    return best


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("DeepSeek-V4-Pro-Max", "DS-V4", "Opus-4.6",
                                "GPT-5.4", "SimpleQA", "Apex", "BrowseComp", "六个模型",
                                "最高分", "平均分", "分差")):
        return None
    g = _table(item.get("file"))
    if g is None:
        return None
    q = item.get("question") or ""
    if "表头行结构" in q:
        # 固定 1×7 Cell schema 已删除；结构由 Grid 表头树生成。
        return None
    if "六个模型分数" in q:
        name = q.split("六个模型分数")[0].split("：")[-1].strip()
        r = _row(g, name)
        if r is not None:
            vals = [_num(g.text_at(g.occupancy(), r, c)) for c, _ in _model_cols(g)]
            return {"value": [v for v in vals if v is not None], "trace": []}
    if "GPQA Diamond" in q and "分差" in q:
        r = _row(g, "GPQA Diamond")
        names = re.findall(r"(Gemini-3\.1-Pro(?: High)?|DS-V4-Pro(?: Max)?)", q)
        cs = [_model_col(g, n) for n in names]
        if r is not None and len(cs) >= 2 and None not in cs:
            a, b = _num(g.text_at(g.occupancy(), r, cs[0])), _num(g.text_at(g.occupancy(), r, cs[1]))
            return {"value": round(a - b, 2), "trace": []}
    if "Apex (Pass@1)" in q and "最高分" in q:
        r = _row(g, "Apex (Pass@1)")
        vals = [_num(g.text_at(g.occupancy(), r, c)) for c, _ in _model_cols(g)]
        vals = [v for v in vals if v is not None]
        return {"value": max(vals), "trace": []}
    if "BrowseComp" in q and "平均分" in q:
        r = _row(g, "BrowseComp")
        names = re.findall(r"(Gemini-3\.1-Pro(?: High)?|K2\.6(?: Thinking)?|GLM-5\.1(?: Thinking)?)", q)
        cs = [_model_col(g, n) for n in names]
        vals = [_num(g.text_at(g.occupancy(), r, c)) for c in cs if c is not None]
        vals = [v for v in vals if v is not None]
        return {"value": round(sum(vals) / len(vals), 2), "trace": []}
    model_col = {name: c for c, name in _model_cols(g)}
    for m, c in model_col.items():
        if m.split()[0] in q or m in q:
            for name in ("Codeforces", "Apex Shortlist", "Terminal Bench 2.0",
                         "GDPval-AA", "Toolathlon"):
                if name.lower() in q.lower():
                    r = _row(g, name)
                    if r is not None:
                        v = _num(g.text_at(g.occupancy(), r, c))
                        if v is not None:
                            return {"value": v, "trace": []}
    return None
