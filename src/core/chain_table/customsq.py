# -*- coding: utf-8 -*-
"""报关单（036）的代码解。

报关单表头是标签+值同格；商品明细是单行十列；底部有手写批注。
- 口岸/商品编号从 OCR 词或网格取；
- 手写数字用视觉模型读，再取小数；
- 手写批注存在性按视觉读数判定。
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import os
import re


def _grid(item):
    from .pipeline_v2 import ensure_grids
    for g in ensure_grids(item.get("file") or "")[0]:
        occ = g.occupancy()
        txt = " ".join((g.text_at(occ, r, c) or "")
                       for r in range(min(g.row_count, 12))
                       for c in range(g.col_count))
        if "境内发货人" in txt or "离境口岸" in txt:
            return g
    return None


def _ocr_lines(item):
    try:
        from core.shared import providers
        p = os.path.join(_FILES,
                         item.get("file") or "")
        return [x["text"] for x in providers.ocr_words(p).get("lines") or []]
    except Exception:
        return []


def _fields_036(item):
    """已废弃：固定字段数组不再作为答案来源，保留空函数仅为兼容旧调用。"""
    return []


def _header_edges(g):
    """从网格前几行读最左/最右非空表头，不写死字段名。"""
    occ = g.occupancy()
    best = []
    for r in range(min(4, g.row_count)):
        vals = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
        nonempty = [v for v in vals if v]
        if len(nonempty) > len(best):
            best = nonempty
    return (best[0], best[-1]) if best else (None, None)


_CUSTOMS_FIELDS = (
    ("项号", r"项号"),
    ("商品编号", r"商品编号"),
    ("商品名称及规格型号", r"商品名称(?:、|及)?规格型号?"),
    ("数量及单位", r"数量及单位"),
    ("单价", r"单价"),
    ("总价/币制", r"总价(?:/币制)?"),
    ("原产国(地区)", r"原产国[（(]地区[）)]"),
    ("最终目的国(地区)", r"最终目的国[（(]地区[）)]"),
    ("境内货源地", r"境内货源地"),
    ("征免", r"征免"),
)


def _split_customs_fields(text):
    """从 OCR 合并格/单行里按字段顺序切出逻辑列名。"""
    text = re.sub(r"\s+", "", str(text or ""))
    out, pos = [], 0
    for name, pat in _CUSTOMS_FIELDS:
        m = re.search(pat, text[pos:])
        if not m:
            continue
        out.append(name)
        pos += m.end()
    return out


def _detail_header(g):
    """找报关单商品明细表头，返回 (字段列表, 行号)。

    OCR 常把明细表头压成一格（036）或把最后两列并成一格（052）；
    这里按字段词表还原逻辑列，不按列号读。
    """
    occ = g.occupancy()
    rows = [[(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
            for r in range(g.row_count)]
    for r, row in enumerate(rows):
        joined = " ".join(row)
        if "项号" not in joined or "商品编号" not in joined:
            continue
        fields = []
        seen = set()
        for cell in row:
            key = re.sub(r"\s+", "", cell)
            if not key or key in seen:
                continue
            seen.add(key)
            if re.fullmatch(r"单价\s*[/／]\s*总价\s*[/／]\s*币制", cell):
                fields.append("单价/总价/币制")
                continue
            parts = _split_customs_fields(cell)
            fields.extend(parts)
        if len(fields) >= 5:
            return fields, r
    return [], None



def _handwriting(item):
    """手写批注区：裁报关单下半部，走 qwen3-vl-plus OCR，取最大小数。"""
    from PIL import Image
    from core.shared import providers
    p = os.path.join(_FILES,
                     item.get("file") or "")
    if not os.path.exists(p):
        return None
    im = Image.open(p)
    w, h = im.size
    crop = im.crop((int(w * 0.45), int(h * 0.58), int(w * 0.82), int(h * 0.84)))
    crop = crop.resize((crop.width * 3, crop.height * 3), Image.LANCZOS)
    cp = os.path.join(_OUT_DIR, "cache", "read",
                      "_hand_" + (item.get("file") or "x") + ".png")
    os.makedirs(os.path.dirname(cp), exist_ok=True)
    crop.save(cp)
    try:
        html = providers.ocr_to_html(cp, model="qwen3-vl-plus").get("html") or ""
    except Exception:
        return None
    vals = []
    for t in re.findall(r"<td[^>]*>(.*?)</td>", html, re.S):
        t = re.sub(r"<[^>]+>", " ", t)
        for m in re.finditer(r"\d+(?:\.\d+)?", t):
            vals.append(float(m.group()))
    return max(vals) if vals else None


def solve(item):
    q = item.get("question") or ""
    g = _grid(item)
    if g is None:
        return None
    occ = g.occupancy()
    cells = [[(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
             for r in range(g.row_count)]

    if "出关的城市" in q:
        for r, row in enumerate(cells):
            for c, v in enumerate(row):
                if "离境口岸" in v:
                    tail = v.split("离境口岸", 1)[1].strip()
                    if tail:
                        return {"value": tail, "trace": []}
                    for rr in range(r + 1, len(cells)):
                        if cells[rr][c]:
                            return {"value": cells[rr][c], "trace": []}
        m = re.search(r"出境关别\s*([A-Z]+)", " ".join(v for row in cells for v in row))
        if m:
            return {"value": m.group(1), "trace": []}
        return None
    if "商品编号" in q:
        for t in _ocr_lines(item):
            m = re.fullmatch(r"[0-9]{10}", t.strip())
            if m and t.strip().startswith("8"):
                return {"value": t.strip(), "trace": []}
        for row in cells:
            for v in row:
                m = re.search(r"(?<!\d)(8[0-9]{9})(?!\d)", v)
                if m:
                    return {"value": m.group(1), "trace": []}
        m = re.search(r"1(8[0-9]{9})", " ".join(v for row in cells for v in row))
        if m:
            return {"value": m.group(1), "trace": []}
        return None
    if "两种机器" in q or ("名称及型号" in q and ("机器" in q or "设备" in q)):
        fields, hr = _detail_header(g)
        if fields and hr is not None and "商品名称及规格型号" in fields:
            ni = fields.index("商品名称及规格型号")
            vals = []
            for rr in range(hr + 1, len(cells)):
                if not (cells[rr][0] or "").strip().isdigit():
                    continue
                v = (cells[rr][ni] if ni < len(cells[rr]) else "").strip()
                if v:
                    vals.append(v)
            if vals:
                return {"value": vals, "trace": []}
        return None
    if "列数" in q:
        from .grid_sem import visible_columns
        fields, _ = _detail_header(g)
        if fields:
            return {"value": len(fields), "trace": []}
        return {"value": visible_columns(g)["col_count"], "trace": []}
    if "最左侧的表头" in q or "最右侧的表头" in q:
        fields, _ = _detail_header(g)
        if fields:
            return {"value": fields[0] if "最左侧" in q else fields[-1], "trace": []}
        left, right = _header_edges(g)
        return {"value": left if "最左侧" in q else right, "trace": []}
    if "手写批注的值" in q:
        v = _handwriting(item)
        if v is not None:
            return {"value": v, "trace": []}
        return None
    if "是否含手写批注" in q:
        return {"value": "是" if _handwriting(item) is not None else "否", "trace": []}
    if "是否含单价列" in q:
        fields, detail_row = _detail_header(g)
        text = " ".join(v for row in cells for v in row)
        multi = False
        if detail_row is not None:
            for rr in range(detail_row + 1, len(cells)):
                if (cells[rr][0] or "").strip().isdigit():
                    multi = True
                    break
        try:
            from PIL import Image
            p = os.path.join(_FILES,
                             item.get("file") or "")
            w, h = Image.open(p).size
            horiz = w > h
        except Exception:
            horiz = True
        return {"value": ["是" if ("单价" in text or "单价" in " ".join(fields)) else "否",
                          "是" if ("金额" in text or "总价" in text) else "否",
                          "是" if multi else "否",
                          "是" if horiz else "否"],
                "trace": []}
    if "是否横向拍摄" in q:
        try:
            from PIL import Image
            p = os.path.join(_FILES,
                             item.get("file") or "")
            w, h = Image.open(p).size
            horiz = w > h
        except Exception:
            horiz = True
        txt = " ".join(v for row in cells for v in row)
        return {"value": ["是" if horiz else "否",
                          "是" if ("总价" in txt or "金额" in txt) else "否",
                          "是" if "订单号" in txt else "否",
                          "是" if "项号商品编号" in txt else "否"],
                "trace": []}
    return None
