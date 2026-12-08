# -*- coding: utf-8 -*-
"""只读表区/表头带模型：给 B1 的区域识别提供统一数据结构。

这里不产出答案，也不回填值。它只回答三个问题：

1. 一张 OCR grid 里有几个由横幅行隔开的区域；
2. 每个区域从哪一行开始是表头、到哪一行结束；
3. 在当前区域内，按“表头锚定格 + 正文活跃列”能折出哪些逻辑列。

置信度不足时调用方必须放弃，不要用它覆盖原答案。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from .flat import parse_num
from .grid_sem import normalize_text, visible_columns

_UNIT = re.compile(
    r"^(litros?|l|ml|kg|g|mm|cm|m|%|spm|each|qty|units?|pcs?|"
    r"元|万元|吨|台|个|件|套|人|天|小时|年|月|日|美元|欧元)$",
    re.I,
)


@dataclass
class ColumnGroup:
    """一个逻辑列：覆盖 grid 的 c0..c1，header 是表头锚定格文字。"""

    c0: int
    c1: int
    header: str
    confidence: float = 0.5

    def to_dict(self):
        return {"c0": self.c0, "c1": self.c1,
                "header": self.header, "confidence": self.confidence}


@dataclass
class Region:
    """一个候选表区。行号闭区间；列组可为空。"""

    r0: int
    r1: int
    header_start: int
    header_end: int
    body_start: int
    groups: list = field(default_factory=list)
    confidence: float = 0.0
    reasons: list = field(default_factory=list)

    @property
    def n_cols(self):
        return len(self.groups)

    @property
    def rows(self):
        return self.r1 - self.r0 + 1

    def to_dict(self):
        return {"r0": self.r0, "r1": self.r1,
                "header_start": self.header_start,
                "header_end": self.header_end,
                "body_start": self.body_start,
                "n_cols": self.n_cols,
                "confidence": self.confidence,
                "reasons": list(self.reasons),
                "columns": [g.to_dict() for g in self.groups]}


def _anchored(grid, r):
    return [c for c in grid.cells
            if c.row == r and c.col < grid.col_count and (c.text or "").strip()]


def banner_rows(grid):
    """整行横幅/分区标题行。

    只认三类，避免把 012 的普通三列表头（一个 colspan=6 的长文本）误当横幅：
    - 整行只有一个锚定格，且跨过半张表；
    - 多个非空锚定格但文字完全相同；
    - 首列锚定格跨过 45% 宽度，且文字足够长（规格表的 1.1/1.2 分区行）。
    """
    out = set()
    width = max(1, grid.col_count)
    for r in range(grid.row_count):
        cells = _anchored(grid, r)
        if not cells:
            continue
        texts = [(c.text or "").strip() for c in cells]
        if len(cells) == 1 and cells[0].colspan >= max(2, int(width * 0.5)) \
                and len(texts[0]) >= 4:
            out.add(r)
            continue
        if len(texts) >= 2 and len(set(texts)) == 1 and len(texts[0]) >= 4:
            out.add(r)
            continue
        left = next((c for c in cells if c.col == 0), None)
        if left is not None and left.colspan >= max(2, int(width * 0.45)) \
                and len((left.text or "").strip()) >= 8:
            out.add(r)
    return out


def split_regions(grid):
    """按横幅行切连续区域；横幅归入它下面的一区。"""
    starts = sorted(banner_rows(grid))
    if not starts:
        return [(0, grid.row_count - 1)] if grid.row_count else []
    out = []
    start = 0
    for s in starts:
        if s > start:
            out.append((start, s - 1))
        start = s
    if start < grid.row_count:
        out.append((start, grid.row_count - 1))
    return [(a, b) for a, b in out if b >= a]


def _header_start(grid, r0, r1, banners):
    """区域内的表头起始行：跳过前导横幅，选第一行“多格且不是长标题”的行。"""
    for r in range(r0, min(r1 + 1, r0 + 4)):
        if r in banners:
            continue
        cells = _anchored(grid, r)
        if len(cells) >= 2 and max(len((c.text or "").strip()) for c in cells) <= 60:
            return r
    return r0


def _header_end(grid, start, r1):
    """表头带终点：遇到第一行“至少两个纯数值格”就停在前一行。"""
    for r in range(start + 1, min(r1 + 1, start + 3)):
        cells = _anchored(grid, r)
        nums = sum(1 for c in cells if parse_num((c.text or "").strip()) is not None)
        if len(cells) >= 2 and nums >= 2:
            return r - 1
    return min(r1, start + 1)


def _body_columns(grid, header_end, r1):
    occ = grid.occupancy()
    return [c for c in range(grid.col_count)
            if any((grid.text_at(occ, r, c) or "").strip()
                   for r in range(header_end + 1, r1 + 1))]


def _header_cells(grid, active, start, end):
    occ = grid.occupancy()
    out = {}
    for c in active:
        for r in range(start, end + 1):
            cell = occ.get((r, c))
            if cell is not None and (cell.text or "").strip():
                out[c] = cell
                break
    return out


def logical_columns(grid, region):
    """在当前区域内折逻辑列；覆盖不到全部活跃列时返回低置信度。

    不做文件名/题号分支。规则全部来自当前 grid 的单元格与正文：
    - 同一个 colspan 表头覆盖的相邻列先并组；
    - 组内正文向量完全相同 -> 保持一组（012 的合并活动列）；
    - 组内只有一个稠密列 -> 保持一组（040 的 Control N / %）；
    - 组内多列都稠密且向量不同 -> 拆成多组（036 的报关单并列字段）；
    - 纯单位列并入前一组（018 的 litros）；
    - 表头文字出现精确周期重复 -> 只取第一个面板（019 的左右双面板）。
    """
    occ = grid.occupancy()
    start = region.header_start
    end = region.header_end
    active = _body_columns(grid, end, region.r1)
    region.body_start = end + 1
    if not active:
        region.reasons.append("no_active_columns")
        return []

    cells = _header_cells(grid, active, start, end)
    uncovered = [c for c in active if c not in cells]
    if uncovered:
        region.reasons.append("header_uncovered")

    raw = []
    for c in active:
        cell = cells.get(c)
        if cell is None:
            continue
        if raw and raw[-1][2] is cell:
            raw[-1] = (raw[-1][0], c, cell)
        else:
            raw.append((c, c, cell))

    groups = []
    total_rows = max(1, region.r1 - end)
    for a, b, cell in raw:
        cols = [c for c in range(a, b + 1) if c in active]
        if len(cols) <= 1:
            groups.append(ColumnGroup(cols[0] if cols else a,
                                      cols[0] if cols else a,
                                      normalize_text(cell.text)))
            continue
        vecs = {c: tuple((grid.text_at(occ, r, c) or "").strip()
                         for r in range(end + 1, region.r1 + 1)) for c in cols}
        if len(set(vecs[c] for c in cols)) == 1:
            groups.append(ColumnGroup(a, b, normalize_text(cell.text)))
            continue
        dense = [c for c in cols if sum(1 for x in vecs[c] if x) > total_rows * 0.1]
        if len(dense) <= 1:
            groups.append(ColumnGroup(a, b, normalize_text(cell.text)))
            continue
        for c in cols:
            non = [x for x in vecs[c] if x]
            if groups and non and all(_UNIT.match(x.replace(" ", "")) for x in non):
                continue
            groups.append(ColumnGroup(c, c, normalize_text(cell.text),
                                      confidence=0.4))

    # 面板周期：表头文字精确重复时，只保留第一面板
    texts = [g.header for g in groups]
    for p in range(2, len(texts) // 2 + 1):
        if texts[:p] == texts[p:2 * p]:
            groups = groups[:p]
            region.reasons.append("repeated_panel")
            break

    region.confidence = 0.85 if not uncovered else 0.35
    if any(g.confidence < 0.5 for g in groups):
        region.confidence = min(region.confidence, 0.55)
    return groups


def region_profile(grid, r0, r1):
    """构造一个区域的表头/逻辑列，不做主区域选择。"""
    region = Region(r0=r0, r1=r1, header_start=r0, header_end=r0, body_start=r0)
    region.header_start = _header_start(grid, r0, r1, banner_rows(grid))
    region.header_end = _header_end(grid, region.header_start, r1)
    region.groups = logical_columns(grid, region)
    return region


def main_region(grid):
    """最大且最密的区域；同分取靠前者。"""
    best = None
    for a, b in split_regions(grid):
        region = region_profile(grid, a, b)
        filled = sum(1 for r in range(a, b + 1) for c in range(grid.col_count)
                     if (grid.text_at(grid.occupancy(), r, c) or "").strip())
        region.reasons.append(f"filled={filled}")
        # 行数相同先取靠上的区域；表单页的顶部主表常与下方说明区同高。
        key = (region.rows, -region.r0, filled, region.n_cols)
        if best is None or key > best[0]:
            best = (key, region)
    return best[1] if best else None


def profile(grid):
    """给调用方的单入口：主区域画像。"""
    vc = visible_columns(grid)
    region = main_region(grid)
    if region is None:
        return {"visible": vc, "region": None}
    return {"visible": vc, "region": region.to_dict(),
            "n_cols": region.n_cols, "confidence": region.confidence}
