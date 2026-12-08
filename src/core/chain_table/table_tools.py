# -*- coding: utf-8 -*-
"""人工读表工具层。

这一层不存任何答案，只把“人读表时用的动作”固化成可复用工具：

1. 选表：题面里的表名/字段，先落到具体 Grid，而不是默认第一张表；
2. 找表头：按字段名找列，返回列范围（合并表头取整段）；
3. 找行：按行标签找行，容忍空白、编号、括号、OCR 形近字；
4. 读格：按“行标签 + 列标签”读交叉格，合并单元格取覆盖格；
5. 读列：沿一列读数据区，跳过表头、空行、注释行；
6. 表头结构：从 Grid 的真实 cell.row/col/rowspan/colspan 生成，不手写 schema；
7. 注释/单位/时间段：从表体和表头文字现取；
8. 校验：数值解析、合计/差值/最值等算子由调用方组合。

原则：工具只返回“位置、原文、结构化格”，不返回某道题的答案。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .grid import Grid
from .model import TableModel
from .normalize import clean_label, label_keys, money_unit
from . import grid_sem


def _norm(s):
    return re.sub(r"[\s\u3000，,。.．:：;；、（）()【】\[\]\"'“”‘’]+", "", str(s or "")).lower()


def _num(s):
    t = str(s or "").replace(",", "").replace("，", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    return float(m.group()) if m else None


@dataclass
class ColumnRef:
    col: int
    end: int
    text: str
    row: int
    score: float = 0.0


@dataclass
class RowRef:
    row: int
    text: str
    score: float = 0.0


@dataclass
class AnchorRef:
    row: int
    col: int
    text: str
    score: float = 0.0


def _compatible(q, label):
    """短标签只认同词/包含，不做整串 LCS，避免“司机姓名”落到“车牌号”。"""
    if not q or not label:
        return False
    if q in label or label in q:
        return True
    if re.search(r"[\u4e00-\u9fa5]", q):
        for i in range(len(q) - 1):
            if q[i:i + 2] in label:
                return True
        return False
    return bool(set(re.findall(r"[a-z]{3,}", q)) & set(re.findall(r"[a-z]{3,}", label)))


class Table:
    """一张 Grid 的读表句柄。所有定位都在运行时完成。"""

    def __init__(self, grid: Grid, header_rows=None):
        self.grid = grid
        self.model = TableModel(grid, header_rows=header_rows)

    # ---------- 基本几何 ----------
    @property
    def width(self):
        return self.model.width

    @property
    def visible_width(self):
        """可见列数：按有文字的格子最右边界算，尾部全空列不算。"""
        right = -1
        for c in self.grid.cells:
            if (c.text or "").strip() and c.col < self.grid.col_count:
                right = max(right, c.col + max(1, int(c.colspan or 1)) - 1)
        return max(0, right + 1)

    @property
    def rows(self):
        return len(self.model.rows)

    @property
    def header_rows(self):
        return max(0, self.model.he + 1)

    @property
    def caption(self):
        return (self.grid.caption or self.model.caption or "").strip()

    def text(self, r, c):
        return (self.model.text(r, c) or "").strip()

    def row_label(self, r):
        return (self.model.row_label(r) or "").strip()

    def header_cells(self):
        """表头区所有有文字的格，按 (row,col) 排序。"""
        out = []
        for c in self.grid.cells:
            if c.row < self.header_rows and (c.text or "").strip():
                out.append({"text": (c.text or "").strip(), "row": int(c.row),
                            "col": int(c.col), "rowspan": int(c.rowspan or 1),
                            "colspan": int(c.colspan or 1)})
        return sorted(out, key=lambda x: (x["row"], x["col"]))

    def edge_header(self, side="left"):
        """最左/最右表头文字；空表头列不参与。"""
        cells = self.header_cells()
        if not cells:
            return ""
        cells.sort(key=lambda x: (x["col"], x["row"]))
        return cells[0]["text"] if side == "left" else cells[-1]["text"]

    # ---------- 找列 / 找行 ----------
    def find_column(self, text, header_only=True):
        """按字段名找列；header_only 时只在表头带里找，避免数据值误命中。"""
        q = _norm(text)
        if not q:
            return None
        occ = self.grid.occupancy()
        best = None
        limit = self.header_rows if header_only else self.rows
        for r in range(limit):
            for c in range(self.grid.col_count):
                cell = occ.get((r, c))
                if cell is None or cell.row != r or cell.col != c:
                    continue
                t = (cell.text or "").strip()
                nt = _norm(t)
                if not nt:
                    continue
                score = 3.0 if nt == q else (2.0 + len(q) / max(1, len(nt)) if q in nt else 0.0)
                if score <= 0:
                    continue
                # 合并表头：列范围取整个合并格
                end = min(self.grid.col_count - 1,
                          c + max(1, int(cell.colspan or 1)) - 1)
                if best is None or score > best.score:
                    best = ColumnRef(col=c, end=end, text=t, row=r, score=score)
        if best is not None:
            return best
        # 表头文字被拆行/多层时，退回 TableModel 的列路径匹配
        hits = self.model.find_columns(text, top=1)
        if hits and float(hits[0].get("score") or 0) >= 1.5:
            h = hits[0]
            return ColumnRef(col=int(h["col"]), end=int(h["col"]), text=h.get("name") or "",
                             row=0, score=float(h.get("score") or 0))
        return None

    def find_row(self, text, min_score=0.75):
        """按行标签找行；先精确/包含，再走 TableModel 的模糊匹配。"""
        q = _norm(text)
        if not q:
            return None
        best = None
        for r in range(max(0, self.model.he + 1), self.rows):
            lab = self.row_label(r)
            if not lab:
                continue
            for key in label_keys(lab):
                nk = _norm(key)
                if not nk:
                    continue
                score = 3.0 if nk == q else (2.0 + len(q) / max(1, len(nk)) if q in nk else
                                             (1.5 + len(nk) / max(1, len(q)) if nk in q and len(nk) >= 2 else 0.0))
                if score and (best is None or score > best.score):
                    best = RowRef(row=r, text=lab, score=score)
        if best is not None:
            return best
        hits = self.model.find_rows(text, top=1, min_score=min_score)
        if hits and float(hits[0].get("score") or 0) >= 1.5 and _compatible(q, _norm(hits[0].get("label"))):
            h = hits[0]
            return RowRef(row=int(h["row"]), text=h.get("label") or "",
                          score=float(h.get("score") or 0))
        return None

    def find_anchors(self, text, top=10):
        """同名字段可能出现多次（如 contact number）；全部返回，由调用方按位置选。"""
        hits = self.model.find_anywhere(text, top=max(1, top), threshold=1.0)
        return [AnchorRef(row=int(h["r"]), col=int(h["c"]), text=h.get("text") or "",
                          score=float(h.get("score") or 0)) for h in hits]

    def find_anchor(self, text, top=1):
        """在整个表里找标签所在格（标签不一定在首列，也不一定叫行标签）。"""
        hits = self.find_anchors(text, top=top)
        return hits[0] if hits else None

    def _value_from_anchor(self, a, label, prefer=("down", "right"), max_steps=3):
        if a is None:
            return None
        q = _norm(label)
        cands = []
        for direction in prefer:
            for step in range(1, max_steps + 1):
                if direction == "down":
                    r, c = a.row + step, a.col
                else:
                    r, c = a.row, a.col + step
                if not (0 <= r < self.rows and 0 <= c < self.width):
                    continue
                v = self.text(r, c)
                if not v or _norm(v) == q or q in _norm(v):
                    continue
                # 长句/多行说明不是字段值
                if len(v) > 40 or "\n" in v:
                    continue
                score = 3.0 if _num(v) is not None else 1.0
                cands.append((score, -step, 0 if direction == "down" else 1, v))
        if not cands:
            return None
        cands.sort(reverse=True)
        return cands[0][3]

    def read_value(self, label, prefer=("down", "right"), max_steps=3):
        """人读表单：找到标签后，看它右边/下边的邻居，取像“值”的那一个。

        判据只看形状，不看字段名：非空、不是标签本身、不是整句说明；
        数值/短文本优先，长说明降权。这样横排键值和竖排键值都能读。
        """
        return self._value_from_anchor(self.find_anchor(label), label, prefer, max_steps)

    def read_values(self, label, prefer=("down", "right"), max_steps=3):
        """同名字段多次出现时，逐个锚点读值（用于区分两个 contact number）。"""
        return [self._value_from_anchor(a, label, prefer, max_steps)
                for a in self.find_anchors(label)]

    # ---------- 读格 ----------
    def read(self, row, col):
        if isinstance(row, RowRef):
            row = row.row
        if isinstance(col, ColumnRef):
            col = col.col
        return self.text(int(row), int(col))

    def read_labels(self, row_label, col_label):
        """行标签 + 列标签 → 交叉格原文；任一找不到返回 None。"""
        r = self.find_row(row_label)
        c = self.find_column(col_label)
        if r is None or c is None:
            return None
        return self.read(r, c)

    def read_right(self, row_label, start_col=0, max_skip=6):
        """横排键值：找到行标签后，向右找第一个非空值。"""
        r = self.find_row(row_label)
        if r is None:
            return None
        for c in range(start_col, min(self.width, start_col + max_skip)):
            v = self.text(r.row, c)
            if v and _norm(v) != _norm(r.text):
                return v
        return None

    def column_values(self, col, numeric=False, skip_empty=True):
        if isinstance(col, ColumnRef):
            col = col.col
        out = []
        for r in range(self.header_rows, self.rows):
            v = self.text(r, int(col))
            if not v:
                if skip_empty:
                    continue
                out.append(None)
                continue
            out.append(_num(v) if numeric else v)
        return out

    def row_values(self, row, start_col=1, numeric=False):
        if isinstance(row, RowRef):
            row = row.row
        out = []
        for c in range(start_col, self.width):
            v = self.text(int(row), c)
            out.append(_num(v) if numeric else v)
        return out

    # ---------- 数据区 / 注释 / 单位 ----------
    def is_note_row(self, r):
        t = _norm(self.row_label(r))
        return bool(re.match(r"^(注|备注|说明|note|notes|source|资料来源)", t))

    def data_rows(self, include_total=True):
        out = []
        for r in range(self.header_rows, self.rows):
            lab = self.row_label(r)
            if not lab and not any(self.text(r, c) for c in range(self.width)):
                continue
            if self.is_note_row(r):
                continue
            if not include_total and any(k in _norm(lab) for k in ("合计", "总计", "total")):
                continue
            out.append(r)
        return out

    def notes(self):
        return [self.row_label(r) for r in range(self.rows) if self.is_note_row(r)]

    def unit(self):
        return (self.model.units or money_unit(self.caption) or "").strip()

    # ---------- 表头结构 ----------
    def header_structure(self, header_rows=None):
        """从 Grid 的真实单元格生成表头结构，不手写任何 Cell。

        只取锚定在表头区、且文本非空的格；保留解析器给出的
        rowspan/colspan，裁掉尾部全空列。
        """
        return grid_sem.structure(self.grid, header_rows=int(header_rows or self.header_rows))

    def header_tree(self, header_rows=None):
        """表头父子树；父 span 包含子 span，叶子覆盖所有列。"""
        return grid_sem.build_header_tree(self.grid, int(header_rows or self.header_rows))

    def row_roles(self, header_rows=None):
        return grid_sem.row_roles(self.grid, int(header_rows or self.header_rows))

    def col_roles(self, header_rows=None):
        hr = int(header_rows or self.header_rows)
        return grid_sem.col_roles(self.grid, hr, tree=self.header_tree(hr))

    def structure(self, header_rows=None, max_rows=None):
        return grid_sem.structure(self.grid, header_rows=header_rows, max_rows=max_rows)

    def close_table(self, header_rows=None, tol=0.01):
        return grid_sem.close_table(self.grid, int(header_rows or self.header_rows), tol=tol)



class TableSet:
    """一个文件里的多张表；负责“选对表”，不负责答题。"""

    def __init__(self, grids, item=None):
        self.item = item or {}
        self.tables = [Table(g) for g in (grids or [])]

    def __len__(self):
        return len(self.tables)

    def select(self, keywords=(), question=""):
        """按题面表名/字段选表：caption 命中优先，其次表头/行标签命中数。"""
        if not self.tables:
            return None
        if len(self.tables) == 1:
            return self.tables[0]
        kws = [_norm(k) for k in keywords if _norm(k)]
        q = _norm(question)
        best, best_score = None, -1.0
        for t in self.tables:
            cap = _norm(t.caption)
            score = 0.0
            for k in kws:
                if k and k in cap:
                    score += 8.0
                elif k and k in _norm(" ".join(t.text(r, c) for r in range(min(6, t.rows))
                                               for c in range(t.width))):
                    score += 3.0
            if q:
                for k in kws:
                    if k and t.find_column(k) is not None:
                        score += 2.0
                    if k and t.find_row(k) is not None:
                        score += 1.0
            if score > best_score:
                best, best_score = t, score
        return best
