# -*- coding: utf-8 -*-
"""确定性解法：只依赖 Grid，不调模型。
每个 solve_* 返回 (answer, confidence, detail)，answer 按题型规定形状。
"""
import re
from .grid import variants, norm, detect_language
from . import grid_sem


# ---------------- 单字段 ----------------
def _find_cells(grid, field_text):
    """返回命中单元格列表，精确匹配优先，其次包含匹配。"""
    vs = [norm(v) for v in variants(field_text) if norm(v)]
    if not vs:
        return []
    exact, contains = [], []
    for cell in grid.cells:
        t = norm(cell.text)
        if not t:
            continue
        if t in vs:
            exact.append(cell)
            continue
        for v in vs:
            # 短字段（<2 字）不做包含匹配，避免噪声
            if len(v) >= 2 and (v in t or t in v):
                contains.append(cell)
                break
    # 去重（同一 cell 可能被多次命中）
    seen, out = set(), []
    for c in exact + contains:
        k = (c.row, c.col)
        if k not in seen:
            seen.add(k)
            out.append(c)
    return out


def _candidates_for(grid, cell, occ):
    """对一个命中格给出候选值，按可信度排序。"""
    cands = []
    right, rpos = grid.first_nonempty_right(occ, cell)
    below, bpos = grid.first_nonempty_below(occ, cell)

    # 1) 行标签在左列 → 右侧是值（键值纵表，如课程大纲）
    if cell.col == 0 and right:
        cands.append((right, "right", 3))
    # 2) 命中在表头行 → 同列第一个数据行
    if cell.row <= 1 and below:
        cands.append((below, "header_down", 3))
    # 3) 普通右侧 / 下方
    if right:
        cands.append((right, "right", 2))
    if below:
        cands.append((below, "below", 1))

    # 去重保序
    seen, uniq = set(), []
    for v, m, s in cands:
        k = (norm(v), m)
        if k in seen:
            continue
        seen.add(k)
        uniq.append((v, m, s))
    return uniq


def solve_single(grid, field_text, af=None):
    occ = grid.occupancy()
    hits = _find_cells(grid, field_text)
    if not hits:
        return None, 0.0, {"reason": "field_not_found", "field": field_text}

    scored = []
    for cell in hits:
        for v, method, s in _candidates_for(grid, cell, occ):
            scored.append((s, v, method, (cell.row, cell.col)))
    if not scored:
        return None, 0.0, {"reason": "no_candidate", "field": field_text}
    scored.sort(key=lambda x: -x[0])

    best = scored[0]
    conf = 0.9 if best[0] >= 3 else (0.7 if best[0] == 2 else 0.5)
    # 多候选取值不一致时降置信度
    vals = {norm(v) for _, v, _, _ in scored}
    if len(vals) > 1:
        conf = min(conf, 0.55)
    return best[1], conf, {
        "field": field_text,
        "hits": len(hits),
        "method": best[2],
        "pos": best[3],
        "candidates": [{"value": v, "method": m, "pos": p, "score": s}
                       for s, v, m, p in scored[:6]],
    }


# ---------------- 多维数组 ----------------
def solve_array(grid, fields, af="json_array"):
    answers, details = [], []
    for f in fields:
        val, conf, det = solve_single(grid, f, af)
        answers.append("" if val is None else val)
        details.append({"field": f, "value": val, "conf": conf, "detail": det})
    filled = sum(1 for a in answers if a != "")
    return answers, round(filled / max(1, len(answers)), 2), {"fields": details}


# ---------------- 元问题 ----------------
def _header_band(grid, rows=2):
    occ = grid.occupancy()
    for r in range(min(rows, grid.row_count)):
        if any(grid.text_at(occ, r, c).strip() for c in range(grid.col_count)):
            return r, min(rows, grid.row_count)
    return 0, min(rows, grid.row_count)


