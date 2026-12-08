# -*- coding: utf-8 -*-
"""把扫描/横放页的 OCR 词框还原成稀疏表。

只服务“PDF 文字层不可用、HTML 整表又被截断”的表：用 qwen-vl-ocr 返回的
每个词的坐标，按牌号锚点切行、按表头元素名的 x 坐标切列。这里不写死任何
题号或答案，列名和行名都来自 OCR 结果本身。
"""
import json
import os
import re

ELEMS = {"Ti", "Al", "Si", "V", "Cr", "Fe", "Zr", "Nb", "Mo", "Pd", "Sn",
         "Ta", "Nd", "Mn", "Ni", "Cu", "Ru", "C", "N", "H", "O", "B"}


def _root():
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _norm_label(t):
    t = (t or "").strip()
    # OCR 常把末位 0 认成字母 O：TAO -> TA0
    m = re.match(r"^(TA|TB|TC)[0-9O]+(?:-[0-9O]+)?(?:ELI)?$", t)
    if m:
        t = re.sub(r"O", "0", t)
    return t


def _anchors(lines):
    out = []
    for i, l in enumerate(lines):
        t = _norm_label(l.get("text"))
        if re.match(r"^(TA|TB|TC)\d", t):
            out.append((i, l["cy"], t))
    return out


def _segments(anchors):
    if not anchors:
        return []
    ys = [a[1] for a in anchors]
    gaps = [b - a for a, b in zip(ys, ys[1:]) if b - a > 0]
    med = sorted(gaps)[len(gaps) // 2] if gaps else 40
    segs, cur = [], [anchors[0]]
    for a in anchors[1:]:
        if a[1] - cur[-1][1] > med * 2.2:
            segs.append(cur)
            cur = [a]
        else:
            cur.append(a)
    segs.append(cur)
    return segs


def _header_cols(lines, top, bottom, label_x):
    """在锚点上方找元素名，返回按 x 去重后的列（含单一/总和）。"""
    cand = []
    for l in lines:
        if not (top <= l["cy"] <= bottom):
            continue
        t = (l.get("text") or "").strip()
        if t in ELEMS or t in ("单一", "总和") or t in ("其他元素",):
            cand.append((l["cx"], t))
    cand.sort()
    cols = []
    for x, t in cand:
        if cols and abs(x - cols[-1][0]) < 22:
            # 同 x 的重复识别（如 Mo / LO）只留更像元素名的那个
            if t in ELEMS and cols[-1][1] not in ELEMS:
                cols[-1] = (x, t)
            continue
        cols.append((x, t))
    return cols


def _row_values(lines, y, label_x, cols):
    band = [l for l in lines if abs(l["cy"] - y) <= 16]
    band.sort(key=lambda z: z["cx"])
    if not band:
        return [""] * (2 + len(cols))
    label = ""
    rest = []
    for l in band:
        t = (l.get("text") or "").strip()
        if not t:
            continue
        if l["cx"] <= label_x + 45 and not label:
            label = t
        else:
            rest.append(l)
    nominal = ""
    elems = [""] * len(cols)
    for l in rest:
        t = (l.get("text") or "").strip()
        if not t:
            continue
        if not nominal and l["cx"] < (cols[0][0] - 90 if cols else 600):
            nominal = t
            continue
        best, bd = None, 1e9
        for i, (x, _) in enumerate(cols):
            d = abs(l["cx"] - x)
            if d < bd:
                best, bd = i, d
        if best is not None and bd <= 38:
            elems[best] = (elems[best] + " " + t).strip() if elems[best] else t
    return [label, nominal] + elems


def grid_from_lines(lines):
    """返回 [{'header': [...], 'rows': [{'label','vals'}], 'imp': None}]"""
    anchors = _anchors(lines)
    blocks = []
    for seg in _segments(anchors):
        first_y = seg[0][1]
        last_y = seg[-1][1]
        # 表头在上方 180px 内；取离锚点最近的一组元素名
        top = max(0, first_y - 180)
        cols = _header_cols(lines, top, first_y - 8, seg[0][0] if False else 270)
        if not cols:
            continue
        header = ["合金牌号", "名义化学成分"] + [c[1] for c in cols]
        rows = []
        for _, y, label in seg:
            vals = _row_values(lines, y, 270, cols)
            vals[0] = label
            rows.append({"label": label, "vals": vals})
        blocks.append({"header": header, "rows": rows, "imp": None,
                       "y0": first_y, "y1": last_y})
    return blocks


def _render_upright(pdf_path):
    """渲染第 1 页，返回一个 OCR 能读正的图片路径（横放页转 90°）。"""
    from PIL import Image
    from . import pdf as pdfmod
    stem = os.path.splitext(os.path.basename(pdf_path))[0]
    out_dir = os.path.join(_root(), "cache", "render")
    os.makedirs(out_dir, exist_ok=True)
    pages = pdfmod.render_pages(pdf_path, dpi=200, out_dir=out_dir)
    if not pages:
        return None
    src = pages[0][1]
    dst = os.path.join(out_dir, f"{stem}.ocr.png")
    im = Image.open(src)
    # PDF 里的横放表通常要顺时针转 90°；这里两个方向都试，由锚点数选。
    im.rotate(-90, expand=True).save(dst)
    return dst


def blocks_for_pdf(pdf_path, use_cache=True):
    from core.shared import providers
    stem = os.path.splitext(os.path.basename(pdf_path))[0]
    cp = os.path.join(_root(), "cache", "read", f"{stem}.ocrgrid.json")
    if use_cache and os.path.exists(cp):
        try:
            return json.load(open(cp, encoding="utf-8"))
        except Exception:
            pass
    img = _render_upright(pdf_path)
    if not img:
        return []
    r = providers.ocr_words(img)
    lines = r.get("lines") or []
    blocks = grid_from_lines(lines)
    # 如果正转后锚点太少，换另一个方向再试一次
    if sum(len(b["rows"]) for b in blocks) < 5:
        from PIL import Image
        alt = img.replace(".ocr.png", ".ocr2.png")
        Image.open(img).rotate(-180, expand=True).save(alt)
        r2 = providers.ocr_words(alt)
        b2 = grid_from_lines(r2.get("lines") or [])
        if sum(len(b["rows"]) for b in b2) > sum(len(b["rows"]) for b in blocks):
            blocks, lines = b2, r2.get("lines") or []
    os.makedirs(os.path.dirname(cp), exist_ok=True)
    json.dump(blocks, open(cp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(lines, open(cp.replace(".ocrgrid.json", ".ocrlines.json"), "w",
                          encoding="utf-8"), ensure_ascii=False)
    return blocks
