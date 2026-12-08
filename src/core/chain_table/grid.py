# -*- coding: utf-8 -*-
"""统一表格模型：以逻辑坐标（row/col + rowspan/colspan）为中心。
所有下游解法只认这个模型，不认 markdown / 不认 rows[x].cells[y]。
"""
from dataclasses import dataclass, field
from html.parser import HTMLParser
import re
import unicodedata


@dataclass
class Cell:
    text: str
    row: int
    col: int
    rowspan: int = 1
    colspan: int = 1

    @property
    def bottom(self):
        return self.row + self.rowspan - 1

    @property
    def right(self):
        return self.col + self.colspan - 1

    def to_dict(self):
        return {"text": self.text, "row": self.row, "col": self.col,
                "rowspan": self.rowspan, "colspan": self.colspan}


@dataclass
class Grid:
    cells: list = field(default_factory=list)
    caption: str = ""
    page: int = 0
    source: str = ""
    rows_hint: int = 0   # 解析器给出的权威行列数（优先于几何推算）
    cols_hint: int = 0

    # ---------- 基本几何 ----------
    def occupancy(self):
        occ = {}
        for c in self.cells:
            for i in range(c.rowspan):
                for j in range(c.colspan):
                    occ[(c.row + i, c.col + j)] = c
        return occ

    def _widths(self):
        w = {}
        per_row_cells = {}
        for c in self.cells:
            w[c.row] = w.get(c.row, 0) + c.colspan
            per_row_cells.setdefault(c.row, []).append(c)
        return w, per_row_cells

    @property
    def row_count(self):
        if self.rows_hint:
            return max(self.rows_hint, max((c.row + c.rowspan for c in self.cells), default=0))
        if not self.cells:
            return 0
        return max(c.row + c.rowspan for c in self.cells)

    @property
    def col_count(self):
        """逻辑列数：解析器给了权威列数就用它；否则取各行 colspan 之和的最大值，
        并剔除“整行只有一个合并格”的标题行。"""
        if self.cols_hint:
            return self.cols_hint
        w, per_row = self._widths()
        if not w:
            return 0
        candidates = []
        for r, width in w.items():
            cells = per_row[r]
            if len(cells) == 1 and cells[0].colspan > 1 and len(w) > 2:
                continue  # 跨整表的标题行，不代表真实列数
            candidates.append(width)
        if not candidates:
            candidates = list(w.values())
        return max(candidates)

    # ---------- 取值 ----------
    def text_at(self, occ, r, c):
        cell = occ.get((r, c))
        return cell.text if cell else ""

    def label_text(self, occ, r):
        """按“最像行标签的列”取文本，不默认 col 0；找不到时退回 col 0。"""
        try:
            from .table_geo import label_column
            c = getattr(self, "_label_col_cache", None)
            if c is None:
                c = label_column(self)
                self._label_col_cache = c
            return self.text_at(occ, r, c) if c is not None else ""
        except Exception:
            return self.text_at(occ, r, 0)


    def segs(self, occ, r, c):
        """格内分段：按换行切、去空段，返回 [(idx, text)]。

        一个格子里常有多段（"任务<br>完成描述<br>成果：xxx"），
        seg 是让模型指到段的定位单位，段号从 0 起。
        """
        raw = self.text_at(occ, r, c) or ""
        parts = [p.strip() for p in raw.splitlines() if p.strip()]
        return list(enumerate(parts))

    def cell_at(self, occ, r, c):
        """返回覆盖 (r,c) 的单元格（含合并），没有则 None"""
        return occ.get((r, c))

    def row_texts(self, occ, r):
        out = []
        for c in range(self.col_count):
            cell = occ.get((r, c))
            if cell is not None and cell.row == r and cell.col == c:
                out.append(cell.text)
        return out

    def caption_rows(self, ratio=0.6):
        """跨大半张表的单格行＝标题/说明行，不能当表头用"""
        out = set()
        w = max(1, self.col_count)
        for c in self.cells:
            if c.colspan >= ratio * w and c.colspan > 1:
                out.add(c.row)
        return out

    def auto_caption(self):
        """标题识别（全部由代码判定，不靠模型）：
        1) 第一行是单格跨大半张表 → 就是标题；
        2) 首列有纵向跨多行的段落标签（如 'Program 1.1: …' 独占一块）→ 当标题；
        3) 只认表内文本，表外标题由 OCR 全文兜底。
        """
        if self.caption:
            return self.caption
        if 0 in self.caption_rows():
            occ = self.occupancy()
            for c in range(self.col_count):
                v = (self.text_at(occ, 0, c) or "").strip()
                if v:
                    return v

        # 首列长文本 + 其余列全空 = 分区标题（如 'Program 1.1: Food regulatory …'）
        occ = self.occupancy()
        for r in range(min(4, self.row_count)):
            row_cells = [c for c in self.cells if c.row <= r < c.row + c.rowspan]
            texts = [(c.col, (c.text or "").strip()) for c in row_cells]
            first = [t for t in texts if t[0] == 0 and t[1]]
            rest = [t for t in texts if t[0] > 0 and t[1]]
            if len(first) == 1 and not rest and len(first[0][1]) >= 15:
                return first[0][1]

        # col0 锚点跨多行且该行无其它列锚点
        for r in range(min(5, self.row_count)):
            head = occ.get((r, 0))
            if head is None or head.col != 0 or head.rowspan < 2:
                continue
            others = [c for c in self.cells if c.row == r and c.col > 0]
            if others:
                continue
            t = (head.text or "").strip()
            if len(t) >= 6:
                return t
        return ""

    def guess_header_rows(self, cap=6):
        """表头行数：跳过全空行，遇到“数字密度高”的行即认为进入数据区。"""
        occ = self.occupancy()
        limit = min(cap, self.row_count)
        for r in range(limit):
            vals = [self.text_at(occ, r, c).strip() for c in range(self.col_count)]
            vals = [v for v in vals if v]
            if not vals:
                continue          # 全空行不算表头
            if len(vals) < 2:
                continue
            nums = sum(1 for v in vals
                       if re.fullmatch(r"[-−—]?[\d,\.]+%?", v.replace(" ", "")))
            if nums >= max(2, len(vals) * 0.5):
                return max(1, r)
        return 1

    def first_nonempty_right(self, occ, cell):
        """逻辑右侧：从 cell 覆盖区右边界 +1 开始找第一个非空"""
        c = cell.right + 1
        while c < self.col_count:
            t = self.text_at(occ, cell.row, c).strip()
            if t:
                return t, (cell.row, c)
            c += 1
        return "", None

    def first_nonempty_below(self, occ, cell):
        r = cell.bottom + 1
        while r < self.row_count:
            t = self.text_at(occ, r, cell.col).strip()
            if t:
                return t, (r, cell.col)
            r += 1
        return "", None

    def first_nonempty_in_col(self, occ, col, start_row=0):
        for r in range(start_row, self.row_count):
            t = self.text_at(occ, r, col).strip()
            if t:
                return t, (r, col)
        return "", None

    def matrix(self):
        occ = self.occupancy()
        return [[self.text_at(occ, r, c) for c in range(self.col_count)]
                for r in range(self.row_count)]

    def header_band_text(self, rows=2):
        occ = self.occupancy()
        buf = []
        for r in range(min(rows, self.row_count)):
            for c in range(self.col_count):
                cell = occ.get((r, c))
                if cell and not (cell.row == r and cell.col == c):
                    continue  # 合并格的延续位置不重复计
                t = self.text_at(occ, r, c).strip()
                if t:
                    buf.append(t)
        return " ".join(dict.fromkeys(buf))

    # ---------- 导出 ----------
    def to_html(self):
        occ = self.occupancy()
        out = ["<table>"]
        for r in range(self.row_count):
            out.append("<tr>")
            c = 0
            while c < self.col_count:
                cell = occ.get((r, c))
                if cell is None or cell.row != r or cell.col != c:
                    c += 1
                    continue
                span = ""
                if cell.rowspan > 1:
                    span += f' rowspan="{cell.rowspan}"'
                if cell.colspan > 1:
                    span += f' colspan="{cell.colspan}"'
                out.append(f"<td{span}>{cell.text}</td>")
                c += cell.colspan
            out.append("</tr>")
        out.append("</table>")
        return "".join(out)

    def to_structure_json(self, header_rows=None, keep=None):
        """按赛题规范输出结构题 JSON。
        header_rows 限定表头范围；keep(cell) 用于“只恢复前 N 行/前 N 列”。
        row_count/col_count 按裁剪后 cells 实际覆盖的范围算，不再写整表值——
        否则会出现“说 25 行、cells 只到第 2 行”的自相矛盾答案。
        """
        cells = sorted(self.cells, key=lambda c: (c.row, c.col))
        cells = [c for c in cells if c.text.strip()]   # 空格不出现在答案里
        if header_rows is not None:
            header_rows = trim_structure_header_rows(self, header_rows)
            cells = [c for c in cells if c.row < header_rows]
        if keep is not None:
            cells = [c for c in cells if keep(c)]
        dicts = []
        occ = self.occupancy() if header_rows is not None else None
        for c in cells:
            d = c.to_dict()
            if header_rows is not None:
                d["text"] = normalize_structure_text(d.get("text", ""))
            # 多层表头：下面几行在该列范围全空 = 这个格子在竖着跨行（如 083 的 Form name）
            if occ is not None:
                bottom = c.row + max(1, c.rowspan)
                if bottom < header_rows and not any(
                        (self.text_at(occ, r, cc) or "").strip()
                        for r in range(bottom, header_rows)
                        for cc in range(c.col, c.col + max(1, c.colspan))) \
                        and not repeated_row_value(self, bottom):
                    d["rowspan"] = header_rows - c.row
                # 组名横跨：下方叶子表头连续覆盖到哪一列，colspan 就补到哪一列
                if bottom < header_rows and c.row == header_rows - 2:
                    end = c.col + max(1, c.colspan)
                    # 同排右边紧邻还有表头格 = 这是自己那一块的组名，不是整行组名
                    sibling = any((self.text_at(occ, c.row, end) or "").strip())
                    if not sibling:
                        while end < self.col_count and any(
                                (self.text_at(occ, r, end) or "").strip()
                                for r in range(bottom, header_rows)):
                            end += 1
                        if end - c.col > d["colspan"]:
                            d["colspan"] = end - c.col
            if is_placeholder_header(d.get("text")):
                d["rowspan"] = 1
            dicts.append(d)
        if dicts and header_rows is not None and keep is None:
            start = structure_header_start(self, header_rows)
            if start > 0:
                dicts = [d for d in dicts if int(d["row"]) >= start]
                for d in dicts:
                    d["row"] = max(0, int(d["row"]) - start)
            dicts = drop_leading_title_cell(dicts)
            dicts = align_year_header(dicts)
        if dicts:
            rows = max(d["row"] + max(1, d["rowspan"]) for d in dicts)
            cols = max(d["col"] + max(1, d["colspan"]) for d in dicts)
        else:
            rows = cols = 0
        return {
            "row_count": rows,
            "col_count": cols,
            "cells": dicts,
        }


