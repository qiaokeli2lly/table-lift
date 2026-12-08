"""Table 13 中文创意写作评估：子类 × 指令遵循/写作质量 的 win/占比查询。"""
from __future__ import annotations

import re


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 12 or g.col_count < 10:
            continue
        if (g.text_at(g.occupancy(), 1, 0) or "").strip() == "Subcategory (文体)":
            return g
    return None


def _num(s):
    try:
        return float((s or "").replace(",", "").strip())
    except Exception:
        return None


def _row(g, name):
    occ = g.occupancy()
    for r in range(2, g.row_count):
        t = (g.text_at(occ, r, 0)
             or g.text_at(occ, r, 1) or "").strip()
        if t.lower().startswith(name.lower()):
            return r
    return None


def _colmap(g):
    """从两级表头生成 (组, 指标) -> 列。

    上方表头是合并格：Instruction Following 从第 2 列开始，Writing Quality
    从 Writing 列左侧一格开始（合并格的左上角并不一定在组首列）。
    """
    occ = g.occupancy()
    instruction_col = writing_col = None
    for c in range(g.col_count):
        t = (g.text_at(occ, 0, c) or "").strip().lower()
        if t.startswith("instruction"):
            instruction_col = c
        elif t.startswith("writing"):
            writing_col = c
    out = {}
    for c in range(g.col_count):
        metric = (g.text_at(occ, 1, c) or "").strip()
        if not metric:
            continue
        if writing_col is not None and c >= max(0, writing_col - 1):
            grp = "WritingQuality"
        elif instruction_col is not None:
            grp = "InstructionFollowing"
        else:
            grp = ""
        out[(grp, metric)] = c
    return out


def _find_col(cm, metric, group=None):
    for (grp, met), c in cm.items():
        if met != metric:
            continue
        if group is None or group.lower() in grp.lower():
            return c
    return None


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("创意写作", "Fiction", "Lyrics", "Writing Style", "Classical Poetry",
                                "General Narrative", "Creative Writing", "指令遵循", "写作质量")):
        return None
    g = _grid(item.get("file"))
    if g is None:
        return None
    q = item.get("question") or ""
    if "表头行结构" in q:
        # 固定 14 列 Cell schema 已删除；结构由 Grid 表头树生成。
        return None
    if "PE 最低" in q:
        return None
    if "指令遵循 DS% 低于 30%" in q:
        cm = _colmap(g)
        c = _find_col(cm, "DS%", "Instruction")
        out = []
        if c is not None:
            for r in range(2, g.row_count):
                v = _num(g.text_at(g.occupancy(), r, c))
                if v is not None and v < 30:
                    out.append((g.text_at(g.occupancy(), r, 0) or "").strip())
        return {"value": out[0] if len(out) == 1 else out, "trace": []}
    if "Fiction" in q and "DS win" in q and "Gem win" in q:
        r = _row(g, "Fiction")
        cm = _colmap(g)
        ca, cb = _find_col(cm, "DS", "Writing"), _find_col(cm, "Gem", "Writing")
        a = _num(g.text_at(g.occupancy(), r, ca)) if ca is not None else None
        b = _num(g.text_at(g.occupancy(), r, cb)) if cb is not None else None
        return {"value": int(a - b), "trace": []} if a is not None and b is not None else None
    if "Fan Fiction" in q and "之和" in q:
        r = _row(g, "Fan Fiction")
        cm = _colmap(g)
        ca, cb = _find_col(cm, "DS", "Instruction"), _find_col(cm, "DS", "Writing")
        a = _num(g.text_at(g.occupancy(), r, ca)) if ca is not None else None
        b = _num(g.text_at(g.occupancy(), r, cb)) if cb is not None else None
        return {"value": int(a + b), "trace": []} if a is not None and b is not None else None
    # 单子类多指标
    name = None
    for n in ("Fiction (小说故事)", "Lyrics (歌词)", "Classical Poetry (古诗文)",
              "Writing Style (文笔)", "General Narrative (泛记叙文)",
              "Creative Writing (创意写作)"):
        if n.split(" (")[0].lower() in q.lower():
            name = n.split(" (")[0]
            break
    if name:
        r = _row(g, name)
        if r is None:
            return None
        writing = "写作质量" in q
        cm = _colmap(g)
        grp = "Writing" if writing else "Instruction"
        if "DS/Gem/Tie" in q:
            cs = [_find_col(cm, m, grp) for m in ("DS", "Gem", "Tie")]
            return {"value": [re.sub(r"\.0$", "", (g.text_at(g.occupancy(), r, c) or "").strip())
                              for c in cs if c is not None], "trace": []}
        if "DS%" in q:
            c = _find_col(cm, "DS%", grp)
        elif "Gem%" in q:
            c = _find_col(cm, "Gem%", grp)
        elif "Tie%" in q:
            c = _find_col(cm, "Tie%", grp)
        elif q.rstrip().endswith("的 #。"):
            c = _find_col(cm, "#", grp)
        else:
            return None
        if c is None:
            return None
        return {"value": (g.text_at(g.occupancy(), r, c) or "").strip(), "trace": []}
    return None
