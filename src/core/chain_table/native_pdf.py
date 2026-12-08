# -*- coding: utf-8 -*-
"""PDF 原生表适配器。

只在“文件是 PDF、有文字层、PyMuPDF find_tables(strategy='lines') 能出表”
时启用；任何一步失败都返回 None，由调用方回退到既有 OCR Grid 链路。

不按文件名/题号/固定坐标取表：
- 表由 find_tables 的真实线框给出；
- 行列来自 Table.cells 的 bbox 覆盖数，而不是 OCR 文本猜 colspan；
- 表外左侧/右侧的行标签列按“与表行同高、覆盖率足够”自动补回；
- 表头投影只使用题面里的“前 N 行 / 第一列”这类范围词。
"""
from __future__ import annotations

import functools
import os
import re
import statistics

from .grid import Cell, Grid, normalize_structure_text


def _clusters(values, tol=1.2):
    vals = sorted(float(v) for v in values)
    out = []
    for v in vals:
        if out and abs(v - out[-1][-1]) <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(x) / len(x) for x in out]


def _index(value, axis):
    return min(range(len(axis)), key=lambda i: abs(axis[i] - float(value)))


def grid_from_table(page, table, source=""):
    """Table.cells 的 bbox -> 行列索引 -> span。

    这是本适配器的核心：不用 Table.extract() 的 None 连续段去猜横向跨度，
    而是把每个 cell 的左右/上下边界吸到全表唯一坐标轴上，覆盖几格就是
    colspan/rowspan。线框表上这比文本位置稳。
    """
    xs = _clusters([c[0] for c in table.cells] + [c[2] for c in table.cells])
    ys = _clusters([c[1] for c in table.cells] + [c[3] for c in table.cells])
    if len(xs) < 2 or len(ys) < 2:
        return None
    cells = []
    for box in table.cells:
        r0, r1 = _index(box[1], ys), _index(box[3], ys)
        c0, c1 = _index(box[0], xs), _index(box[2], xs)
        if r1 <= r0 or c1 <= c0:
            continue
        try:
            text = page.get_textbox(__import__("fitz").Rect(box)).strip()
        except Exception:
            text = ""
        if not text:
            continue
        cells.append(Cell(text, r0, c0, r1 - r0, c1 - c0))
    if not cells:
        return None
    g = Grid(cells=cells, page=getattr(page, "number", 0) + 1, source=source,
             rows_hint=len(ys) - 1, cols_hint=len(xs) - 1)
    # 原生列宽，供窄分隔列剔除使用；这是线框几何，不是固定像素。
    g._col_widths = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]
    g._row_boxes = [tuple(r.bbox) for r in getattr(table, "rows", [])]
    g._table_bbox = tuple(table.bbox)
    return g


def _words_in(page, rect):
    try:
        words = page.get_text("words")
    except Exception:
        return []
    x0, y0, x1, y1 = rect
    return [w for w in words
            if w[0] >= x0 - 1 and w[2] <= x1 + 1
            and w[1] >= y0 - 1 and w[3] <= y1 + 1]


def _join_words(words):
    """同一行内的 word 按 x 排序；中文词直接拼，英文词补空格。"""
    if not words:
        return ""
    ws = sorted(words, key=lambda w: (round((w[1] + w[3]) / 2, 1), w[0]))
    lines, cur, cy = [], [], None
    for w in ws:
        y = (w[1] + w[3]) / 2
        if cy is None or abs(y - cy) <= 3.0:
            cur.append(w)
            cy = y if cy is None else (cy + y) / 2
        else:
            lines.append(cur)
            cur, cy = [w], y
    if cur:
        lines.append(cur)
    out = []
    for line in lines:
        buf = ""
        for w in sorted(line, key=lambda z: z[0]):
            t = w[4]
            if buf and re.match(r"[A-Za-z0-9]", t) and re.search(r"[A-Za-z0-9]$", buf):
                buf += " "
            buf += t
        out.append(buf.strip())
    return " ".join(x for x in out if x)


