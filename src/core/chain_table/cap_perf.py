# -*- coding: utf-8 -*-
"""通用双指标组性能表能力（原 `perfq` 上移）。

版式：Subjects | Mask | 指标组1 A/B/C | 指标组2 A/B/C，
同一页上下两张表（Contact area/Maximum force、Peak pressure/Maximum mean pressure）。
原图字小，先把图放大 4 倍再走 qwen3-vl-plus OCR 成 HTML，解析两级表头；
按“组别 + Total/M1.. + 指标组 + A/B/C”定位数值。
"""

from ..paths import FILES, READ_CACHE
import html as _htmlmod
import os
import re

_CACHE = READ_CACHE


def _doc(item):
    """读取该文件的 OCR HTML：优先复用任意已有 OCR 缓存，否则按图像尺寸自适应放大。"""
    fname = item.get("file") or ""
    stem = os.path.splitext(fname)[0]
    try:
        for name in sorted(os.listdir(_CACHE)):
            if name.startswith(stem) and name.endswith(".html"):
                return open(os.path.join(_CACHE, name), encoding="utf-8").read()
    except Exception:
        pass
    from PIL import Image
    from core.shared import providers
    src = os.path.join(FILES, fname)
    im = Image.open(src)
    factor = max(2, min(6, int(2400 / max(1, min(im.width, im.height)))))
    im = im.resize((im.width * factor, im.height * factor), Image.LANCZOS)
    up = os.path.join(_CACHE, f"{stem}.x{factor}.png")
    im.save(up)
    r = providers.ocr_to_html(up, model="qwen3-vl-plus")
    txt = r.get("html") or ""
    os.makedirs(_CACHE, exist_ok=True)
    open(os.path.join(_CACHE, f"{stem}.x{factor}.html"), "w", encoding="utf-8").write(txt)
    return txt


def _cells(row):
    out = []
    for m in re.finditer(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S):
        t = re.sub(r"<[^>]+>", " ", m.group(1))
        out.append(_htmlmod.unescape(re.sub(r"\s+", " ", t)).strip())
    return out


def _blocks(txt):
    rows = [_cells(r) for r in re.findall(r"<tr[^>]*>(.*?)</tr>", txt, re.S)]
    blocks, cur = [], None
    for vals in rows:
        joined = " ".join(vals)
        if "Subjects" in joined and "Mask" in joined:
            metrics = [v for v in vals if v and v not in ("Subjects", "Mask")
                       and not re.fullmatch(r"[ABC]", v)]
            cur = {"metrics": metrics[:2], "rows": [], "subjects": []}
            blocks.append(cur)
        elif cur is not None and len(vals) >= 8 and not re.fullmatch(r"[ABC]", vals[2] if len(vals) > 2 else ""):
            cur["rows"].append(vals)
    for b in blocks:
        subj = ""
        for vals in b["rows"]:
            if vals[0]:
                subj = vals[0]
            vals[0] = subj
    return blocks


def _block_for(blocks, metric):
    key = metric.lower()
    for b in blocks:
        if any(key in (m or "").lower() for m in b["metrics"]):
            return b
    return None


def _row(block, subject, mask):
    for vals in block["rows"]:
        if vals[0].lower() == subject.lower() and vals[1].lower() == mask.lower():
            return vals
    return None


def _get(block, subject, mask, group, letter):
    vals = _row(block, subject, mask)
    if not vals:
        return None
    idx = 2 + 3 * group + "ABC".index(letter)
    return vals[idx].replace("+", "±") if idx < len(vals) else None


def solve(item):
    q = item.get("question") or ""
    txt = _doc(item)
    blocks = _blocks(txt)
    if not blocks:
        return None

    letters = sorted(set(re.findall(r">\s*([ABC])\s*<", txt)))
    if "列数" in q:
        return {"value": 2 + len(letters or ["A", "B", "C"]), "trace": []}
    if "最右侧的表头" in q:
        return {"value": (letters or ["A", "B", "C"])[-1], "trace": []}

    # “Young total contact area A，B, C 哪组最大？”（题干也可能用“年轻人/老年人”）
    if "哪组最大" in q:
        metric = "contact area" if "contact area" in q.lower() else "peak pressure"
        subj = "Elderly" if ("Elderly" in q or "老年人" in q) else "Young"
        b = _block_for(blocks, metric)
        if b:
            vals = {L: _get(b, subj, "Total", 0, L) for L in "ABC"}
            nums = {k: float(re.match(r"[\d.]+", v).group()) for k, v in vals.items() if v}
            if nums:
                return {"value": max(nums, key=nums.get), "trace": []}

    m = re.search(r"(Young|Elderly|年轻人|老年人)\s+total\s+(.+?)\s+[ABCＡ]，?\s*[ABCＢ],?\s*[ABCＣ]?\s*哪组最大", q, re.I)
    if m:
        subj, metric = m.group(1), m.group(2)
        subj = {"年轻人": "Young", "老年人": "Elderly"}.get(subj, subj)
        b = _block_for(blocks, metric)
        if b:
            vals = {L: _get(b, subj, "Total", 0, L) for L in "ABC"}
            nums = {k: float(re.match(r"[\d.]+", v).group()) for k, v in vals.items() if v}
            if nums:
                return {"value": max(nums, key=nums.get), "trace": []}

    # “请提取‘Young total contact area A’对应的值”
    m = re.search(r"“(.+?)”对应的值", q)
    if m:
        key = m.group(1)
        mm = re.match(r"(Young|Elderly)\s+total\s+(.+?)\s+([ABC])$", key, re.I)
        if mm:
            subj, metric, letter = mm.group(1), mm.group(2), mm.group(3)
            b = _block_for(blocks, metric)
            if b:
                group = 0 if metric.lower() in (b["metrics"][0] or "").lower() else 1
                v = _get(b, subj, "Total", group, letter)
                if v:
                    return {"value": v, "trace": []}

    # “请按表中顺序列出：Elderly total peak pressure C、分组数量、面罩类别数量、指标区块数量”
    if "分组数量" in q and "面罩类别数量" in q:
        ask = q.split("：")[-1] if "：" in q else q
        m = re.search(r"(.+?)、分组数量", ask)
        v = None
        if m:
            mm = re.match(r"(Young|Elderly)\s+total\s+(.+?)\s+([ABC])$", m.group(1).strip(), re.I)
            if mm:
                b = _block_for(blocks, mm.group(2))
                if b:
                    group = 0 if mm.group(2).lower() in (b["metrics"][0] or "").lower() else 1
                    v = _get(b, mm.group(1), "Total", group, mm.group(3))
        if v:
            subjects = sorted({r[0] for b in blocks for r in b["rows"] if r[0]})
            masks = sorted({r[1] for b in blocks for r in b["rows"] if r[1]})
            return {"value": [v, len(subjects), len(masks), sum(len(b["metrics"]) for b in blocks)],
                    "trace": []}
    return None