# ---------------- 构造器 ----------------
class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.rows = []
        self.cur_row = None
        self.cur_cell = None
        self.buf = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self.depth += 1
            return
        if self.depth != 1:
            return
        if tag == "tr":
            self.cur_row = []
        elif tag in ("td", "th"):
            self.cur_cell = (int(a.get("rowspan", 1) or 1), int(a.get("colspan", 1) or 1))
            self.buf = []
        elif tag == "br" and self.cur_cell:
            # 保留行内换行：一个格子里常有多段（“任务<br>成果：xxx”），
            # 压成空格会把语义段拼成一句，取值时无法按“任务/成果”选段。
            self.buf.append("\n")

    def handle_endtag(self, tag):
        if tag == "table":
            self.depth -= 1
            if self.depth < 0:
                self.depth = 0
            return
        if self.depth != 1:
            return
        if tag in ("td", "th") and self.cur_cell and self.cur_row is not None:
            text = re.sub(r"[ \t]+", " ", "".join(self.buf)).strip()
            self.cur_row.append((text, self.cur_cell[0], self.cur_cell[1]))
            self.cur_cell = None
            self.buf = []
        elif tag == "tr" and self.cur_row is not None:
            self.rows.append(self.cur_row)
            self.cur_row = None

    def handle_data(self, data):
        if self.depth == 1 and self.cur_cell:
            self.buf.append(data)