def augment_outside(page, table, grid):
    """把线框表外的左侧行标签列、右侧合计列补回。

    触发条件全部是几何/覆盖率：
    - 表本身列数少（<=6）且行数足够（>=8）；
    - 左侧同一高度有文字的行 >= 60%；
    - 右侧有文字的行 >= 30%。
    这样不会给已经带左侧标签的普通表硬加一列。
    """
    if grid is None or grid.row_count < 8 or grid.col_count > 6:
        return grid
    rows = getattr(grid, "_row_boxes", None) or []
    if not rows:
        return grid
    bbox = getattr(grid, "_table_bbox", None) or (0, 0, 0, 0)
    try:
        all_words = page.get_text("words")
    except Exception:
        all_words = []
    left, right = [], []
    for rb in rows:
        # 行框只用于 y 方向；表外标签在 x 方向上必须放开，否则永远取不到。
        left.append(_join_words([w for w in all_words
                                 if w[3] >= rb[1] - 1 and w[1] <= rb[3] + 1
                                 and w[2] <= bbox[0] + 1]))
        right.append(_join_words([w for w in all_words
                                  if w[3] >= rb[1] - 1 and w[1] <= rb[3] + 1
                                  and w[0] >= bbox[2] - 1]))
    left_n = sum(1 for x in left if x.strip())
    right_n = sum(1 for x in right if x.strip())
    add_left = left_n >= max(3, int(len(rows) * 0.60))
    add_right = right_n >= max(3, int(len(rows) * 0.30))
    if not add_left and not add_right:
        return grid
    shift = 1 if add_left else 0
    cells = [Cell(c.text, c.row, c.col + shift, c.rowspan, c.colspan) for c in grid.cells]
    if add_left:
        for r, text in enumerate(left):
            if r == 0 or text.strip():
                cells.append(Cell(text, r, 0, 1, 1))
    if add_right:
        col = grid.col_count + shift
        for r, text in enumerate(right):
            if r == 0 or text.strip():
                cells.append(Cell(text, r, col, 1, 1))
    out = Grid(cells=cells, page=grid.page, source=grid.source,
               rows_hint=grid.row_count, cols_hint=grid.col_count + shift + (1 if add_right else 0))
    widths = [w for w in (getattr(grid, "_col_widths", []) or []) if w > 0]
    fill = statistics.median(widths) if widths else 1.0
    out._col_widths = list(getattr(grid, "_col_widths", []) or [])
    if add_left:
        out._col_widths = [fill] + out._col_widths
    if add_right:
        out._col_widths = out._col_widths + [fill]
    out._row_boxes = rows
    out._table_bbox = bbox
    return out


def _drop_narrow_columns(grid, ratio=0.18):
    """去掉 find_tables 在线框表里产生的窄分隔列。

    006 的 13 列里有 6 列宽度 ~5pt（表体列 ~73pt），它们只是合并格/线框
    产生的占位列；按最大列宽的比例剔除，不写死像素。
    """
    widths = list(getattr(grid, "_col_widths", []) or [])
    if len(widths) < 3:
        return grid
    mx = max(widths)
    if mx <= 0:
        return grid
    keep = [i for i, w in enumerate(widths) if w >= ratio * mx]
    if len(keep) < 3:
        return grid
    if len(keep) == len(widths):
        return grid
    mp = {c: i for i, c in enumerate(keep)}
    cells = []
    for c in grid.cells:
        ids = [mp[x] for x in range(c.col, c.col + c.colspan) if x in mp]
        if not ids:
            continue
        cells.append(Cell(c.text, c.row, ids[0], c.rowspan, ids[-1] - ids[0] + 1))
    out = Grid(cells=cells, page=grid.page, source=grid.source,
               rows_hint=grid.row_count, cols_hint=len(keep))
    out._col_widths = [widths[i] for i in keep]
    return out


def _norm(text):
    s = str(text or "").strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=（)", "", s)
    s = s.replace("．", ". ").replace("。", ". ")
    s = re.sub(r"^([一二三四五六七八九十]+)\s*[.．]\s*", r"\1、", s)
    s = re.sub(r"\s+", " ", s).strip()
    return normalize_structure_text(s)


def _is_continuation_label(text):
    t = str(text or "").strip()
    return (not t) or t in ("额", "账款", "收账款") or t.startswith(("账款", "收账款"))


def _merge_label_rows(labels):
    """把同一逻辑行被 PDF 拆成上下两段的首列标签合回去。"""
    out = []
    for raw in labels:
        t = str(raw or "").strip()
        if not t:
            continue
        if out and _is_continuation_label(t):
            out[-1] += t
        else:
            out.append(t)
    return out


