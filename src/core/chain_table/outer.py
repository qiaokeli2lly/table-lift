# -*- coding: utf-8 -*-
"""表外文本（页脚/页眉/表注）：表结构读不到、但题面会问的那几行字。

做法只有一条：按位置裁一条带 → 送 OCR → 去掉表里已有的行 → 去掉纯页码。
不猜内容、不改写，OCR 返回什么就用什么。
"""
import os
import re

from ..shared import providers
from .readers.html_vl import CACHE, CACHE_MODEL

_PAGE_NO = re.compile(r"^(page\s*\d+|\d+|[-—–]\s*\d+\s*[-—–]|第\s*\d+\s*页)$", re.I)
_PAGE_TAIL = re.compile(r"\s*(page\s*\d+|第\s*\d+\s*页|[-—–]\s*\d+\s*[-—–])\s*$", re.I)


def _disk(fname):
    from .filemap import build_map
    from .runner import FILES
    m, _p, _u = build_map([fname], FILES)
    d = m.get(fname)
    return os.path.join(FILES, d) if d else None


def _strip(fname, where, frac):
    """返回该条带的原始文字行。"""
    fp = os.path.join(CACHE, "%s.outer.%s.txt" % (fname, where))
    if os.path.exists(fp):
        with open(fp, encoding="utf-8") as f:
            return [ln.strip() for ln in f if ln.strip()]
    path = _disk(fname)
    if not path or os.path.splitext(path)[1].lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        return []
    from PIL import Image
    im = Image.open(path).convert("RGB")
    w, h = im.size
    box = (0, int(h * (1 - frac)), w, h) if where == "bottom" else (0, 0, w, int(h * frac))
    out = os.path.join(CACHE, "_render_auto")
    os.makedirs(out, exist_ok=True)
    cp = os.path.join(out, "%s.%s.png" % (fname, where))
    im.crop(box).save(cp)
    r = providers.vl_call(cp, model=CACHE_MODEL,
                          prompt="只输出图中出现的文字，逐行照抄原文，不要解释、不要翻译、不要补字、不要坐标。")
    txt = (r.get("text") or "") if r.get("ok") else ""
    lines = [re.sub(r"^[\s|·•\-]+|[\s|]+$", "", ln) for ln in txt.splitlines()]
    lines = [ln for ln in lines if ln]
    with open(fp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return lines


def footer(fname, known=(), frac=0.12):
    """页脚：底部条带里、表里没有、且不是页码的行。"""
    return _pick(_strip(fname, "bottom", frac), known)


def header(fname, known=(), frac=0.12):
    return _pick(_strip(fname, "top", frac), known)


def _pick(lines, known):
    kn = re.sub(r"\s+", "", "".join(known)).lower()
    out = []
    for ln in lines:
        ln = _PAGE_TAIL.sub("", ln).strip()
        n = re.sub(r"\s+", "", ln).lower()
        if not n or _PAGE_NO.match(ln.strip()):
            continue
        if kn and n and n in kn:
            continue
        out.append(ln)
    return out