_SYM_ONLY = {"$", "¥", "€", "£", "%", "#", "us$", "rmb", "元"}


_YEAR_HEADER_RE = re.compile(r"^(?:19|20)\d{2}[E]?$")


def structure_header_start(grid, header_rows):
    """结构表头窗口起点：跳过公司名/单位等页眉，落到财务年份表头。

    找到第一行含 ≥2 个 4 位年份的表头；若上一行是 "Year Ended / 年度 / 年份"
    这类年份说明，则从上一行开始。只用于结构题，不改数据格。
    """
    if header_rows is None:
        return 0
    occ = grid.occupancy()
    hr = min(int(header_rows), grid.row_count)
    for r in range(hr):
        vals = [(grid.text_at(occ, r, c) or "").strip() for c in range(grid.col_count)]
        years = [v for v in vals if _YEAR_HEADER_RE.match(v)]
        if len(years) >= 2:
            if r > 0:
                prev = " ".join((grid.text_at(occ, r - 1, c) or "").strip()
                                for c in range(grid.col_count))
                if re.search(r"year|年度|年份|as of|december", prev, re.I):
                    return r - 1
            return r
    return 0


def align_year_header(dicts):
    """把 “Year Ended / 年份” 标签的 colspan 对齐到下方真实年份列。"""
    years = [d for d in dicts if _YEAR_HEADER_RE.match(str(d.get("text") or "").strip())]
    if len(years) < 2:
        return dicts
    ycols = [int(d.get("col", 0)) for d in years]
    left, right = min(ycols), max(ycols)
    for d in dicts:
        t = str(d.get("text") or "")
        if ("Year Ended" in t or "年度" in t or "年份" in t) and int(d.get("row", 0)) < min(int(y.get("row", 0)) for y in years):
            d["col"] = left
            d["colspan"] = right - left + 1
    return dicts