def solve_meta(grid, sub, doc=None):
    doc = doc or {}
    occ = grid.occupancy()

    if doc.get("empty"):
        return "0", 0.95, {"reason": "doc_marked_empty"}

    if sub == "col_count":
        n = grid.col_count
        return str(n), 0.9 if n else 0.3, {"col_count": n}

    if sub in ("leftmost", "rightmost"):
        caps = grid.caption_rows()
        limit = min(grid.row_count, max(4, grid.guess_header_rows() + 1))

        # 首行若是"独占一格的长标题 + 其余列全空"，且下面存在真正的多列行，
        # 说明它是表内标题（如 011 的「课程基本信息」），不是字段名，跳过。
        skip0 = False
        if grid.row_count > 1:
            row0 = [grid.text_at(occ, 0, c).strip() for c in range(grid.col_count)]
            nonempty0 = [x for x in row0 if x]
            t0 = nonempty0[0] if nonempty0 else ""
            rest0 = nonempty0[1:]
            below = [sum(1 for c in range(grid.col_count)
                         if grid.text_at(occ, 1, c).strip())]
            if len(t0) >= 15 and not any(rest0) and below[0] >= 3:
                skip0 = True

        rng = range(0, grid.col_count) if sub == "leftmost" else range(grid.col_count - 1, -1, -1)
        for c in rng:
            for r in range(limit):
                if r in caps:
                    continue          # 跳过跨整表的标题行
                if skip0 and r == 0 and c == 0:
                    continue
                t = grid.text_at(occ, r, c).strip()
                if not t:
                    continue
                # 纯数字是数据不是表头（键值纵表的最后一列常是值）
                if re.fullmatch(r"[-−—]?[\d,\.]+%?", t.replace(" ", "")):
                    continue
                return t, 0.85, {"pos": (r, c)}
        # 表头区没找到（无表头的表）：退到整列找第一个非数字文本
        for c in rng:
            for r in range(min(grid.row_count, 15)):
                if r in caps or (skip0 and r == 0 and c == 0):
                    continue
                t = grid.text_at(occ, r, c).strip()
                if not t or re.fullmatch(r"[-−—]?[\d,\.]+%?", t.replace(" ", "")):
                    continue
                return t, 0.6, {"pos": (r, c), "fallback": "whole_column"}
        return "", 0.2, {"reason": "no_header_text"}

    if sub == "language":
        caps = grid.caption_rows()
        occ2 = grid.occupancy()

        def _count(rows):
            zh = en = 0
            for r in rows:
                if r in caps:
                    continue
                for c in range(grid.col_count):
                    cell = occ2.get((r, c))
                    if not cell or cell.row != r or cell.col != c:
                        continue
                    t = cell.text.strip()
                    if not t:
                        continue
                    cjk = len(re.findall(r"[\u4e00-\u9fff]", t))
                    lat = len(re.findall(r"[A-Za-z]", t))
                    if cjk and lat:
                        zh += 1
                        en += 1
                    elif cjk:
                        zh += 1
                    elif lat:
                        en += 1
            return zh, en

        # 先看表头区；表头区判不出（如营养标签这类无表头表）再扫整表
        limit = min(grid.row_count, max(4, grid.guess_header_rows() + 1))
        zh, en = _count(range(limit))
        if not (zh or en):
            zh, en = _count(range(min(grid.row_count, 12)))
        if zh and en:
            label = "中英文混合"
        elif zh:
            label = "中文"
        elif en:
            label = "英文"
        else:
            label = ""
        return label, (0.8 if label else 0.2), {"zh_cells": zh, "en_cells": en}

    if sub == "title":
        cap = (doc.get("caption") or grid.caption or "").strip()
        if cap:
            return cap, 0.85, {"source": "layout_caption"}
        # 表内没有标题行：用整页 OCR 的文字，按阅读顺序取第一条"像标题"的行
        raw = doc.get("ocr_text") or ""
        for line in raw.splitlines():
            parts = [p for p in line.split(",") if p.strip()]
            if not parts:
                continue
            text = ",".join(parts[5:]).strip() if len(parts) > 5 else ""
            if not text:
                continue
            if len(text) < 4 or len(text) > 80:
                continue
            if re.fullmatch(r"[-−—\d,\.%\s]+", text):
                continue
            return text, 0.6, {"source": "page_ocr_first_text"}
        return "", 0.2, {"reason": "no_caption"}

    return None, 0.0, {"reason": "unknown_meta_sub"}


# ---------------- 结构题 ----------------
def solve_structure(grid, sub="header", header_rows=None, partial=None):
    """header_rows 由上层（LLM 判定或规则）给出；None 时整表输出。
    partial=(rows_n, cols_n) 表示“只恢复前 rows_n 行 / 前 cols_n 列”，行列数仍取整表。
    """
    keep = None
    if partial:
        rn, cn = partial
        keep = lambda c: (c.row < (rn or 0)) or (c.col < (cn or 0))

    if sub == "full":
        header_rows = None
        payload = grid_sem.structure(grid, header_rows=None)
        return payload, 0.7, {"header_rows": None, "partial": None,
                              "cells": len(payload["cells"]), "spans": "grid_sem"}
    elif sub == "partial":
        header_rows = None
    elif header_rows is None:
        header_rows = grid.guess_header_rows()

    payload = grid.to_structure_json(header_rows, keep)
    return payload, 0.7, {"header_rows": header_rows, "partial": partial,
                          "cells": len(payload["cells"])}


