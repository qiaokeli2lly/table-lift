# -*- coding: utf-8 -*-
"""版面清单与覆盖校验：先问“这页有几块内容区”，再核对“读出来几节”，缺的裁出来补读。

为什么要有这个模块：
  041 一页上下两张表，模型只读了第一张，工具毫无感觉——因为它只信自己给的 sections。
  人读的时候会先扫一眼整页：上面一块、下面一块，然后一块一块读。这里把这一步显式化：
  1) outline()：一次轻量调用，只要版面清单（kind + 相对 bbox + 标题），不转写内容；
  2) coverage()：清单里 table/form 的块数 vs 读到的节数，少就是“覆盖不足”；
  3) fill_missing()：把没对上的块裁出来放大单读，合并进主结果（同表去重走 read_spec 既有规则）。
  顺带保住 bbox，给“坐标级区域重读”留接口。
"""
import os
import re
import json

from PIL import Image

from ..shared import providers
from . import read_spec

TMP = os.path.join(read_spec.CACHE, "_blocks")

OUTLINE_PROMPT = """只做一件事：给这张图的版面清单。不要转写任何单元格内容。
把页面按内容区从上到下切开，每一块给：
- kind："table" 行列矩阵 / "form" 键值表单或单据 / "figure" 图或信息图 / "text" 正文段落 / "head" 标题页眉 / "foot" 页脚注释
- bbox：[x0,y0,x1,y1]，相对整图宽高的 0~1 小数，左上角是原点，必须用小数，不许用像素
- caption：该块上方最近的一行标题，没有就空字符串
- rows：该块的数据行数（整数，估准；没有行就给 0）
表格里纵向排了很多行也算同一块，不要按行切；一页并列两张表要分成两块。
只输出 JSON：{"blocks":[{"kind":"table","bbox":[0.05,0.10,0.95,0.52],"caption":"","rows":8}]}
"""