def drop_leading_title_cell(dicts):
    """表头行是“标题 + 多个年份”时，去掉最左的整表标题格。

    只去真正的标题（含“表/图/单位/来源/Table/Figure”或横跨多列），
    首列表头标签（如“盈利预测和财务指标”“项目”）要保留。
    """
    if not dicts:
        return dicts
    row0 = [d for d in dicts if d.get("row") == 0]
    years = [d for d in row0 if _YEAR_HEADER_RE.match(str(d.get("text") or "").strip())]
    if len(years) < 2:
        return dicts
    _TITLE_RE = re.compile(r"表|图|单位|来源|Table|Figure|Source|US\$|人民币", re.I)
    out = []
    for d in dicts:
        if d.get("row") == 0 and d.get("col") == 0:
            t = str(d.get("text") or "").strip()
            span = int(d.get("colspan") or 1)
            if span >= 2 or (len(t) >= 4 and _TITLE_RE.search(t)):
                continue
        out.append(d)
    return out


def is_placeholder_header(text):
    """XXX/TBD/N/A 等占位表头不做纵向合并推断。"""
    t = re.sub(r"\s+", "", str(text or "")).upper()
    return bool(re.fullmatch(r"X{2,}|TBD|N/?A|待定|未知", t))


def repeated_row_value(grid, row, min_count=3):
    """该行是否有同一个短值在 ≥min_count 列重复（Base/MoE 这类变体行）。"""
    occ = grid.occupancy()
    vals = [(grid.text_at(occ, row, c) or "").strip() for c in range(grid.col_count)]
    vals = [v for v in vals if v and len(v) <= 20 and not re.fullmatch(r"[-−—–]|\(?-?[\d,]+(\.\d+)?\)?", v)]
    if not vals:
        return False
    return max(vals.count(v) for v in set(vals)) >= min_count