# ---------------- 跨行/跨列交点（G 族主力） ----------------
def _split_target(target):
    """把 "Media Writing 中 Ad Copy 的 Gem win" 拆成 (section, row_key, col_key, mode)。
    mode: 'cell' 取值 / 'row' 取整行 / 'col' 取整列
    """
    t = (target or "").strip().rstrip("。.？? ")
    mode = "cell"
    if t.endswith("行"):
        mode, t = "row", t[:-1].strip()
    elif t.endswith("列"):
        mode, t = "col", t[:-1].strip()

    parts = [p.strip() for p in t.split("的") if p.strip()]
    col_key = parts[-1] if len(parts) >= 2 else ""
    left = "的".join(parts[:-1]) if len(parts) >= 2 else t

    seg = [p.strip() for p in re.split(r"\s+中\s*|\s*中(?=[A-Za-z\u4e00-\u9fff])", left) if p.strip()]
    if len(seg) >= 2 and len(seg[-1]) <= 40:
        section, row_key = " ".join(seg[:-1]), seg[-1]
    else:
        section, row_key = "", left
    return section, row_key, col_key, mode


def _match_cells(grid, key, cols=None, exact_only=False):
    """在指定列范围内找与 key 匹配的单元格（归一化包含匹配）"""
    vs = [norm(v) for v in variants(key) if norm(v)]
    if not vs:
        return []
    hits = []
    for cell in grid.cells:
        if cols is not None and cell.col not in cols:
            continue
        t = norm(cell.text)
        if not t:
            continue
        if t in vs:
            hits.append((0, cell))
            continue
        if not exact_only:
            for v in vs:
                if len(v) >= 2 and (v in t or t in v):
                    hits.append((1, cell))
                    break
    hits.sort(key=lambda x: x[0])
    return [c for _, c in hits]


def _find_col_index(grid, col_key, header_rows):
    occ = grid.occupancy()
    cells = _match_cells(grid, col_key, exact_only=False)
    best = None
    for cell in cells:
        if cell.row < max(2, header_rows + 1):
            score = (cell.row, cell.col)
            if best is None or score < best[0]:
                best = (score, cell)
    if best:
        cell = best[1]
        # 合并表头：在覆盖范围内取最左可用列
        return cell.col
    return None


def solve_intersect(grid, target, af=None):
    """G 族：定位行 → 定位列 → 取交点。找不到列则退化为单字段取值。"""
    occ = grid.occupancy()
    header_rows = grid.guess_header_rows()
    section, row_key, col_key, mode = _split_target(target)

    row_hits = _match_cells(grid, row_key, cols={0, 1, 2}) or _match_cells(grid, row_key)
    if section:
        sec_hits = _match_cells(grid, section, cols={0, 1})
        if sec_hits and row_hits:
            # 只保留位于 section 之下的行
            s_row = sec_hits[0].row
            below = [c for c in row_hits if c.row >= s_row]
            if below:
                row_hits = below

    if mode == "row" and row_hits:
        return grid.row_texts(occ, row_hits[0].row), 0.6, {
            "mode": "row", "row": row_hits[0].row}

    if not row_hits:
        return solve_single(grid, target, af)

    row_cell = row_hits[0]

    if not col_key:
        return solve_single(grid, target, af)

    col = _find_col_index(grid, col_key, header_rows)
    if col is None:
        # 列名没找到：退化为该行首个非空右侧值
        v, _ = grid.first_nonempty_right(occ, row_cell)
        if v:
            return v, 0.45, {"mode": "fallback_right", "row": row_cell.row}
        return solve_single(grid, target, af)

    val = grid.text_at(occ, row_cell.row, col).strip()
    if not val:
        # 交点为空可能是合并格，向左/右各探一格
        for dc in (-1, 1, 2):
            c2 = col + dc
            if 0 <= c2 < grid.col_count:
                v2 = grid.text_at(occ, row_cell.row, c2).strip()
                if v2:
                    return v2, 0.5, {"mode": "cell_near", "row": row_cell.row, "col": c2}
        return "", 0.3, {"mode": "cell_empty", "row": row_cell.row, "col": col}

    return val, 0.75, {"mode": "cell", "row": row_cell.row, "col": col,
                       "row_key": row_key, "col_key": col_key, "section": section}


# ---------------- 分派 ----------------
def solve(item, grid, doc=None):
    """item: {id, question, family, sub, af}"""
    fam, sub, q = item["family"], item["sub"], item["question"]
    if fam == "single":
        f = item.get("field") or ""
        return solve_single(grid, f, item.get("af"))
    if fam == "table_extract":
        return solve_intersect(grid, item.get("target") or item.get("field") or "", item.get("af"))
    if fam == "array":
        return solve_array(grid, item.get("fields") or [], item.get("af"))
    if fam == "meta":
        return solve_meta(grid, sub, doc)
    if fam == "structure":
        return solve_structure(grid, sub, item.get("header_rows"),
                               item.get("partial") if sub == "partial" else None)
    return None, 0.0, {"reason": "needs_model", "family": fam}