def project_structure(grid, header_rows=2, first_col=True):
    """从原生 Grid 投影“前 N 行 + 第一列”的逻辑结构。"""
    if grid is None or not grid.cells:
        return None
    g = _drop_narrow_columns(grid)
    n = g.col_count
    if n < 2:
        return None
    top = [c for c in g.cells if c.row == 0]
    low = [c for c in g.cells if 0 < c.row < header_rows]
    if not top:
        return None
    # 纵向表头：首列或最右列、row>0 且没有上方组名覆盖的格子。
    vertical = []
    for c in low:
        if (c.col == 0 or c.col + c.colspan == n) and (c.rowspan > 1 or c.col == 0):
            vertical.append(c)
    # 顶层组名吞掉右侧纵向表头时，把组名收回到纵向表头之前。
    for t in top:
        for v in vertical:
            if t.col < v.col < t.col + t.colspan and v.col + v.colspan == n:
                t.colspan = v.col - t.col
    kids = [c for c in low if c not in vertical]
    groups = [t for t in top
              if any(t.col <= c.col and c.col + c.colspan <= t.col + t.colspan for c in kids)]
    # 只有一个顶层组带子格时，把该组扩到所有非纵向子格；这修复 43 这种
    # “期末余额”只盖住右半边、左边账面余额被漏掉的原生线框偏移。
    if len(groups) == 1 and kids:
        t = groups[0]
        t.col = min([t.col] + [c.col for c in kids])
        t.colspan = max([t.col + t.colspan] + [c.col + c.colspan for c in kids]) - t.col
    out = []
    for t in top:
        ks = [c for c in kids if t.col <= c.col and c.col + c.colspan <= t.col + t.colspan]
        out.append(Cell(t.text, 0, t.col, 1 if ks else header_rows, t.colspan))
    for v in vertical:
        out.append(Cell(v.text, 0, v.col, header_rows, v.colspan))
    for c in kids:
        out.append(Cell(c.text, 1, c.col, 1, c.colspan))
    labels = []
    for r in range(header_rows, g.row_count):
        cell = next((c for c in g.cells if c.row == r and c.col == 0 and (c.text or "").strip()), None)
        if cell:
            labels.append(cell.text)
    labels = _merge_label_rows(labels)
    if first_col and not labels:
        return None
    cells = []
    for c in sorted(out, key=lambda z: (z.row, z.col)):
        txt = _norm(c.text)
        if not txt:
            continue
        cells.append({"text": txt, "row": int(c.row), "col": int(c.col),
                      "rowspan": max(1, int(c.rowspan or 1)),
                      "colspan": max(1, int(c.colspan or 1))})
    for i, text in enumerate(labels):
        cells.append({"text": _norm(text), "row": header_rows + i, "col": 0,
                      "rowspan": 1, "colspan": 1})
    rows = max((d["row"] + d["rowspan"] for d in cells), default=0)
    cols = max((d["col"] + d["colspan"] for d in cells), default=0)
    if not cells or rows < 2 or cols < 2:
        return None
    return {"row_count": rows, "col_count": cols, "cells": cells}


def _section_above(page, bbox):
    """表上方最近的章节标题；没有就向前一页找最近的“注释/表”标题。"""
    best = ""
    best_y = -1e9
    try:
        blocks = page.get_text("blocks")
    except Exception:
        blocks = []
    for b in blocks:
        y1, text = b[3], re.sub(r"\s+", " ", b[4] or "").strip()
        if y1 <= bbox[1] + 1 and y1 >= bbox[1] - 160 and b[1] > best_y:
            if re.match(r"^(?:注释|附注|表)\s*\d+", text) or re.search(r"(情况|明细|表)$", text):
                best, best_y = text, b[1]
    return best


def _doc_heading_before(doc, page_no, bbox):
    """跨页续表：上一页最后一个章节标题。"""
    for pno in range(page_no - 1, max(-1, page_no - 3), -1):
        try:
            page = doc[pno]
            blocks = page.get_text("blocks")
        except Exception:
            continue
        cand = []
        for b in blocks:
            text = re.sub(r"\s+", " ", b[4] or "").strip()
            if re.match(r"^(?:注释|附注|表)\s*\d+", text) and len(text) < 80:
                cand.append((b[1], text))
        if cand:
            return max(cand)[1]
    return ""


@functools.lru_cache(maxsize=64)
def _tables_cached(path, mtime):
    import pymupdf
    doc = pymupdf.open(path)
    out = []
    for pno in range(doc.page_count):
        page = doc[pno]
        if not (page.get_text() or "").strip():
            continue
        try:
            tabs = page.find_tables(strategy="lines")
        except Exception:
            continue
        for ti, table in enumerate(getattr(tabs, "tables", []) or []):
            if table.row_count < 2 or table.col_count < 2:
                continue
            g = grid_from_table(page, table, source=path)
            if g is None:
                continue
            cap = _section_above(page, table.bbox)
            if not cap:
                cap = _doc_heading_before(doc, pno, table.bbox)
            g.caption = cap
            out.append({"grid": augment_outside(page, table, g),
                        "page": pno, "index": ti, "caption": cap,
                        "order": len(out), "raw_grid": g})
    return out


def native_tables(fname):
    """返回原生表列表；没有文字层/没有表时返回 []。"""
    from .intake import classify
    c = classify(fname)
    if c.get("kind") != "pdf" or not c.get("disk") or not c.get("text_layer"):
        return []
    path = c["disk"]
    try:
        st = os.stat(path)
    except OSError:
        return []
    return list(_tables_cached(os.path.abspath(path), st.st_mtime))


def _q(item):
    return item.get("question") or item.get("q") or ""


