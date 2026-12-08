# -*- coding: utf-8 -*-
"""Grid 语义工具：把“人读表”的判断落到单元格坐标上。

这一层只依赖 Grid/Cell，不依赖任何表型模块，也不存答案：
- build_header_tree：从真实 row/col/rowspan/colspan 建表头父子树；
- row_roles：表头/分段/分组/小计/明细/注释/编号锚；
- col_roles：文字/数值/百分比/金额/日期/区间/空列；
- parse_value：千分位、括号负、百分号、区间、≤/≥、缺测符；
- close_table：合计=明细之和、资产=负债+权益；
- structure：从 Grid 真实 spans 生成结构 JSON。

设计原则：函数返回“判据 + 位置 + 原文”，不返回某道题的答案。
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .grid import (Cell, Grid, trim_rows, normalize_structure_text,
                   trim_structure_header_rows, structure_header_start,
                   drop_leading_title_cell, align_year_header,
                   is_placeholder_header)


_MISSING = {"-", "--", "—", "–", "－", "/", "n/a", "n.a.", "不适用", "无", "null", "none"}
_EMPTY = {"", " "}
_TOTAL_RE = re.compile(r"(^|[（(])(合计|总计|小计|total|subtotal|sum)([）)]|$|[:：])", re.I)
_NOTE_RE = re.compile(r"^(注|备注|说明|note|notes|source|资料来源|数据来源)", re.I)
_DATE_RE = re.compile(
    r"^(?:\d{4}[-/年]\d{1,2}(?:[-/月]\d{1,2}日?)?|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})$"
)
_RANGE_RE = re.compile(
    r"^([（(]?[-−]?[\d,，]*\.?\d+[)）]?)\s*(?:[~～]|至|—|–)\s*"
    r"([（(]?[-−]?[\d,，]*\.?\d+[)）]?)$"
)
_COMPARE_RE = re.compile(r"^(≤|>=|≥|<=|＞|＜|>|<)\s*([（(]?[-−]?[\d,，]*\.?\d+[)）]?%?)$")
_SPAN_ROW_RE = re.compile(r"(?:row\s*span|行跨度|跨行(?:数)?)\s*[=:：]?\s*[\"“]?\s*(\d+)", re.I)
_SPAN_COL_RE = re.compile(r"(?:col(?:umn)?\s*span|列跨度|跨列(?:数)?)\s*[=:：]?\s*[\"“]?\s*(\d+)", re.I)


def _norm(s):
    return re.sub(r"[\s\u3000，,。.．:：;；、（）()【】\[\]\"'“”‘’]+", "", str(s or "")).lower()


def _num_token(t):
    """把一个数字 token 转 float；失败返回 None。"""
    t = str(t or "").strip().replace(" ", "").replace("\u00a0", "")
    if not t:
        return None
    neg = False
    if (t.startswith("(") and t.endswith(")")) or (t.startswith("（") and t.endswith("）")):
        neg, t = True, t[1:-1]
    t = t.replace(",", "").replace("，", "").replace("$", "").replace("¥", "")
    t = t.replace("￥", "").replace("€", "").replace("£", "").rstrip("%")
    t = t.replace("−", "-").replace("－", "-")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


@dataclass
class Value:
    raw: str
    kind: str
    number: float | None = None
    low: float | None = None
    high: float | None = None
    unit: str = ""
    ranges: list = field(default_factory=list)

    def as_float(self):
        return self.number

    def to_dict(self):
        return {"raw": self.raw, "kind": self.kind, "number": self.number,
                "low": self.low, "high": self.high, "unit": self.unit,
                "ranges": self.ranges}


def parse_value(text):
    """单元格原文 → 值对象。保留空/缺测/0/区间/比较符的区别。"""
    raw = str(text or "").strip()
    if raw in _EMPTY:
        return Value(raw=raw, kind="empty")
    if raw.lower() in _MISSING:
        return Value(raw=raw, kind="missing")
    if _DATE_RE.match(raw):
        return Value(raw=raw, kind="date")
    m = _COMPARE_RE.match(raw.replace(" ", ""))
    if m:
        op, tok = m.group(1), m.group(2)
        v = _num_token(tok)
        if v is not None:
            low = v if op in ("≥", ">=", "＞") else None
            high = v if op in ("≤", "<=", "＜") else None
            return Value(raw=raw, kind="compare", low=low, high=high,
                         number=v, unit="%" if tok.endswith("%") else "")
    # 组合区间：2.5~3.5；2.6~3.4（一格多段）
    if "；" in raw or ";" in raw:
        parts = [p.strip() for p in re.split(r"[；;]", raw) if p.strip()]
        rs = []
        for p in parts:
            mm = _RANGE_RE.match(p.replace(" ", ""))
            if not mm:
                rs = []
                break
            lo, hi = _num_token(mm.group(1)), _num_token(mm.group(2))
            if lo is None or hi is None:
                rs = []
                break
            rs.append((lo, hi))
        if rs:
            return Value(raw=raw, kind="range_list", ranges=rs)
    m = _RANGE_RE.match(raw.replace(" ", ""))
    if m:
        lo, hi = _num_token(m.group(1)), _num_token(m.group(2))
        if lo is not None and hi is not None:
            return Value(raw=raw, kind="range", low=lo, high=hi)
    # 百分比/金额/普通数值
    t = raw.replace(" ", "").replace("\u00a0", "")
    unit = ""
    if t.endswith("%"):
        unit = "%"
    if t and t[0] in "$¥￥€£":
        unit = unit or t[0]
    v = _num_token(t)
    if v is not None:
        if unit == "%":
            return Value(raw=raw, kind="percent", number=v, unit="%")
        if unit and unit in "$¥￥€£":
            return Value(raw=raw, kind="money", number=v, unit=unit)
        return Value(raw=raw, kind="number", number=v)
    return Value(raw=raw, kind="text")


@dataclass
class HeaderNode:
    text: str
    row: int
    col: int
    rowspan: int
    colspan: int
    children: list = field(default_factory=list)
    parent: "HeaderNode | None" = None
    path: list = field(default_factory=list)

    @property
    def right(self):
        return self.col + max(1, self.colspan) - 1

    @property
    def bottom(self):
        return self.row + max(1, self.rowspan) - 1

    def to_dict(self):
        return {"text": self.text, "row": self.row, "col": self.col,
                "rowspan": self.rowspan, "colspan": self.colspan,
                "path": list(self.path)}


def _header_cells(grid, header_rows):
    out = []
    for c in grid.cells:
        if c.row >= header_rows or c.col >= grid.col_count:
            continue
        t = (c.text or "").strip()
        if not t:
            continue
        # 表头里的合并格若伸进数据区，树只取表头段；原始 span 保留在 node 上
        hspan = max(1, min(header_rows - c.row, int(c.rowspan or 1)))
        out.append(HeaderNode(text=t, row=int(c.row), col=int(c.col),
                              rowspan=hspan, colspan=max(1, int(c.colspan or 1))))
    return out


def build_header_tree(grid: Grid, header_rows=None):
    """从 Grid 的真实合并格建表头树。

    父子判据：父行在子行之上、父矩形完全包含子矩形；取面积最小的父。
    不变量：叶子列覆盖 = Grid.col_count；顶层 colspan 之和 = col_count。
    """
    if header_rows is None:
        header_rows = 1
    header_rows = max(1, int(header_rows))
    nodes = _header_cells(grid, header_rows)
    for n in nodes:
        cands = [p for p in nodes
                 if p is not n and p.row < n.row and p.col <= n.col and p.right >= n.right
                 and p.bottom <= n.row]
        if cands:
            p = min(cands, key=lambda x: (x.rowspan * x.colspan, -x.row, x.col))
            n.parent = p
            p.children.append(n)
    roots = [n for n in nodes if n.parent is None]
    leaves = [n for n in nodes if not n.children]

    def walk(n, path):
        n.path = path + ([n.text] if n.text else [])
        for ch in n.children:
            walk(ch, n.path)

    for n in roots:
        walk(n, [])

    columns = {}
    for leaf in leaves:
        for c in range(leaf.col, leaf.right + 1):
            columns.setdefault(c, " / ".join(leaf.path))

    missing = [c for c in range(grid.col_count) if c not in columns]
    top_span = sum(max(1, n.colspan) for n in roots)
    if not nodes:
        status = "empty"
    elif missing or top_span != grid.col_count:
        status = "partial"
    else:
        status = "ok"
    return {
        "header_rows": header_rows,
        "nodes": nodes,
        "roots": roots,
        "leaves": leaves,
        "columns": columns,
        "missing_cols": missing,
        "top_span": top_span,
        "col_count": grid.col_count,
        "status": status,
        "max_depth": max((len(n.path) for n in nodes), default=0),
    }


@dataclass
class RowRole:
    row: int
    label: str
    role: str
    confidence: float = 0.0
    span: int = 1
    numeric: int = 0

    def to_dict(self):
        return {"row": self.row, "label": self.label, "role": self.role,
                "confidence": self.confidence, "span": self.span, "numeric": self.numeric}


def _row_cells(grid, occ, r):
    return [c for c in grid.cells if c.row == r and c.col < grid.col_count and (c.text or "").strip()]


def row_roles(grid: Grid, header_rows=None):
    """给每一行一个角色。只做判据，不回填值。"""
    if header_rows is None:
        header_rows = 1
    header_rows = max(0, int(header_rows))
    occ = grid.occupancy()
    rows = []
    for r in range(grid.row_count):
        cells = _row_cells(grid, occ, r)
        label = ""
        for c in sorted(cells, key=lambda x: x.col):
            label = (c.text or "").strip()
            break
        span = max((int(c.colspan or 1) for c in cells), default=1)
        nums = 0
        for c in cells:
            for cc in range(c.col, min(grid.col_count, c.right + 1)):
                if parse_value(grid.text_at(occ, r, cc)).kind in ("number", "percent", "money", "range", "range_list", "compare"):
                    nums += 1
                    break
        if r < header_rows:
            role, conf = "header", 1.0
        elif not label and not cells:
            role, conf = "blank", 1.0
        elif _NOTE_RE.match(label):
            role, conf = "note", 1.0
        elif label.startswith("其中") or "其中：" in label or "其中:" in label:
            role, conf = "subgroup", 0.85
        elif _TOTAL_RE.search(label):
            role, conf = "total", 0.95
        elif span >= max(2, int(grid.col_count * 0.6)) and grid.col_count > 1:
            role, conf = "section", 0.8
        elif not nums and len(label) <= 30:
            # 只有首格有字的短行：先判分组；它下面若出现小计，会被 total 规则单独接住
            role, conf = "group", 0.55
        elif re.fullmatch(r"第?\d+[章节条款项]?[.、]?", label) and nums == 0:
            role, conf = "anchor", 0.7
        elif nums:
            role, conf = "data", 0.9
        else:
            role, conf = "text", 0.5
        # 折行标签：上一行是数据/分组，本行只有一段短字，且横向跨过半张表
        # （006 的“单项…应收 / 账款”）——它是上一行的续行，不是 section。
        if role in ("section", "group", "text") and rows and r > header_rows:
            prev = rows[-1]
            wide_label = any(int(c.colspan or 1) >= max(2, int(grid.col_count * 0.5))
                             for c in cells if c.col >= 1)
            if (not nums and len(label) <= 15 and wide_label
                    and prev.role in ("data", "text", "group")):
                role, conf = "continuation", 0.75
        rows.append(RowRole(row=r, label=label, role=role, confidence=conf,
                            span=span, numeric=nums))
    return rows


@dataclass
class ColRole:
    col: int
    role: str
    confidence: float
    header: str = ""
    unit: str = ""
    sample: list = field(default_factory=list)

    def to_dict(self):
        return {"col": self.col, "role": self.role, "confidence": self.confidence,
                "header": self.header, "unit": self.unit, "sample": self.sample}


def col_roles(grid: Grid, header_rows=None, tree=None):
    """按数据区实际值判列角色；表头路径只用于名称/单位。"""
    if header_rows is None:
        header_rows = 1
    header_rows = max(0, int(header_rows))
    occ = grid.occupancy()
    tree = tree or build_header_tree(grid, header_rows)
    out = []
    for c in range(grid.col_count):
        vals = []
        for r in range(header_rows, grid.row_count):
            v = parse_value(grid.text_at(occ, r, c))
            if v.kind not in ("empty", "missing"):
                vals.append(v)
        cnt = Counter(v.kind for v in vals)
        nonempty = sum(cnt.values())
        if not nonempty:
            role, conf = "empty", 1.0
        else:
            # 复合量（n (%) / 均值±SD）不抢数值列；保留 text 让 part 工具处理
            priority = ["percent", "money", "number", "range", "range_list", "compare", "date", "text"]
            role = max(priority, key=lambda k: (cnt.get(k, 0), -priority.index(k)))
            conf = cnt.get(role, 0) / nonempty
        header = tree.get("columns", {}).get(c, "")
        unit = ""
        if "%" in header:
            unit = "%"
        elif re.search(r"[$¥￥€£]|\$'000|千元|万元|百万元", header):
            unit = "money"
        out.append(ColRole(col=c, role=role, confidence=round(conf, 3),
                           header=header, unit=unit,
                           sample=[v.raw for v in vals[:3]]))
    return out


def close_table(grid: Grid, header_rows=None, tol=0.01):
    """表内闭合校验：合计=上方明细之和；资产=负债+权益（标签存在时）。"""
    if header_rows is None:
        header_rows = 1
    header_rows = max(0, int(header_rows))
    occ = grid.occupancy()
    roles = row_roles(grid, header_rows)
    tree = build_header_tree(grid, header_rows)
    col_role = {x.col: x.role for x in col_roles(grid, header_rows, tree=tree)}
    issues = []
    checked = 0

    def val(r, c):
        return parse_value(grid.text_at(occ, r, c))

    # 1) 合计行：向上收同一块里的 data 行，跳过 group/section/continuation；
    #    遇到上一个小计/合计就停，避免把上一块重复加进来。
    for rr in roles:
        if rr.role != "total":
            continue
        detail = []
        j = rr.row - 1
        while j >= header_rows:
            role = roles[j].role
            if role == "total":
                break
            if role in ("data", "text"):
                detail.append(j)
            elif role == "note":
                break
            # group/subgroup/section/continuation/blank 只是块内分隔，继续向上找
            j -= 1
        if len(detail) < 2:
            continue
        detail.reverse()
        for c in range(grid.col_count):
            # 百分比列是构成比，不能按明细求和；表头已写 %/比例 的直接跳过
            hdr = tree.get("columns", {}).get(c, "")
            if col_role.get(c) == "percent" or "%" in hdr or "比例" in hdr or "percent" in hdr.lower():
                continue
            target = val(rr.row, c)
            if target.kind not in ("number", "percent", "money"):
                continue
            nums = []
            for r in detail:
                v = val(r, c)
                if v.kind in ("number", "percent", "money"):
                    nums.append(v.number)
            if len(nums) < 2:
                continue
            got = sum(nums)
            checked += 1
            if abs(got - target.number) > max(tol, abs(target.number) * 1e-6):
                issues.append({"kind": "total_mismatch", "row": rr.row, "col": c,
                               "expected": target.number, "got": round(got, 6),
                               "diff": round(got - target.number, 6),
                               "detail_rows": detail, "label": rr.label})
    # 2) 资产=负债+权益（只在三行标签都出现时检查）
    labels = {r.row: _norm(r.label) for r in roles}
    def find(*keys):
        for r, lab in labels.items():
            if any(k in lab for k in keys):
                return r
        return None
    ar = find("资产总计", "资产合计", "totalassets")
    lr = find("负债合计", "负债总计", "totalliabilities")
    er = find("所有者权益合计", "股东权益合计", "totalownersequity", "totalequity")
    if ar is not None and lr is not None and er is not None:
        for c in range(grid.col_count):
            a, l, e = val(ar, c), val(lr, c), val(er, c)
            if all(x.kind in ("number", "money") for x in (a, l, e)):
                checked += 1
                if abs(a.number - (l.number + e.number)) > max(tol, abs(a.number) * 1e-6):
                    issues.append({"kind": "balance_mismatch", "col": c,
                                   "expected": a.number, "got": round(l.number + e.number, 6),
                                   "diff": round(a.number - l.number - e.number, 6),
                                   "rows": [ar, lr, er]})
    return {"status": "ok" if not issues else "issues", "checked": checked,
            "issues": issues, "rows": [r.to_dict() for r in roles]}


def parse_span_text(text):
    """从格内文字读 RowSpan/ColumnSpan；没有注解返回 None。

    兼容 `RowSpan="3"`、`Row Span="3"`、`行跨度=3`、`Column Span="2"`，
    只读数字，不把注解当答案。
    """
    s = str(text or "")
    rm = _SPAN_ROW_RE.search(s)
    cm = _SPAN_COL_RE.search(s)
    if not rm and not cm:
        return None
    return (int(rm.group(1)) if rm else 1,
            int(cm.group(1)) if cm else 1)


def strip_excel_frame(grid: Grid):
    """剥离 Excel 截图的“列字母表头行”和“行号列”。

    判据：
    - 前 3 行里出现 A,B,C,D... 连续单字母，视为列字母表头行；
    - 前 2 列里出现 1,2,3... 连续编号，且不是表头文字，视为 Excel 行号列。
    只做几何平移，不改文字；返回 (新 Grid, 说明)。
    """
    nrow, ncol = grid.row_count, grid.col_count
    occ = grid.occupancy()
    header_row = None
    header_letters = []
    for r in range(min(3, nrow)):
        seq = [(grid.text_at(occ, r, c) or "").strip() for c in range(min(12, ncol))]
        letters = [x for x in seq if re.fullmatch(r"[A-Z]", x)]
        if len(letters) >= 4 and letters == [chr(65 + i) for i in range(len(letters))]:
            header_row, header_letters = r, letters
            break

    row_num_col = None
    for c in range(min(2, ncol)):
        vals = [(grid.text_at(occ, r, c) or "").strip() for r in range(nrow)]
        nums = [int(v) for v in vals if re.fullmatch(r"\d+", v)]
        if len(nums) >= 3 and len(set(nums)) >= 3 and min(nums) == 1:
            # 必须是连续编号（允许 OCR 漏一行，但覆盖率要够）
            if len(set(nums)) >= max(3, (max(nums) - min(nums) + 1) * 0.6):
                row_num_col = c
                break

    if header_row is None and row_num_col is None:
        return grid, {"header_row": None, "header_letters": [], "row_number_col": None,
                      "dropped_rows": 0, "dropped_cols": 0}

    cells = []
    for c in grid.cells:
        if header_row is not None and c.row == header_row:
            continue
        if row_num_col is not None and c.col == row_num_col:
            continue
        r = c.row - (1 if header_row is not None and c.row > header_row else 0)
        cc = c.col - (1 if row_num_col is not None and c.col > row_num_col else 0)
        cells.append(Cell(c.text, r, cc, c.rowspan, c.colspan))

    rows_hint = nrow - (1 if header_row is not None else 0)
    cols_hint = len(header_letters) if header_letters else (ncol - (1 if row_num_col is not None else 0))
    out = Grid(cells=cells, caption=grid.caption, page=grid.page, source=grid.source,
               rows_hint=max(0, rows_hint), cols_hint=max(1, cols_hint))
    out = trim_rows(out)
    return out, {"header_row": header_row, "header_letters": header_letters,
                 "row_number_col": row_num_col,
                 "dropped_rows": 1 if header_row is not None else 0,
                 "dropped_cols": 1 if row_num_col is not None else 0}


def _annotations(cells):
    out = []
    for c in cells:
        sp = parse_span_text(c.text)
        if sp:
            out.append((c, sp[0], sp[1]))
    return out


def span_from_grid(grid: Grid):
    """把格内 RowSpan/ColumnSpan 注解提升为真实 rowspan/colspan。

    返回 `(new_grid, report)`。步骤：
    1. 剥离 Excel 列字母表头行与行号列；
    2. 合并相邻的重复注解碎片（OCR 把一个合并格拆成两格）；
    3. 应用注解跨度，删除被合并格覆盖的空格/碎片；
    4. 输出仍保留注解原文，不生成任何答案。
    """
    g, frame = strip_excel_frame(grid)
    cells = [Cell(c.text, c.row, c.col, c.rowspan, c.colspan) for c in g.cells]
    cells.sort(key=lambda c: (c.row, c.col, -(c.rowspan * c.colspan)))

    # 2) 横向重复注解碎片：同一行、相邻、文字归一相同、跨度相同 → 合并
    def nt(s):
        return re.sub(r"[\s\"“”]+", "", str(s or "")).lower()

    merged = 0
    out = []
    for c in cells:
        if out:
            p = out[-1]
            sp_p, sp_c = parse_span_text(p.text), parse_span_text(c.text)
            if (sp_p and sp_c and p.row == c.row
                    and p.col + max(1, p.colspan) == c.col
                    and nt(p.text) == nt(c.text) and sp_p == sp_c):
                p.colspan = max(1, p.colspan) + max(1, c.colspan)
                merged += 1
                continue
        out.append(c)
    cells = out

    # 3) 先应用注解跨度，再清掉被覆盖的格子
    anns = _annotations(cells)
    for c, rs, cs in anns:
        c.rowspan = max(1, int(c.rowspan or 1), rs)
        c.colspan = max(1, int(c.colspan or 1), cs)
        # 注解不能超出表体；超出部分裁掉，避免 row_count 被撑大
        c.rowspan = max(1, min(c.rowspan, max(1, g.row_count - c.row)))

    ann_ids = {id(c) for c, _, _ in anns}
    kept = []
    removed = 0
    for c in cells:
        covered_by = None
        for a, _, _ in anns:
            if a is c:
                continue
            if (a.row <= c.row and a.col <= c.col
                    and a.row + max(1, a.rowspan) > c.row
                    and a.col + max(1, a.colspan) > c.col):
                covered_by = a
                break
        if covered_by is not None:
            # 被覆盖的另一个注解碎片：把文字并入主格，避免丢 Span 信息
            if id(c) in ann_ids and nt(c.text) not in nt(covered_by.text):
                covered_by.text = (covered_by.text + " " + c.text).strip()
                covered_by.rowspan = max(covered_by.rowspan, c.rowspan)
                covered_by.colspan = max(covered_by.colspan, c.colspan)
            removed += 1
            continue
        kept.append(c)

    outg = Grid(cells=kept, caption=g.caption, page=g.page, source=g.source,
                rows_hint=g.row_count, cols_hint=g.col_count)
    outg.rows_hint = g.row_count
    return outg, {"frame": frame, "annotations": len(anns),
                  "merged_fragments": merged, "removed_covered": removed}


_FOOTER_RE = re.compile(
    r"(打印日期|打印时间|页码|第\s*\d+\s*页|page\s*\d+|单位\s*[:：]|注\s*[:：])",
    re.I)


def _row_anchors(grid, occ, r):
    """该行真实锚定格（不是被合并覆盖的重复文字）。"""
    out = []
    for c in grid.cells:
        if c.row != r or c.col >= grid.col_count:
            continue
        if (c.text or "").strip():
            out.append(c)
    return sorted(out, key=lambda x: x.col)


_HEADER_ALIASES = {
    "nr": "Nr.",
    "no": "No.",
    "no.": "No.",
    "% rp* % ar*": "% RI* % AR*",
}


def normalize_text(text):
    """空白归一：换行/制表/连续空格压成一个空格。"""
    s = str(text or "").replace("\xa0", " ").replace("\u3000", " ")
    return re.sub(r"\s+", " ", s).strip()


def normalize_header_text(text):
    """表头文字归一：去换行、去前后空白、常见缩写补点。"""
    s = normalize_text(text)
    s = s.strip(" :：")
    return _HEADER_ALIASES.get(s.lower(), s)


def header_path_text(grid: Grid, col, header_rows=None):
    """按列号取表头路径，返回最深层的非空表头文字。"""
    hr = max(1, int(header_rows or 1))
    occ = grid.occupancy()
    vals = []
    for r in range(min(hr, grid.row_count)):
        cell = grid.cell_at(occ, r, col)
        if cell is not None and (cell.text or "").strip():
            v = normalize_text(cell.text)
            if v and v not in vals:
                vals.append(v)
    return " / ".join(vals)


def visible_columns(grid: Grid):
    """可见主表列数：只数主表表头，不把页脚/打印日期算进去。

    返回 `{col_count, header_row, columns, reason}`。判据全部来自 Grid：
    - 表头行 = 前 4 行里第一行有 >=2 个非空锚定格；
    - 表头横向跨度 = 表头行及下一行锚定格的最大 col+colspan；
    - 尾列如果是“打印日期/页码/注”等页脚，裁掉；
    - 首列是 1,2,3… 连续编号的清单表，按首个数据行的锚定格数计列；
    - 尾列全空但属于表体时，保留 Grid 的 col_count。
    """
    if not grid.cells:
        return {"col_count": 0, "header_row": None, "columns": [], "reason": "empty"}
    occ = grid.occupancy()
    header_row = 0
    for r in range(min(4, grid.row_count)):
        if len(_row_anchors(grid, occ, r)) >= 2:
            header_row = r
            break

    # 表头跨度：表头行 + 下一行（多级表头）
    ext = 0
    for r in range(header_row, min(header_row + 2, grid.row_count)):
        for c in _row_anchors(grid, occ, r):
            if _FOOTER_RE.search(c.text or ""):
                continue
            ext = max(ext, c.col + max(1, c.colspan))
    if ext <= 0:
        ext = grid.col_count

    # 末列是否页脚：只在该列文字全部是页脚词时裁掉
    last_texts = [(c.text or "").strip() for c in grid.cells if c.col == grid.col_count - 1 and (c.text or "").strip()]
    trailing_footer = bool(last_texts) and all(_FOOTER_RE.search(t) for t in last_texts)

    # 清单表：首列从 1 开始连续编号，列数按首个数据行的锚定格数
    first_col_rows = []
    for r in range(header_row, min(header_row + 8, grid.row_count)):
        cs = [c for c in _row_anchors(grid, occ, r) if c.col == 0]
        if cs and re.fullmatch(r"\d+", (cs[0].text or "").strip()):
            first_col_rows.append(int((cs[0].text or "").strip()))
    serial = len(first_col_rows) >= 3 and min(first_col_rows) == 1

    if serial:
        data_row = next((r for r in range(header_row, grid.row_count)
                         if any(c.col == 0 and re.fullmatch(r"\d+", (c.text or "").strip())
                                for c in _row_anchors(grid, occ, r))), header_row)
        cols = [c.col for c in _row_anchors(grid, occ, data_row)
                if not _FOOTER_RE.search(c.text or "")]
        if len(cols) >= 2:
            return {"col_count": len(cols), "header_row": header_row,
                    "columns": sorted(set(cols)), "reason": "serial_first_col"}

    if trailing_footer:
        return {"col_count": ext, "header_row": header_row,
                "columns": list(range(ext)), "reason": "footer_col_trimmed"}
    return {"col_count": max(ext, grid.col_count), "header_row": header_row,
            "columns": list(range(max(ext, grid.col_count))), "reason": "header_span"}


def visible_table(grid: Grid):
    """可见主表边界：表头行、首末数据行、左右列。"""
    vc = visible_columns(grid)
    occ = grid.occupancy()
    filled = [r for r in range(grid.row_count) if _row_anchors(grid, occ, r)]
    last = max(filled) if filled else -1
    return {"header_row": vc.get("header_row"), "first_row": 0, "last_row": last,
            "col_count": vc.get("col_count"), "columns": vc.get("columns"),
            "reason": vc.get("reason")}


def detect_header_rows(grid: Grid, max_scan=4):
    """从顶部选表头行：首行 + 之后第一行 ≥3 个非空格。

    中间若有“只有左边 1–2 格”的行（如每校重复的 School/Board 数据行），
    它不是表头，跳过；避免把数据行当表头。
    """
    occ = grid.occupancy()
    rows = [0]
    for r in range(1, min(max_scan, grid.row_count)):
        vals = [(grid.text_at(occ, r, c) or "").strip() for c in range(grid.col_count)]
        n = sum(1 for v in vals if v)
        if n >= 3:
            rows.append(r)
            break
    return rows


def structure_rows(grid: Grid, row_indices):
    """按指定真实表头行生成结构；跳过数据行，未被子行覆盖的父格补 rowspan。"""
    if not row_indices:
        return structure(grid, header_rows=None)
    payload = structure(grid, header_rows=max(row_indices) + 1)
    src = payload.get("cells", [])
    out = []
    for new_r, old_r in enumerate(row_indices):
        row_cells = [dict(d) for d in src if int(d.get("row", -1)) == int(old_r)]
        next_cells = ([dict(d) for d in src if int(d.get("row", -1)) == int(row_indices[new_r + 1])]
                      if new_r + 1 < len(row_indices) else [])
        for d in row_cells:
            d["row"] = new_r
            if next_cells:
                lo, hi = int(d["col"]), int(d["col"]) + max(1, int(d["colspan"]))
                overlap = any(lo < int(x["col"]) + max(1, int(x["colspan"]))
                              and int(x["col"]) < hi for x in next_cells)
                if not overlap:
                    d["rowspan"] = int(row_indices[new_r + 1]) - int(old_r)
            out.append(d)
    rows = max((d["row"] + max(1, d["rowspan"]) for d in out), default=0)
    cols = max((d["col"] + max(1, d["colspan"]) for d in out), default=0)
    return {"row_count": rows, "col_count": cols, "cells": out}


def structure_auto(grid: Grid):
    """自动取“年份说明行 + 年份行”作为财务表头窗口；找不到则 None。

    用于页眉含公司名/单位、表头从中间开始的报表；不绑定具体文件或列号。
    """
    occ = grid.occupancy()
    for r in range(min(grid.row_count, 20)):
        vals = [(grid.text_at(occ, r, c) or "").strip() for c in range(grid.col_count)]
        years = [v for v in vals if re.fullmatch(r"(?:19|20)\d{2}[E]?", v)]
        if len(years) >= 2:
            start = r
            if r > 0:
                prev = " ".join((grid.text_at(occ, r - 1, c) or "").strip()
                                for c in range(grid.col_count))
                if re.search(r"year|年度|年份|as of|december", prev, re.I):
                    start = r - 1
            return structure(grid, header_rows=r + 1)
    return None


def structure(grid: Grid, header_rows=None, max_rows=None, clamp_header=True,
              normalize_spans=True):
    """从 Grid 真实 spans 生成结构；不手写 Cell 列表。"""
    if normalize_spans:
        grid, _ = span_from_grid(grid)
    cells = sorted(grid.cells, key=lambda c: (c.row, c.col))
    cells = [c for c in cells if (c.text or "").strip()]
    if header_rows is not None:
        header_rows = trim_structure_header_rows(grid, header_rows)
        cells = [c for c in cells if c.row < int(header_rows)]
    if max_rows is not None:
        cells = [c for c in cells if c.row < int(max_rows)]
    out = []
    for c in cells:
        rs = max(1, int(c.rowspan or 1))
        if clamp_header and header_rows is not None:
            rs = max(1, min(rs, int(header_rows) - c.row))
        text = (c.text or "").strip()
        if header_rows is not None:
            text = normalize_structure_text(text)
        if is_placeholder_header(text):
            rs = 1
        out.append({"text": text, "row": int(c.row), "col": int(c.col),
                    "rowspan": rs, "colspan": max(1, int(c.colspan or 1))})
    if out and header_rows is not None and max_rows is None:
        start = structure_header_start(grid, header_rows)
        if start > 0:
            out = [d for d in out if int(d["row"]) >= start]
            for d in out:
                d["row"] = max(0, int(d["row"]) - start)
        out = align_year_header(drop_leading_title_cell(out))
    rows = max((d["row"] + d["rowspan"] for d in out), default=0)
    cols = max((d["col"] + d["colspan"] for d in out), default=0)
    return {"row_count": rows, "col_count": cols, "cells": out}
