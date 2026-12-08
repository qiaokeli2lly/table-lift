# -*- coding: utf-8 -*-
"""区域重读（A 的窄口实现）：整页把表头读丢时，按水平条带重读并挑最好的一条。

只在“整页列名覆盖率 < 0.7”时启用，且要求条带结果比整页明显更好（+0.2）。
019/038/049 这类整页本来就正常的表不会被碰——评测里它们条带结果反而更差。
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import json, os

from PIL import Image

from ..shared import providers
from . import rank, resolve
from .model import build_model

DATA = _FILES
TMP = os.path.join(_OUT_DIR, "cache", "band")
PROMPT = ("把这张图片里的表格完整转成 HTML，只输出 <table>…</table>。"
          "必须保留合并关系（colspan/rowspan）。单元格只放原文，不要改写、翻译、补全。")


def _profile(img):
    import numpy as np
    a = np.asarray(img.convert("L"), dtype=np.uint8)
    return (a < 160).sum(axis=1)


def bands(path, min_gap=8, pad=6):
    img = Image.open(path)
    prof = _profile(img)
    h = prof.shape[0]
    thr = max(2, int(prof.max() * 0.02))
    on = prof > thr
    out, start, gap = [], None, 0
    for y in range(h):
        if on[y]:
            if start is None:
                start = y
            gap = 0
        elif start is not None:
            gap += 1
            if gap >= min_gap:
                out.append((max(0, start - pad), min(h, y - gap + pad)))
                start, gap = None, 0
    if start is not None:
        out.append((max(0, start - pad), h))
    return [b for b in out if b[1] - b[0] >= 20]


def _read_band(path, y0, y1, scale=2):
    img = Image.open(path)
    crop = img.crop((0, y0, img.width, y1))
    crop = crop.resize((int(crop.width * scale), int(crop.height * scale)), Image.LANCZOS)
    os.makedirs(TMP, exist_ok=True)
    p = os.path.join(TMP, "b_%d_%d.png" % (y0, y1))
    if not os.path.exists(p):
        crop.save(p)
    r = providers.vl_call(p, prompt=PROMPT, max_tokens=4096)
    if not r.get("ok"):
        return None
    html = providers.extract_html(r.get("text") or "")
    if not html:
        return None
    gs = resolve.grids_from_html(html, source="band")
    return max(gs, key=lambda g: g.row_count * g.col_count) if gs else None


def best_grid(fname, force=False):
    """返回该文件“列名最全”的条带 Grid（可直接 replace 整页结果），失败返回 None。"""
    dst = os.path.join(TMP, fname + ".best.json")
    if os.path.exists(dst) and not force:
        try:
            d = json.load(open(dst, encoding="utf-8"))
        except Exception:
            d = {}
        if d.get("ok") and d.get("html"):
            gs = resolve.grids_from_html(d["html"], source="band")
            return max(gs, key=lambda g: g.row_count * g.col_count) if gs else None
        if not d.get("ok"):
            return None
    path = os.path.join(DATA, fname)
    if not os.path.exists(path) or fname.lower().endswith(".pdf"):
        return None
    best, best_r, best_html = None, -1.0, ""
    for y0, y1 in bands(path)[:10]:
        g = _read_band(path, y0, y1)
        if g is None or g.row_count < 3:
            continue
        r = rank.named_rate(build_model(g))
        if r > best_r:
            best, best_r = g, r
    if best is None:
        json.dump({"ok": False}, open(dst, "w", encoding="utf-8"))
        return None
    d = {"ok": True, "rate": round(best_r, 2), "rows": best.row_count,
         "cols": best.col_count}
    json.dump(d, open(dst, "w", encoding="utf-8"), ensure_ascii=False)
    return best