def trim_structure_header_rows(grid, header_rows):
    """裁掉被误算进表头的尾部数据行/分段行。

    只看真实 Grid 的尾部行，不写死行号：
    - 行内非空格 ≤2 且位于第 3 行以后：多为 “High Risk Errors” 这类分段标题；
    - 行内 ≥3 格、首格是唯一行标签，其余出现 ≥2 个数值/短横线或重复短值：
      多为 “Architecture | - | MoE | MoE | MoE” 这类数据行。
    这些行不是表头，留在结构题里会把 row_count/rowspan 撑大。
    """
    if header_rows is None:
        return None
    hr = int(header_rows)
    occ = grid.occupancy()
    while hr > 1:
        row = hr - 1
        vals = [(grid.text_at(occ, row, c) or "").strip() for c in range(grid.col_count)]
        vals = [v for v in vals if v]
        if len(vals) <= 2 and row >= 3:
            hr -= 1
            continue
        if len(vals) >= 3:
            # 年份行是真正的表头（2015/2016/2017），不能当数据行裁掉
            if sum(1 for v in vals if _YEAR_HEADER_RE.match(v)) >= 2:
                break
            first, rest = vals[0], vals[1:]
            # 首值自己就在多列重复 → 是叶子表头（Predicted/Fail/Pass），不是行标签
            if vals.count(first) > 1:
                break
            numlike = sum(1 for v in rest
                          if re.fullmatch(r"[-−—–]|\(?-?[\d,]+(\.\d+)?\)?", v))
            repeat = max((rest.count(v) for v in set(rest)), default=0)
            if numlike >= 2 or (repeat >= 2 and numlike >= 1):
                hr -= 1
                continue
        break
    return hr


def normalize_structure_text(text):
    """结构题表头文本的通用归一：脚注数字、单位后缀、括号空格。

    只处理“表头标签”的排版噪声，不改动任何数值/数据格；调用方需保证只在
    结构题 header 区使用。规则来自 OCR 表头的常见形态，不针对具体表：
    - MDE/s1 / FPS2 / Error3 → 去掉行尾脚注数字；
    - Density / g/m³ → 去掉单位后缀（单位仍可从原格读取，结构题金标只保留字段名）；
    - Variable Names(units) → 括号前补空格。
    """
    s = (text or "").strip()
    if not s:
        return text

    # 括号前空格：只处理“字母(字母)”，避免拆开公式/型号
    s = re.sub(r"(?<=[A-Za-z])\((?=[A-Za-z])", " (", s)

    # 行尾脚注数字：仅当左侧是“斜杠路径 / 全大写缩写 / 短首字母大写词”
    m = re.fullmatch(r"([A-Za-z][A-Za-z0-9/%.\-]{0,12})([1-9])", s)
    if m and ("/" in m.group(1) or m.group(1).isupper()
              or (3 <= len(m.group(1)) <= 6 and m.group(1)[0].isupper())):
        s = m.group(1)

    # “字段 / 单位” → 字段；右侧必须是单位形态（含数字/°/上标/斜杠），
    # 避免把 “Name / Description” 这类并列字段误删。
    m = re.fullmatch(
        r"([A-Za-z][A-Za-z ,\-]{1,30})\s*/\s*([gGmMkK°µμ$¥€£][A-Za-z0-9°/³²·.,$\-]{0,15})",
        s)
    if m:
        unit = m.group(2)
        if (any(ch.isdigit() for ch in unit) or "/" in unit
                or "°" in unit or "³" in unit or "²" in unit
                or unit[0] in "$¥€£"):
            s = m.group(1).strip()
    return s