def outline(path, tag, force=False):
    """版面清单（带缓存）。返回 [{"kind","bbox","caption"}]。"""
    fp = os.path.join(read_spec.CACHE, tag + ".outline.json")
    if os.path.exists(fp) and not force:
        try:
            return json.load(open(fp, encoding="utf-8")).get("blocks") or []
        except Exception:
            pass
    r = providers.vl_call(path, prompt=OUTLINE_PROMPT, max_tokens=1200)
    blocks = []
    if r.get("ok"):
        m = re.search(r"\{[\s\S]*\}", r.get("text") or "")
        if m:
            try:
                blocks = json.loads(m.group(0)).get("blocks") or []
            except Exception:
                blocks = []
    read_spec.log({"tag": tag, "stage": "outline", "ok": r.get("ok"),
                   "ms": r.get("ms"), "blocks": len(blocks),
                   "tokens": (r.get("usage") or {}).get("total_tokens")})
    os.makedirs(read_spec.CACHE, exist_ok=True)
    json.dump({"ok": r.get("ok"), "blocks": blocks},
              open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return blocks


def _abs(bbox, w, h):
    x0, y0, x1, y1 = [float(x) for x in bbox[:4]]
    if max(x0, y0, x1, y1) <= 1.5:
        x0, x1 = x0 * w, x1 * w
        y0, y1 = y0 * h, y1 * h
    elif max(x0, y0, x1, y1) <= 1000 and (w > 1200 or h > 1200):
        # 模型按 1000 像素宽给的绝对坐标：换算回真实像素
        k = max(w, h) / 1000.0
        x0, y0, x1, y1 = x0 * k, y0 * k, x1 * k, y1 * k
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    return [int(max(0, x0)), int(max(0, y0)), int(min(w, x1)), int(min(h, y1))]


def _norm(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(s or "").lower())


def coverage(path, tag, data, blocks=None):
    """清单里的块 vs 读到的节：先按标题/行数把块和节配对，配不上的块才叫“没读到”。

    041 就是靠这个发现“第二张表整张没读”；047 这种一节对一块的表，配完不会误报。
    """
    blocks = blocks if blocks is not None else outline(path, tag)
    im = Image.open(path)
    w, h = im.size
    tabs = []
    for b in blocks:
        if str(b.get("kind")).lower() not in ("table", "form"):
            continue
        if int(b.get("rows") or 0) < 2:  # 页眉条、单行说明不算一块表
            continue
        if not (b.get("bbox") and len(b["bbox"]) == 4):
            continue
        bb = _abs(b["bbox"], w, h)
        if bb[2] - bb[0] > 0.05 * w and bb[3] - bb[1] > 0.02 * h:
            b = dict(b, box=bb)
            tabs.append(b)
    secs = (data or {}).get("sections") or []
    used = [False] * len(secs)
    left = []
    for b in sorted(tabs, key=lambda x: -int(x.get("rows") or 0)):
        bc, br = _norm(b.get("caption")), int(b.get("rows") or 0)
        hit = -1
        for i, s in enumerate(secs):
            if used[i]:
                continue
            sc, sr = _norm(s.get("caption")), len(s.get("rows") or [])
            if bc and sc and (bc in sc or sc in bc):
                hit = i
                break
        if hit < 0 and br:
            for i, s in enumerate(secs):
                if used[i]:
                    continue
                sr = len(s.get("rows") or [])
                if abs(sr - br) <= max(1, round(0.25 * br)):
                    hit = i
                    break
        if hit < 0 and bc:  # 块标题出现在某节的行文字里（如 057 的公司名）= 这块已经读到了
            for i, s in enumerate(secs):
                if used[i]:
                    continue
                body = _norm(" ".join(str(x) for r in s.get("rows") or [] for x in r))
                if bc in body:
                    hit = i
                    break
        if hit >= 0:
            used[hit] = True
        else:
            left.append(b)
    return {"blocks": len(tabs), "sections": len(secs),
            "short": len(left), "bbox": [b["box"] for b in left],
            "unmatched": [(b.get("caption") or "")[:20] + "|rows=%s" % b.get("rows") for b in left]}


def raster(path, dpi=2.0):
    """PDF 先渲染成图片；像素类工具（geom/measure/crop）都从这里拿图，避免各自处理 PDF。"""
    if not str(path).lower().endswith(".pdf"):
        return path
    stem = os.path.splitext(os.path.basename(path))[0]
    out = os.path.join(TMP, stem + ".p1.png")
    if os.path.exists(out):
        return out
    import fitz
    os.makedirs(TMP, exist_ok=True)
    doc = fitz.open(path)
    doc[0].get_pixmap(matrix=fitz.Matrix(dpi, dpi)).save(out)
    return out


def crop(path, bbox, tag, scale_to=1400, pad=8):
    im = Image.open(raster(path))
    w, h = im.size
    x0, y0, x1, y1 = bbox
    x0, y0 = max(0, x0 - pad), max(0, y0 - pad)
    x1, y1 = min(w, x1 + pad), min(h, y1 + pad)
    c = im.crop((x0, y0, x1, y1)).convert("RGB")
    if max(c.size) < scale_to:
        k = scale_to / max(c.size)
        c = c.resize((int(c.width * k), int(c.height * k)), Image.LANCZOS)
    os.makedirs(TMP, exist_ok=True)
    p = os.path.join(TMP, "%s_%d_%d_%d_%d.png" % (tag, x0, y0, x1, y1))
    c.save(p)
    return p


def read_regions(path, tag, bboxes):
    out = []
    for i, bb in enumerate(bboxes):
        p = crop(path, bb, tag)
        d = read_spec.read_page(p, "%s_r%d" % (tag, i), force=True)
        out.append((bb, d.get("sections") or []))
    return out


def _cells(sec):
    out = set()
    for r in sec.get("rows") or []:
        for c in (r or []):
            t = _norm(c)
            if len(t) >= 2:
                out.add(t)
    return out


def _novel(sec, have):
    """补读回来的这节里，有没有原结果里没有的内容。超过四成是新内容才收。"""
    ts = _cells(sec)
    if not ts:
        return False
    return len(ts - have) / len(ts) >= 0.4


def fill_missing(path, tag, data, max_regions=3, blocks=None):
    """覆盖不足时逐块补读。返回 (coverage, 新增节数)。"""
    cov = coverage(path, tag, data, blocks=blocks)
    if cov["short"] <= 0:
        return cov, 0
    have = set()
    for s in data.get("sections") or []:
        have |= _cells(s)
    added = 0
    for bb, secs in read_regions(path, tag, cov["bbox"][:max_regions]):
        for s in secs:
            if not _novel(s, have):
                continue
            s["bbox"] = list(bb)
            data.setdefault("sections", []).append(s)
            have |= _cells(s)
            added += 1
    # 补读进来的节已经在 read_page 里整理过；这里只做去重与并表，不再跑一遍 _post（会二次吃行）
    read_spec._dedupe_sections(data)
    read_spec._merge_same(data)
    return cov, added