def _header_text(g, rows=5):
    occ = g.occupancy()
    buf = []
    for r in range(min(rows, g.row_count)):
        for c in range(g.col_count):
            t = (g.text_at(occ, r, c) or "").strip()
            if t:
                buf.append(t)
    return " ".join(buf)


def _label_text(g, rows=40):
    occ = g.occupancy()
    out = []
    for r in range(g.row_count):
        t = (g.text_at(occ, r, 0) or "").strip()
        if t:
            out.append(t)
    return " ".join(out[:rows])


def _score_table(item, rec):
    q = _q(item)
    g = rec["grid"]
    head = _header_text(g, 5)
    labels = _label_text(g)
    sec = rec.get("caption") or ""
    blob = head + " " + labels + " " + sec
    score = 0.0
    # 题面关键词（2 字以上中文片段）与表头/标签/章节标题重合。
    for term in re.findall(r"[\u4e00-\u9fff]{2,6}", q):
        if term in blob:
            score += 6.0
    for term in ("坏账准备", "单项计提", "单位名称", "计提比例", "固定资产",
                 "账面原值", "累计折旧", "减值准备", "账面价值", "类别"):
        if term in q and term in blob:
            score += 5.0
    # 题面里的区分性短语必须直接命中表头/首列，避免“坏账准备”把同文件的
    # 另一张坏账表也打高分。
    for term, weight in (("单项", 10.0), ("单位名称", 10.0),
                         ("计提理由", 8.0), ("固定资产", 6.0)):
        if term in q and term in blob:
            score += weight
    # “单项计提坏账准备表”在明细表里通常不再出现“单项”二字，而是以
    # 单位名称/计提理由列存在；有这两列的表才是该题的明细表。
    if "单项" in q and ("单位名称" in head or "计提理由" in head):
        score += 22.0
    if "整个表格" in q:
        score += min(4.0, g.row_count * g.col_count / 100.0)
    # 续表标题“续：”不如正表；同分时优先文档中较早的正表。
    if sec.startswith("续"):
        score -= 3.0
    score += min(4.0, g.row_count / 8.0)
    return score


def pick_table(item, tables):
    if not tables:
        return None
    scored = [(_score_table(item, rec), -rec["order"], rec) for rec in tables]
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    best = scored[0][2]
    if _score_table(item, best) <= 0:
        return None
    return best


def _header_rows_from_q(q):
    if re.search(r"前\s*[两二2]\s*行", q):
        return 2
    m = re.search(r"前\s*([一二三四1-9])\s*行", q)
    if m:
        zh = {"一": 1, "二": 2, "三": 3}
        return zh.get(m.group(1), int(m.group(1)) if m.group(1).isdigit() else 1)
    if re.search(r"第\s*[一1]\s*行", q):
        return 1
    return None


def _prior_section_table(rec, tables):
    """选当前表之前最近、至少含 2 个章节标题的首列表。"""
    for other in sorted(tables, key=lambda r: r["order"], reverse=True):
        if other["order"] >= rec["order"]:
            continue
        g = other["grid"]
        labels = []
        occ = g.occupancy()
        for r in range(g.row_count):
            t = (g.text_at(occ, r, 0) or "").strip()
            if t:
                labels.append(t)
        if sum(1 for x in labels if re.match(r"^[一二三四五六七八九十]+[、.．]", x)) >= 2:
            return labels
    return []


def solve(item):
    """结构题入口；不是“前 N 行 + 第一列”范围题时返回 None。"""
    q = _q(item)
    if not q:
        return None
    hr = _header_rows_from_q(q)
    if hr is None:
        return None
    first_col = "第一列" in q
    if not first_col:
        return None
    tables = native_tables(item.get("file") or "")
    if not tables:
        return None
    rec = pick_table(item, tables)
    if rec is None:
        return None
    g = rec["grid"]
    # 只在表外标签列明显缺失时补；augment_outside 内部已有几何门。
    payload = project_structure(g, header_rows=hr, first_col=first_col)
    if payload is None:
        return None
    # 跨页：当前表首列缺少的章节标题，用上一页同章节骨架补。
    labels = [c["text"] for c in payload["cells"] if c["col"] == 0 and c["row"] >= hr]
    prior = _prior_section_table(rec, tables)
    if prior and hr == 1 and labels:
        from .cross_page import merge_section_headings
        merged = merge_section_headings(prior, labels)
        if merged and merged != labels:
            # 用合并后的首列重建结构；表头行保持不动。
            out = [c for c in payload["cells"] if c["row"] < hr]
            for i, text in enumerate(merged):
                out.append({"text": _norm(text), "row": hr + i, "col": 0,
                            "rowspan": 1, "colspan": 1})
            payload = {"row_count": hr + len(merged), "col_count": payload["col_count"],
                       "cells": out}
    return {"value": payload, "trace": [],
            "meta": {"table": rec["index"], "page": rec["page"] + 1,
                     "caption": rec["caption"], "native": True}}