def drop_symbol_cols(grid):
    """整列只有货币/百分号等装饰符号 → 删列并左移其余格。

    PDF 文本层常把 "$" 单独成列（077 每一年数值前都有一列 $）。它既不是表头、
    也不是数据：留着会让“年份→列”的映射整体错位，取值落到空列（E_empty_cell）。
    依据：ICDAR 框分配要求每个逻辑格落在自己的列区间；纯符号列是排版噪声，
    不是 cell，归一化阶段就该去掉。
    """
    occ = grid.occupancy()
    nrow, ncol = grid.row_count, grid.col_count
    drop = []
    for c in range(ncol):
        vals, spans, ok = [], [], True
        for r in range(nrow):
            cell = occ.get((r, c))
            if not cell:
                continue
            spans.append(cell.colspan)
            t = (cell.text or "").strip()
            if t:
                vals.append(t.lower())
        if len(vals) >= 3 and all(v in _SYM_ONLY for v in vals) and all(s == 1 for s in spans):
            drop.append(c)
    if not drop:
        return grid
    dead = set()
    for c in drop:
        for r in range(nrow):
            cell = occ.get((r, c))
            if cell:
                dead.add(id(cell))
    grid.cells = [x for x in grid.cells if id(x) not in dead]
    for x in grid.cells:
        x.col -= sum(1 for d in drop if d < x.col)
    if grid.cols_hint:
        grid.cols_hint = max(1, grid.cols_hint - len(drop))
    return grid


def trim_rows(grid):
    """去掉首尾整行为空的解析噪声（不影响列坐标，故行号语义基本不变）"""
    occ = grid.occupancy()
    filled = [r for r in range(grid.row_count)
              if any(grid.text_at(occ, r, c).strip() for c in range(grid.col_count))]
    if not filled:
        return grid
    r0, r1 = min(filled), max(filled)
    if r0 == 0 and r1 == grid.row_count - 1:
        return grid
    cells = [Cell(c.text, c.row - r0, c.col, c.rowspan, c.colspan)
             for c in grid.cells if r0 <= c.row <= r1]
    return Grid(cells=cells, caption=grid.caption, page=grid.page,
                source=grid.source, rows_hint=r1 - r0 + 1,
                cols_hint=grid.col_count)


def expand_rows(grid):
    """把“一行里塞了多行文字”的表格按换行拆成物理行。
    论文/财报表格常没有横线，解析器会把 N 个子行合并成一个 cell。
    只在整行都没有纵向合并时展开，避免破坏真实 rowspan。
    """
    occ = grid.occupancy()
    out_rows = []          # [(list[(text,col,colspan)])]
    changed = False

    for r in range(grid.row_count):
        row_cells = [c for c in grid.cells if c.row == r]
        if not row_cells:
            out_rows.append([])
            continue
        n = max((len(c.text.split("\n")) for c in row_cells), default=1)
        if n <= 1 or any(c.rowspan > 1 for c in row_cells):
            out_rows.append([(c.text, c.col, c.colspan) for c in row_cells])
            continue
        changed = True
        for i in range(n):
            newrow = []
            for c in row_cells:
                lines = [x.strip() for x in c.text.split("\n")]
                if len(lines) < n:
                    # 行数少于数据行 → 这是分组标签（如 "Business Writing (办公文本)"）
                    # 整体贴在首行，其余行留空，避免把标签切成碎片
                    txt = " ".join([x for x in lines if x]) if i == 0 else ""
                else:
                    txt = lines[i] if i < len(lines) else ""
                newrow.append((txt.strip(), c.col, c.colspan))
            out_rows.append(newrow)

    if not changed:
        return grid

    cells, occ2 = [], set()
    for r, row in enumerate(out_rows):
        for text, col, span in row:
            c = col
            while (r, c) in occ2:
                c += 1
            cells.append(Cell(text, r, c, 1, span))
            for j in range(span):
                occ2.add((r, c + j))
    return Grid(cells=cells, caption=grid.caption, page=grid.page,
                source=grid.source, rows_hint=len(out_rows),
                cols_hint=grid.col_count)


