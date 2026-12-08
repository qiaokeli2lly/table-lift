# -*- coding: utf-8 -*-
"""股东权益变动表（005）的代码解。

主表列头形如“归属于母公司股东权益 / 其他权益工具 / 优先股”：
- 列头取最末级；同一上级只保留一次（其他权益工具）；
- “三、本年增减变动金额”行非空列 => 今年有增减变动的项目；
- “（五）专项储备”下的 1./2. 子行 => 本期提取/本期使用。
"""
import re


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        head = " ".join((g.text_at(occ, 0, c) or "") for c in range(g.col_count))
        if "股东权益合计" in head and "归属于母公司股东权益" in head:
            return g
    return None


def _leaf(path):
    parts = [p.strip() for p in (path or "").split("/") if p.strip()]
    if not parts:
        return ""
    if parts[0] == "归属于母公司股东权益":
        parts = parts[1:]
    if len(parts) > 1 and parts[0] == "其他权益工具":
        return "其他权益工具"
    return parts[0] if len(parts) == 1 else parts[-1]


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()

    def at(r, c):
        return (g.text_at(occ, r, c) or "").strip()

    if "未分配利润" in q and "各是多少" in q:
        col = None
        for c in range(g.col_count):
            if "未分配利润" in at(0, c):
                col = c
                break
        if col is not None:
            out = []
            for key in ("上年年末余额", "本年年初余额", "本年期末余额"):
                for r in range(g.row_count):
                    if key in at(r, 0):
                        m = re.search(r"-?[\d,]+(?:\.\d+)?", at(r, col))
                        if m:
                            out.append(float(m.group().replace(",", "")))
                        break
            if len(out) == 3:
                return {"value": out, "trace": []}

    if "今年有增减变动" in q:
        for r in range(g.row_count):
            if "本年增减变动" in at(r, 0):
                out = []
                for c in range(1, g.col_count):
                    if at(r, c):
                        leaf = _leaf(at(0, c))
                        if leaf and leaf not in out:
                            out.append(leaf)
                if out:
                    return {"value": out, "trace": []}

    if "专项储备" in q and "变动" in q:
        start = None
        for r in range(g.row_count):
            if "专项储备" in at(r, 0):
                start = r
                break
        if start is not None:
            out = []
            for r in range(start + 1, g.row_count):
                label = at(r, 0)
                if not label or not re.match(r"^[（(]?[一二三四五六七八九十0-9]", label):
                    break
                if re.match(r"^\d+[．.、]", label):
                    t = re.sub(r"^\d+[．.、]\s*", "", label)
                    if t and t not in out:
                        out.append(t)
                elif out:
                    break
            if out:
                return {"value": out, "trace": []}

    if "归属母公司股东权益" in q and "包含" in q:
        out = []
        for c in range(1, g.col_count):
            head = at(0, c)
            if not head.startswith("归属于母公司股东权益"):
                continue
            leaf = _leaf(head)
            if leaf and leaf not in out:
                out.append(leaf)
        if out:
            return {"value": out, "trace": []}
    return None
