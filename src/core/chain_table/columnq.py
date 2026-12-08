# -*- coding: utf-8 -*-
"""按列头/行标签取值的通用表格查询。

覆盖三类题面：
- 从某表提取：<行标签> 的 <列字段>
- 找出 <字段> 最高的 <行对象>
- 计算 <字段A> 最低值和 <字段B> 最高值的差值 / 两行差值

表头先去掉末尾编号（FPS2 -> FPS、Error3 -> Error），
支持“2017 Net product sales”这种“年份 + 行标签”的写法。
"""
import re


def _num(v):
    s = str(v or "").strip()
    neg = s.startswith("(") and s.endswith(")")
    m = re.search(r"-?[\d,]+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        x = float(m.group().replace(",", ""))
        return -x if neg else x
    except ValueError:
        return None


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def _head(s):
    return re.sub(r"\s*\d+$", "", (s or "").strip())


def _grids(item):
    from .pipeline_v2 import ensure_grids
    return ensure_grids(item.get("file") or "")[0]


def _header_row(g, occ):
    best = None
    for r in range(min(10, g.row_count)):
        vals = [(g.text_at(occ, r, c) or "").strip() for c in range(g.col_count)]
        score = 0
        for v in vals:
            if re.search(r"20\d{2}", v) or _head(v).lower() in (
                    "fps", "error", "mde/s", "method", "test", "dev"):
                score += 1
        if score >= 2:
            best = r
            break
    return best


def _cols(g, occ, hr):
    out = {}
    for c in range(g.col_count):
        t = (g.text_at(occ, hr, c) or "").strip()
        if t:
            out[_norm(_head(t))] = c
            out[_norm(t)] = c
    return out


def _find_col(cols, field):
    f0 = _norm(field)
    if f0 in cols:
        return cols[f0]
    f = _norm(_head(field))
    if f in cols:
        return cols[f]
    for k, c in cols.items():
        if f and (f in k or k in f):
            return c
    return None


def _find_row(g, occ, hr, label):
    target = _norm(label)
    target = re.sub(r"\s*\[\d+\]\s*$", "", target)
    rows = []
    for r in range(hr + 1, g.row_count):
        v = _norm(g.text_at(occ, r, 0))
        v2 = re.sub(r"\s*\[\d+\]\s*$", "", v)
        if v and v2:
            rows.append((r, v, v2))
    # 先精确命中，避免“负债合计”被“负债”截胡。
    for r, v, v2 in rows:
        if v == target or v2 == target:
            return r
    for r, v, v2 in rows:
        if target in v or target in v2:
            return r
    for r, v, v2 in rows:
        if len(v) >= max(2, len(target) * 0.6) and (v in target or v2 in target):
            return r
    return None


def solve(item):
    q = item.get("question") or ""
    gs = _grids(item)
    for g in gs:
        occ = g.occupancy()
        hr = _header_row(g, occ)
        if hr is None:
            continue
        cols = _cols(g, occ, hr)

        # 1) 提取：<行标签> 的 <字段>
        m = re.search(r"提取[：:]\s*(.+?)\s*的\s*([^。；;]+)", q)
        if not m:
            m2 = re.search(r"提取[：:]\s*([^。；;]+)", q)
            if m2:
                label, field = m2.group(1).strip(), ""
            else:
                label = field = None
        if m:
            label, field = m.group(1).strip(), m.group(2).strip()
        if label:
            year = None
            ym = re.match(r"^(20\d{2})\s+(.+)$", label)
            if ym:
                year, label = ym.group(1), ym.group(2)
            c = _find_col(cols, year or field) if (year or field) else None
            r = _find_row(g, occ, hr, label)
            if c is not None and r is not None:
                raw = (g.text_at(occ, r, c) or "").strip()
                if _norm(field) in ("gpu", "method"):
                    if raw:
                        return {"value": raw, "trace": []}
                    continue
                v = _num(raw)
                if v is not None:
                    return {"value": v if abs(v - round(v)) > 1e-9 else int(round(v)),
                            "trace": []}

        # 2) 找出 <字段> 最高的方法/模型
        m = re.search(r"找出\s*([^。]+?)\s*最高的", q)
        if m:
            field = m.group(1).strip()
            c = _find_col(cols, field)
            if c is not None:
                best, bestv = None, None
                for r in range(hr + 1, g.row_count):
                    v = _num(g.text_at(occ, r, c))
                    name = (g.text_at(occ, r, 0) or "").strip()
                    if v is not None and name and (bestv is None or v > bestv):
                        best, bestv = name, v
                if best:
                    return {"value": best, "trace": []}

        # 3) 计算表中 <A> 最低值和 <B> 最高值的差值（同一字段时 B=A）
        if "最低值和最高值的差值" in q:
            m0 = re.search(r"计算表中\s*([^。]+?)\s*最低值和最高值的差值", q)
            if m0:
                c = _find_col(cols, m0.group(1))
                if c is not None:
                    vals = [_num(g.text_at(occ, r, c)) for r in range(hr + 1, g.row_count)]
                    vals = [x for x in vals if x is not None]
                    if vals:
                        return {"value": round(max(vals) - min(vals), 4), "trace": []}
        m = re.search(r"计算表中\s*([^。]+?)\s*最低值和\s*([^。]+?)\s*最高值的差值", q)
        if m:
            ca, cb = _find_col(cols, m.group(1)), _find_col(cols, m.group(2))
            if ca is not None and cb is not None:
                va = [_num(g.text_at(occ, r, ca)) for r in range(hr + 1, g.row_count)]
                vb = [_num(g.text_at(occ, r, cb)) for r in range(hr + 1, g.row_count)]
                va = [x for x in va if x is not None]
                vb = [x for x in vb if x is not None]
                if va and vb:
                    return {"value": round(max(vb) - min(va), 4), "trace": []}

        # 3.5) 计算 <A> 与 <B> 的 <字段> 差值（两行同一列）
        m = re.search(r"计算\s*(.+?)\s*与\s*(.+?)\s*的\s*(.+?)\s*(?:差值|之差)", q)
        if m:
            left, right, field = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
            ym = re.match(r"^(20\d{2}E?)\s+(.+)$", left)
            year, left = (ym.group(1), ym.group(2)) if ym else (None, left)
            ym2 = re.match(r"^(20\d{2}E?)\s+(.+)$", right)
            year2, right = (ym2.group(1), ym2.group(2)) if ym2 else (None, right)
            year = year or year2
            c = _find_col(cols, field)
            if c is None and year:
                c = _find_col(cols, year)
            r1 = _find_row(g, occ, hr, left)
            r2 = _find_row(g, occ, hr, right)
            if c is not None and r1 is not None and r2 is not None:
                a, b = _num(g.text_at(occ, r1, c)), _num(g.text_at(occ, r2, c))
                if a is not None and b is not None:
                    return {"value": round(a - b, 4), "trace": []}

        # 4) 计算 <2017 A> 与 <B> 的差值
        m = re.search(r"计算\s*(.+?)\s*与\s*(.+?)\s*的差值", q)
        if m:
            left, right = m.group(1).strip(), m.group(2).strip()
            ym = re.match(r"^(20\d{2})\s+(.+)$", left)
            year, left = (ym.group(1), ym.group(2)) if ym else (None, left)
            c = _find_col(cols, year) if year else None
            r1 = _find_row(g, occ, hr, left)
            r2 = _find_row(g, occ, hr, right)
            if c is not None and r1 is not None and r2 is not None:
                a, b = _num(g.text_at(occ, r1, c)), _num(g.text_at(occ, r2, c))
                if a is not None and b is not None:
                    return {"value": round(a - b, 4), "trace": []}

        # 5) 计算 <2021 A> 减 <2021 B>（同一列年份）
        m = re.search(r"计算\s*(.+?)\s*(?:减去|减)\s*(.+?)\s*[。.]?$", q)
        if m:
            left, right = m.group(1).strip(), m.group(2).strip()
            ym = re.match(r"^(20\d{2}E?)\s+(.+)$", left)
            year, left = (ym.group(1), ym.group(2)) if ym else (None, left)
            ym2 = re.match(r"^(20\d{2}E?)\s+(.+)$", right)
            year2, right = (ym2.group(1), ym2.group(2)) if ym2 else (None, right)
            year = year or year2
            cands = []
            if year:
                for cc in range(g.col_count):
                    h = _norm(g.text_at(occ, hr, cc))
                    if year.lower() in h:
                        cands.append(cc)
            r1 = _find_row(g, occ, hr, left)
            r2 = _find_row(g, occ, hr, right)
            for c in sorted(cands):
                if r1 is None or r2 is None:
                    continue
                a, b = _num(g.text_at(occ, r1, c)), _num(g.text_at(occ, r2, c))
                if a is not None and b is not None:
                    return {"value": round(a - b, 4), "trace": []}
    return None