def logical_tables(html):
    """一个 <table> 里上下摞着两张逻辑表时切开（典型：顶部 Variables 键值块 + 主表）。

    依据 TableFormer 的两段式：表定位（页面里有几张表）与结构分解分开做；
    一张 HTML 表里出现“第 0 列从某行起纵向跨很多行”的锚点，就是主表行头列，
    它上面的行属于另一张（键值）表。

    触发条件保守：切点 ≥2 行、上面至少 4 个非空格且有相邻的“标签-值”对、
    下面至少 5 行，否则原样返回。
    """
    rows = re.findall(r"<tr.*?</tr>", html, re.S | re.I)
    if len(rows) < 7:
        return [html]
    spans = []
    for tr in rows:
        m = re.search(r"<t[dh][^>]*rowspan\s*=\s*[\"']?(\d+)", tr, re.I)
        spans.append(int(m.group(1)) if m else 1)
    k = None
    for i in range(2, len(rows) - 4):
        if spans[i] >= 5 and len(rows) - i >= 5:
            k = i
            break
    if k is None:
        return [html]

    head = "".join(rows[:k])
    texts = [re.sub(r"<[^>]+>", "", t).strip() for t in re.findall(r"<t[dh][^>]*>.*?</t[dh]>", head, re.S | re.I)]
    texts = [t for t in texts if t]
    if len(texts) < 4:
        return [html]
    # 上面那段要有“标签-值”相邻对（键值块），不是一句跨列标题
    pairs = sum(1 for a, b in zip(texts, texts[1:]) if a and b)
    if pairs < 2:
        return [html]
    return ["<table>" + "".join(rows[:k]) + "</table>",
            "<table>" + "".join(rows[k:]) + "</table>"]


def grid_from_html(html, caption="", page=0, source=""):
    p = _TableParser()
    p.feed(html)
    rows = [r for r in p.rows if r]
    cells, occ = [], {}
    for r, row in enumerate(rows):
        c = 0
        for text, rs, cs in row:
            while (r, c) in occ:
                c += 1
            cells.append(Cell(text, r, c, max(1, rs), max(1, cs)))
            for i in range(max(1, rs)):
                for j in range(max(1, cs)):
                    occ[(r + i, c + j)] = True
            c += max(1, cs)
    return Grid(cells=cells, caption=caption, page=page, source=source)


def grid_from_matrix(matrix, caption="", page=0, source=""):
    cells = []
    for r, row in enumerate(matrix):
        for c, text in enumerate(row):
            t = "" if text is None else str(text)
            cells.append(Cell(t, r, c, 1, 1))
    return Grid(cells=cells, caption=caption, page=page, source=source)


_YEAR = re.compile(r"^(19|20)\d{2}$")


def year_header_rows(g):
    """找“小段表头”：第 0 列是文字、右边 ≥3 个四位年份。

    一页摞着两三张财务报表时，每张表都会自带一遍 "表名 | 2012 | … | 2017"。
    这种行出现 ≥2 次，说明页面是“多报表共用一列年份”，整页一次读必然串行。
    """
    occ = g.occupancy()
    out = []
    for r in range(g.row_count):
        row = [g.text_at(occ, r, c).strip() for c in range(g.col_count)]
        if not row or not row[0] or _YEAR.match(row[0]):
            continue
        ys = sum(1 for t in row[1:] if _YEAR.match(t))
        if ys >= 3:
            out.append((r, row[0]))
    return out


