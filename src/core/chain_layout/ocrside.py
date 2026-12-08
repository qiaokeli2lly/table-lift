# -*- coding: utf-8 -*-
"""整页 OCR 旁路读数（缺口 I / L）。

qwen-vl-ocr 是专用 OCR 模型，比通用 VL 更不容易漏掉表头行右侧的列：
  014 整页 VL 读漏的 Qty 200/150/50/100，它全读到了；
  015 VL 整张漏掉的第二张表（1.2 Conical Conductor），它也读到了。

代价是分格不稳（014 把一条表头行合成一格、还吃掉空格）。所以只把它当“第二读数”：
补 sec["head_row"]、并在 data["ocr_rows"] 留一份文本，供答题时正则取 Qty/Item No。
不覆盖 VL 给的结构，避免把已经对的表改坏。
"""
import re

from ..shared import providers

_SP = re.compile(r"[\s\u3000]+")
_NP = re.compile(r"[^\w\u4e00-\u9fa5]+")


def _norm(s):
    return _NP.sub("", str(s or "")).lower()


def _cap_key(cap):
    """caption → 匹配键：去掉前导编号和 Item No/No 前缀，只留正文词。"""
    s = str(cap or "").strip()
    s = re.sub(r"^[\d.]+\s*", "", s)
    s = re.sub(r"^(Item\s*No[:：.]*|No[.:]*\s*)", "", s, flags=re.I)
    return _norm(s)


def read(path):
    """整页 OCR → {"rows": [[cell,...],...], "raw": str}。失败返回 None。"""
    r = providers.ocr_to_html(path)
    if not r.get("ok"):
        return None
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", r.get("html") or "", re.S | re.I):
        cells = []
        for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I):
            t = re.sub(r"<[^>]+>", " ", c)
            t = _SP.sub(" ", t).strip()
            if t:
                cells.append(t)
        if cells:
            rows.append(cells)
    return {"rows": rows, "raw": r.get("raw") or ""}


def head_for(cap, rows):
    """在 OCR 行里找这一节 caption 所在的那一行，返回它的全部格子。"""
    key = _cap_key(cap)
    if len(key) >= 4:
        for cells in rows:
            if key in _norm(" ".join(cells)):
                return cells
    # 兜底：按 caption 的编号定位（1.2 / 1.3 …）
    m = re.match(r"^(\d+\.\d+)", str(cap or "").strip())
    if m:
        num = _norm(m.group(1))
        for cells in rows:
            j = _norm(" ".join(cells))
            if j.startswith(num) or ("itemno" in j and num in j):
                return cells
    return None


def qty_of(cells):
    """从表头行里取 Qty 数量。014 是合成一格，所以按文本正则取。"""
    t = " ".join(cells or [])
    m = re.search(r"Qty\s*[:：]?\s*(\d[\d,]*)", t, re.I)
    if not m:
        m = re.search(r"(\d[\d,]*)\s*(?:Each|Pcs|Unit|Set)", t, re.I)
    return m.group(1).replace(",", "") if m else None


def apply(path, tag, data):
    """整页 OCR 一次，给每节补 head_row。返回补了几节。"""
    ocr = read(path)
    if not ocr or not ocr["rows"]:
        return 0
    data["ocr_rows"] = ocr["rows"]
    n = 0
    for sec in data.get("sections") or []:
        if sec.get("head_row"):
            continue
        cells = head_for(sec.get("caption"), ocr["rows"])
        if cells:
            sec["head_row"] = cells
            q = qty_of(cells)
            if q and not sec.get("qty"):
                sec["qty"] = q
            n += 1
    return n
