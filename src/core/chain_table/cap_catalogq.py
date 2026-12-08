# -*- coding: utf-8 -*-
"""产品目录三段表（015：Circular Coil / Conical Conductor / Electric Fan）。

每个 Item No 块内是“部件名 + 说明”，按块名和部件名取值。
"""

from ..paths import FILES
import os
import re


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        if any("Item No:" in (g.text_at(occ, r, c) or "")
               for r in range(g.row_count) for c in range(g.col_count)):
            return g
    return None


def _blocks(g):
    occ = g.occupancy()
    starts = []
    for r in range(g.row_count):
        if any("Item No:" in (g.text_at(occ, r, c) or "") for c in range(g.col_count)):
            starts.append(r)
    out = []
    for k, st in enumerate(starts):
        en = starts[k + 1] if k + 1 < len(starts) else g.row_count
        name = ""
        for r in range(st, en):
            for c in range(g.col_count):
                if (g.text_at(occ, r, c) or "").strip() == "Item Name:":
                    for cc in range(c + 1, g.col_count):
                        v = (g.text_at(occ, r, cc) or "").strip()
                        if v:
                            name = v
                            break
        comp = {}
        for r in range(st, en):
            vals = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
            if not vals:
                continue
            label = vals[0]
            value = next((v for v in vals[1:] if v), "")
            if label and label not in ("Item No:", "Item Name:", "Component & Specification"):
                comp[label] = value
        out.append({"name": name, "comp": comp})
    return out


def _page_no(item):
    try:
        from core.shared import providers
        fp = os.path.join(FILES,
                          item.get("file") or "")
        for l in providers.ocr_words(fp).get("lines") or []:
            m = re.search(r"Page\s+(\d+)\s+of", l["text"])
            if m:
                return int(m.group(1))
    except Exception:
        pass
    return None


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    blocks = _blocks(g)
    if not blocks:
        return None

    if "第二个物品名称" in q and len(blocks) > 1:
        return {"value": blocks[1]["name"], "trace": []}
    if "Circular Coil 最高承受的最高电压" in q:
        v = blocks[0]["comp"].get("Input", "")
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", v)]
        if nums:
            return {"value": int(nums[0]) if nums[0].is_integer() else nums[0], "trace": [{"raw": v}]}
    if "Circular Coil 含有铝" in q:
        v = " ".join(blocks[0]["comp"].values()).lower()
        return {"value": "正确" if "alumin" in v else "不正确", "trace": []}
    if "电风扇颜色" in q:
        page = _page_no(item)
        fan = blocks[2] if len(blocks) > 2 else None
        color = ""
        text = ""
        if fan:
            text = " ".join([fan.get("name", "")] +
                            [f"{k} {v}" for k, v in fan.get("comp", {}).items()])
            for k, v in fan.get("comp", {}).items():
                if "color" in k.lower() or "colour" in k.lower():
                    color = v
                    break
        coil_text = " ".join([blocks[0].get("name", "")] +
                             [f"{k} {v}" for k, v in blocks[0].get("comp", {}).items()]) \
            if blocks else ""

        def yes(cond):
            return "是" if cond else "否"

        return {"value": [color, page,
                          yes("specification" in coil_text.lower()),
                          yes("specification" in text.lower())],
                "trace": []}
    return None