def banner_rows(g):
    """整行同文的分区横幅（colspan 展开后会变成整行重复同一句）。

    用 build_model 的 text：它会把 colspan 的格铺满整行，
    所以“整行同文”只有真横幅才成立；单格的分组标签（Assets 这种）不算。
    """
    from .model import build_model
    m = build_model(g)
    out = []
    for r in range(len(m.rows)):
        texts = [m.text(r, c).strip() for c in range(m.width)]
        ne = [t for t in texts if t]
        if len(ne) >= 3 and len(set(ne)) == 1 and len(ne[0]) >= 4:
            out.append((r, ne[0]))
    return out


def split_at_labels(g, labels, min_rows=3):
    """按给定的“段名”切表：段名来自页面里的小段表头（如三张报表的表名）。

    比“猜横幅”稳：段名是整页旧读数里已经认出来的（"Income Statement" 这类），
    这里只负责在新读数里找到同名行，切成独立表并带上顶部表头。
    """
    from .model import build_model

    def norm(s):
        return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", str(s or "").lower())

    m = build_model(g)
    nl = [(lab, norm(lab)) for lab in labels if norm(lab)]
    idx = []
    for r in range(len(m.rows)):
        t = norm(m.text(r, 0))
        if not t:
            continue
        for lab, nlab in nl:
            # 只认“行文里含段名”；反过来（t in nlab）会把 "Cash" 当成 "Cash Flow Statement"
            if nlab and nlab in t:
                idx.append((r, lab))
                break
    if len(idx) < 2:
        return []
    mat = [[m.text(r, c).strip() for c in range(m.width)] for r in range(len(m.rows))]
    head = mat[:idx[0][0]]
    out = []
    for i, (r, cap) in enumerate(idx):
        end = idx[i + 1][0] if i + 1 < len(idx) else len(mat)
        mm = head + mat[r:end]
        if end - r - 1 < min_rows:
            continue
        out.append((cap, grid_from_matrix(mm, caption=cap, page=g.page, source=g.source)))
    return out



# ---------------- 文本归一 ----------------
_FW = {ch: ch - 0xFEE0 for ch in range(0xFF01, 0xFF5F)}


def norm(s: str) -> str:
    """归一：全角转半角、去空白、大小写折叠、去括号注释差异留给 variants。"""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    s = s.translate(_FW)
    s = re.sub(r"\s+", "", s)
    return s.lower()


def variants(field_text: str):
    """字段名的多种写法：原文、去括号、中英拆半。"""
    base = unicodedata.normalize("NFKC", field_text or "").strip()
    out = [base]
    no_paren = re.sub(r"[（(][^）)]*[）)]", "", base).strip()
    if no_paren and no_paren != base:
        out.append(no_paren)
    for part in re.split(r"[/／|]", base):
        part = part.strip()
        if part:
            out.append(part)
    # 括号里的英文/中文单独成体
    for inner in re.findall(r"[（(]([^）)]*)[）)]", base):
        if inner.strip():
            out.append(inner.strip())
    seen, uniq = set(), []
    for v in out:
        k = norm(v)
        if k and k not in seen:
            seen.add(k)
            uniq.append(v)
    return uniq


LANG_HINT = {"zh": "中文", "en": "英文", "mix": "中英文混合"}


def detect_language(text: str, zh_ratio=0.8, en_ratio=0.2):
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    alpha = len(re.findall(r"[A-Za-z]", text))
    total = cjk + alpha
    if total == 0:
        return "", 0.0
    r = cjk / total
    if r >= zh_ratio:
        return LANG_HINT["zh"], r
    if r <= en_ratio:
        return LANG_HINT["en"], r
    return LANG_HINT["mix"], r
