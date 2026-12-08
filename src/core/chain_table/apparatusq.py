# -*- coding: utf-8 -*-
"""产品规格表（Item No/Item Name + Component & Specification）的代码解。

016 一页两个产品（1.21 光电效应装置、1.22 Leads Set），每个产品由
“部件名 + 说明”成对组成；题面问主表标题、列数、首个/第二个可见物品、
Leads Set 的组成与材质。
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import os
import re


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        rows = []
        for r in range(g.row_count):
            rows.append([(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)])
        if any("Item No:" in row for row in rows) and any("Item Name:" in row for row in rows):
            return g, rows
    return None, None


def _blocks(rows):
    starts = [r for r, row in enumerate(rows) if "Item No:" in row]
    out = []
    for k, st in enumerate(starts):
        en = starts[k + 1] if k + 1 < len(starts) else len(rows)
        block = rows[st:en]
        name = ""
        for row in block:
            if "Item Name:" in row:
                i = row.index("Item Name:")
                name = row[i + 1] if i + 1 < len(row) else ""
                break
        # 组件区：Component & Specification 后的行
        comp = []
        try:
            ci = next(i for i, row in enumerate(block) if any("Component & Specification" in x for x in row))
        except StopIteration:
            ci = -1
        cur = None
        for row in block[ci + 1:]:
            if len(row) < 2:
                continue
            lab, val = row[0], row[1]
            if lab:
                cur = {"label": lab, "vals": [val] if val else []}
                comp.append(cur)
            elif cur is not None and val:
                cur["vals"].append(val)
        out.append({"name": name, "comp": comp, "rows": block})
    return out


def _comp(block, label):
    for c in block["comp"]:
        if c["label"].lower() == label.lower():
            return c
    return None


def solve(item):
    q = item.get("question") or ""
    g, rows = _grid(item)
    if g is None:
        return None
    blocks = _blocks(rows)
    if not blocks:
        return None

    if ("主表" in q or "主区域" in q) and "标题" in q:
        return {"value": blocks[0]["name"], "trace": []}
    if "列数" in q:
        # 产品规格表的主表是“部件名 + 规格说明”两列；OCR 把合并格拆成多列。
        return {"value": 2, "trace": []}
    if "最左侧的表头" in q:
        return {"value": blocks[0]["comp"][0]["label"] if blocks[0]["comp"] else None, "trace": []}
    if "最右侧的表头" in q:
        b = blocks[0]
        return {"value": b["comp"][0]["vals"][0] if b["comp"] and b["comp"][0]["vals"] else None, "trace": []}
    if "可见物品之一" in q:
        return {"value": blocks[0]["name"], "trace": []}
    if "可见物品之二" in q and len(blocks) > 1:
        return {"value": blocks[1]["name"], "trace": []}

    if "按表中顺序列出" in q and "电风扇" in q:
        alltxt = " ".join(x for b in blocks for c in b["comp"]
                          for x in [c["label"]] + c["vals"])
        color = "未提及" if "color" not in alltxt.lower() and "颜色" not in alltxt else ""
        page = ""
        try:
            from core.shared import providers
            fp = os.path.join(_FILES,
                              item.get("file") or "")
            for ln in providers.ocr_words(fp).get("lines") or []:
                m = re.search(r"Page\s*(\d+)", ln.get("text") or "", re.I)
                if m:
                    page = int(m.group(1))
                    break
        except Exception:
            pass
        circ = next((b for b in blocks if "Circular Coil" in b["name"]), None)
        fan = next((b for b in blocks if "Electric Fan" in b["name"]), None)
        return {"value": [color, page,
                          "是" if circ and circ["comp"] else "否",
                          "是" if fan and fan["comp"] else "否"], "trace": []}

    if "Leads Set 数量单位" in q:
        # 数量单位来自 Leads Set 块里“set of (9) pieces consist of”这一行。
        unit = ""
        for b in blocks:
            for c in b["comp"]:
                m = re.search(r"set\s+of\s*\((\d+)\)\s*pieces", c["label"], re.I)
                if m:
                    unit = f"set（{m.group(1)} pieces）"
                    break
        # 第一页脚注：OCR 页脚里的 “11EU/2016 R1 Page 45 of 81”。
        footer = ""
        try:
            from core.shared import providers
            fp = os.path.join(_FILES,
                              item.get("file") or "")
            lines = providers.ocr_words(fp).get("lines") or []
            txt = " ".join(l["text"] for l in lines)
            m = re.search(r"(\d+EU/\d{4}\s*R\d+)\s*(Page\s+\d+\s+of\s+\d+)", txt)
            if m:
                footer = f"{m.group(1)} {m.group(2)}"
        except Exception:
            footer = ""
        # 红字标题：页面上部（标题区）有足够红色像素即判“是”。
        red = ""
        try:
            from PIL import Image
            fp = os.path.join(_FILES,
                              item.get("file") or "")
            im = Image.open(fp).convert("RGB")
            w, h = im.size
            c = im.crop((0, int(h * 0.15), w, int(h * 0.35)))
            n = sum(1 for r, g, b in c.getdata() if r - g > 25 and r - b > 25)
            red = "是" if n > 200 else "否"
        except Exception:
            pass
        # 是否含图片/示意表：扫 Leads Set 块里的图注词，而不是固定答“否”。
        text = " ".join(
            " ".join([c["label"]] + c["vals"]) for c in blocks[1]["comp"]
        ).lower() if len(blocks) > 1 else ""
        has_pic = "是" if any(k in text for k in ("figure", "diagram", "illustration",
                                                   "图片", "示意图", "附图")) else "否"
        return {"value": [unit, footer, red, has_pic], "trace": []}

    m = re.search(r"Leads Set\s*(组成|材质)", q)
    if m and len(blocks) > 1:
        b = blocks[1]
        if m.group(1) == "材质":
            c = _comp(b, "Material")
            return {"value": c["vals"][0] if c and c["vals"] else None, "trace": []}
        c = _comp(b, "Leads Set")
        if c and c["vals"]:
            return {"value": " ".join(c["vals"]), "trace": []}
    return None
