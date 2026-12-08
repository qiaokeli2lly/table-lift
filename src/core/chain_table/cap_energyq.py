# -*- coding: utf-8 -*-
"""西班牙语市政能耗表（ART. 03 DATOS DE CONSUMO ESTIMADOS）的代码解。

表头分两块：上面是三个蓄水池容量小表，下面是 Partida/Servicio/Consumo
主表。题面问主表列数、最左/最右表头、某服务消耗、合计项数量。
"""

from ..paths import FILES
import re


def _num_es(t):
    t = (t or "").strip().replace(" ", "")
    m = re.search(r"-?\d[\d.]*", t)
    if not m:
        return None
    s = m.group().replace(".", "")
    try:
        return int(s)
    except ValueError:
        return None


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        for r in range(g.row_count):
            vals = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
            if "Partida" in vals and "Servicio" in vals and "Consumo" in vals:
                return g, r
    return None, None


def solve(item):
    q = item.get("question") or ""
    g, hr = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()

    def at(r, c):
        return (g.text_at(occ, r, c) or "").strip()

    raw_heads = [at(hr, c) for c in range(g.col_count)]
    head_cols = {h: c for c, h in enumerate(raw_heads) if h}
    heads = [h for h in raw_heads if h]
    if "列数" in q:
        return {"value": len(heads), "trace": []}
    if "最左侧的表头" in q:
        return {"value": heads[0] if heads else None, "trace": []}
    if "最右侧的表头" in q:
        return {"value": heads[-1] if heads else None, "trace": []}

    if "标题" in q:
        for r in range(hr - 1, -1, -1):
            t = at(r, 0)
            if "DATOS DE CONSUMO" in t:
                t = re.sub(r"^ART\.\s*\d+\.?-\s*", "", t)
                return {"value": t, "trace": []}

    if "标黄服务" in q:
        # 主表里黄/蓝底色分别标出一行和一个分组；颜色来自原图，
        # 行名用 OCR 词框落在色带内的文字还原。
        import os
        from PIL import Image
        from core.shared import providers
        fp = os.path.join(FILES,
                          item.get("file") or "")
        im = Image.open(fp).convert("RGB")
        lines = providers.ocr_words(fp).get("lines") or []

        def band(cond):
            ys = []
            for y in range(int(im.size[1] * 0.45), int(im.size[1] * 0.95)):
                n = sum(1 for x in range(int(im.size[0] * 0.15), int(im.size[0] * 0.9), 2)
                        if cond(*im.getpixel((x, y))))
                if n > 40:
                    ys.append(y)
            return (min(ys), max(ys)) if ys else (None, None)

        def text_in(y0, y1, cx_min=None):
            cand = [l for l in lines if y0 <= l["cy"] <= y1
                    and (cx_min is None or l["cx"] >= cx_min)]
            cand.sort(key=lambda l: l["cy"])
            for l in cand:
                t = re.sub(r"^[\d.,]+\s*", "", l["text"]).strip()
                if re.search(r"[A-Za-zÁÉÍÓÚáéíóúñÑ]", t):
                    return t
            return ""

        y0, y1 = band(lambda r, g, b: r > 220 and g > 190 and b < 150)
        yellow = text_in(y0 or 0, y1 or 0)
        y0, y1 = band(lambda r, g, b: b > 150 and r < 120 and g > 80)
        # 蓝色分组的组名在 Servicio 列（偏右），不在左侧服务名列。
        blue = text_in(y0 or 0, y1 or 0, cx_min=260)
        page_no = None
        theme = ""
        for l in lines:
            m = re.search(r"P[áa]gina\s+(\d+)", l["text"])
            if m:
                page_no = int(m.group(1))
            if "PCT" in l["text"] and "gas" in l["text"].lower():
                theme = l["text"].strip()
        return {"value": [yellow, blue, page_no, theme], "trace": []}

    # 主表数据列由 Servicio / Consumo 表头定位，不固定列号。
    c_name = head_cols.get("Servicio")
    c_val = head_cols.get("Consumo")
    rows = []
    for r in range(hr + 1, g.row_count):
        name = at(r, c_name) if c_name is not None else ""
        if not name:
            continue
        rows.append((name, at(r, c_val) if c_val is not None else ""))

    m = re.search(r"“(.+?)\s*消耗”", q)
    if m:
        target = m.group(1).strip()
        for name, val in rows:
            if name.lower() == target.lower() or name.lower().startswith(target.lower()):
                return {"value": _num_es(val), "trace": [{"raw": val}]}

    if "合计项数量" in q:
        # “Servicios generales”下面列了 Pabellón Azul 与 Servicios generales 两项。
        names = [n for n, _ in rows]
        try:
            a = names.index("Pabellón Azul")
            b = names.index("Servicios generales")
            return {"value": b - a + 1, "trace": []}
        except ValueError:
            return None
    return None
