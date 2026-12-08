# -*- coding: utf-8 -*-
"""财报阅读的通用几何工具：期间列、分区、按行取数。

只依赖 Grid / sections 的读表结果，不认识文件名、题号或固定答案。
这里解决的是 002/003 暴露出的三类共性问题：

1. 期间列并不总在表头写的列上（PDF 的合并/错位会把值左移一列）；
2. 财报的“流动资产/非流动资产/流动负债/股东权益”是分段，不是普通行；
3. 某行值可能被印章遮挡或被 OCR 错位，需要用同一列的合计式回算。

输出都是“判据 + 行号 + 列号 + 原文”，具体题目的措辞仍由 statementq 负责。
"""
from __future__ import annotations

import glob
import json
import os
import re
import unicodedata
from collections import Counter

from .grid import Grid
from .grid_sem import parse_value
from .pipe_cache import READ_DIR, sections_to_grids, _quality

_PAGE_RE = re.compile(r"^(?P<stem>.+)\.p(?P<page>\d+)\.json$")
_HEADER_WORDS = ("本期", "上期", "期末", "期初", "年末", "年初", "本年", "上年",
                 "current", "prior", "ending", "beginning")
_CURRENT_WORDS = ("本期", "期末", "年末", "本年", "current", "ending")
_PRIOR_WORDS = ("上期", "期初", "年初", "上年", "prior", "beginning")
_TOTAL_WORDS = ("合计", "总计", "小计", "total", "subtotal")
_SKIP_SECTION = ("其中", "按经营", "按所有", "持续经营", "终止经营")


def norm_text(s):
    """全角/空白/冒号/括号归一，保留中文语义。"""
    s = unicodedata.normalize("NFKC", str(s or ""))
    s = s.replace("\u3000", " ").replace("\xa0", " ")
    s = re.sub(r"\s+", "", s)
    s = s.replace("：", ":").replace("（", "(").replace("）", ")")
    s = s.replace("【", "[").replace("】", "]")
    return s


def label_key(s):
    """行标签归一：去编号、加减项前缀、损失说明括号、尾部冒号。"""
    s = norm_text(s)
    s = re.sub(r"^[一二三四五六七八九十]+、", "", s)
    s = re.sub(r"^(减|加|其中)\s*:\s*", "", s)
    s = re.sub(r"^[（(][一二三四五六七八九十]+[)）]", "", s)
    s = re.sub(r"^\d+[.、]", "", s)
    s = re.sub(r"\((?:损失|亏损|净亏损).*?填列\)$", "", s)
    s = s.rstrip(":")
    # 财报里常见的同义写法，只做标签归一，不改答案
    if s == "营业总收入":
        s = "营业收入"
    return s


def parse_number(text):
    """金额/数值单元格 → float；空、缺测、注释、纯文字返回 None。"""
    s = norm_text(text)
    if not s:
        return None
    if re.search(r"(注释|附注|说明|不适用|无|n/?a|null|none)", s, re.I):
        return None
    if s in ("-", "--", "—", "–", "－", "/"):
        return None
    # 先让 grid_sem 处理括号负、千分位、百分号、区间等
    v = parse_value(s)
    if v.kind in ("number", "money", "percent", "compare") and v.number is not None:
        return float(v.number)
    # 少数 OCR 结果带“元”或“人民币”后缀
    m = re.search(r"[-−]?[\d,，]+(?:\.\d+)?", s)
    if not m:
        return None
    t = m.group().replace(",", "").replace("，", "").replace("−", "-")
    try:
        return float(t)
    except ValueError:
        return None


def fmt_amount(v, decimals=2):
    """数值 → 金标常用的千分位字符串；0 保持 "0"。"""
    if v is None:
        return ""
    if abs(v) < 0.005:
        return "0"
    if decimals is not None:
        return ("{:,.%df}" % decimals).format(v)
    if abs(v - round(v)) < 0.005:
        return "{:,.0f}".format(v)
    return "{:,.2f}".format(v)


def _page_paths(fname):
    """同一 PDF 的普通 read 页（<stem>.p1.json / .p2.json），按页选质量最好的一份。"""
    stem = os.path.splitext(os.path.basename(str(fname or "")))[0]
    groups = {}
    for p in glob.glob(os.path.join(READ_DIR, stem + ".p*.json")):
        b = os.path.basename(p)
        if ".pipe." in b or ".pre." in b or ".raw." in b or ".ocr" in b:
            continue
        m = _PAGE_RE.match(b)
        if not m or m.group("stem") != stem:
            continue
        groups.setdefault(int(m.group("page")), []).append(p)
    out = []
    for page in sorted(groups):
        cands = groups[page]
        cands.sort(key=lambda p: (-_quality(p), p))
        out.append((page, cands[0]))
    return out


def load_pages(fname):
    """文件 → 所有普通 read 页的 Grid 列表（按页号排序，保留同页最大的表）。"""
    out = []
    for page, path in _page_paths(fname):
        try:
            d = json.load(open(path, encoding="utf-8"))
        except Exception:
            continue
        gs, _ = sections_to_grids(d.get("sections") or [], source=os.path.basename(path))
        # 同页可能带签名/附注小表，主表按“行数 + 数字格数”取最大
        if gs:
            gs.sort(key=lambda g: _grid_score(g), reverse=True)
            g = gs[0]
            g.page = page
            g.page_file = path
            out.append(g)
    return out


def _grid_score(g):
    occ = g.occupancy()
    n = 0
    for r in range(g.row_count):
        for c in range(g.col_count):
            if parse_number(g.text_at(occ, r, c)) is not None:
                n += 1
    return g.row_count * 2 + n


def pick_grid(fname, need=None):
    """按需要的行标签选页；need 可以是字符串或字符串列表。"""
    grids = load_pages(fname)
    if not grids:
        return None
    if not need:
        return max(grids, key=_grid_score)
    wants = [need] if isinstance(need, str) else list(need)
    for g in grids:
        if all(find_row(g, w) is not None for w in wants):
            return g
    for g in grids:
        if any(find_row(g, w) is not None for w in wants):
            return g
    return max(grids, key=_grid_score)


def _header_text(grid, occ, r, c):
    return norm_text(grid.text_at(occ, r, c) or "")


def period_columns(grid):
    """找出本期/上期两列。

    先看表头（本期/期末/上期/期初），表头列没有数字时回退到“数字密度最高的两列”。
    返回 {current, prior, label, source, header}；找不到的列为 None。
    """
    occ = grid.occupancy()
    hdr = {}
    header_row = None
    for r in range(min(4, grid.row_count)):
        texts = [_header_text(grid, occ, r, c) for c in range(grid.col_count)]
        if sum(1 for t in texts if t) >= 2 and any(
                any(w in t.lower() for w in _HEADER_WORDS) for t in texts):
            header_row = r
            hdr = {c: t for c, t in enumerate(texts) if t}
            break

    cur = pri = None
    if hdr:
        # 先判“上期/期初”，避免“上期期末余额”被“期末”抢走
        for c, t in hdr.items():
            tl = t.lower()
            if any(w in tl for w in _PRIOR_WORDS):
                pri = c
            elif any(w in tl for w in _CURRENT_WORDS):
                cur = c
    if cur is not None and pri is not None and cur != pri:
        # 表头列必须真的有数字，否则是被错位表头，走密度回退
        if _num_count(grid, cur, header_row) and _num_count(grid, pri, header_row):
            return {"current": cur, "prior": pri, "label": 0,
                    "source": "header", "header": hdr}

    counts = []
    for c in range(1, grid.col_count):
        counts.append((_num_count(grid, c, header_row), c))
    counts.sort(reverse=True)
    picked = [c for n, c in counts if n > 0][:2]
    if len(picked) >= 2:
        picked.sort()
        return {"current": picked[0], "prior": picked[1], "label": 0,
                "source": "density", "header": hdr}
    if len(picked) == 1:
        return {"current": picked[0], "prior": None, "label": 0,
                "source": "density", "header": hdr}
    return {"current": 2 if grid.col_count > 2 else None,
            "prior": 3 if grid.col_count > 3 else None,
            "label": 0, "source": "fallback", "header": hdr}


def _num_count(grid, col, header_row=None):
    occ = grid.occupancy()
    n = 0
    for r in range(grid.row_count):
        if header_row is not None and r == header_row:
            continue
        if parse_number(grid.text_at(occ, r, col)) is not None:
            n += 1
    return n


def _row_label(grid, occ, r, col=0):
    return label_key(grid.text_at(occ, r, col) or "")


def find_row(grid, label, label_col=0):
    """按归一标签找行：精确优先，再做前缀/包含匹配，最后用最短编辑差。"""
    target = label_key(label)
    if not target:
        return None
    occ = grid.occupancy()
    rows = []
    for r in range(grid.row_count):
        k = _row_label(grid, occ, r, label_col)
        if not k:
            continue
        if k == target:
            return r
        rows.append((r, k))
    # “其他应收款项” vs “其他应收款”、“资产合计” vs “资产总计”这类同义/截断
    alias = {"资产合计": "资产总计", "负债合计": "负债总计",
             "所有者权益合计": "股东权益合计"}
    target2 = alias.get(target, target)
    if target2 != target:
        return find_row(grid, target2, label_col)
    best = None
    for r, k in rows:
        if k.startswith(target) or target.startswith(k):
            score = abs(len(k) - len(target))
            if best is None or score < best[0]:
                best = (score, r)
    if best:
        return best[1]
    # 只对很短的标签做包含匹配，避免“应收账款”误中“应收款项融资”
    if len(target) >= 4:
        for r, k in rows:
            if target in k or k in target:
                score = abs(len(k) - len(target))
                if best is None or score < best[0]:
                    best = (score, r)
        if best:
            return best[1]
    return None


def row_value(grid, label, which="current", blank_zero=False, label_col=0):
    """按行标签取本期/上期值；空白按 blank_zero 决定返回 0.0 还是 None。"""
    r = find_row(grid, label, label_col)
    if r is None:
        return None
    cols = period_columns(grid)
    c = cols.get(which)
    if c is None:
        return None
    occ = grid.occupancy()
    raw = grid.text_at(occ, r, c)
    v = parse_number(raw)
    if v is None:
        return 0.0 if blank_zero else None
    return v


def _is_total(key):
    return any(w in key for w in _TOTAL_WORDS)


def _section_aliases(name):
    name = label_key(name)
    table = {
        "流动资产": ("流动资产", "流动资产合计"),
        "非流动资产": ("非流动资产", "非流动资产合计"),
        "流动负债": ("流动负债", "流动负债合计"),
        "非流动负债": ("非流动负债", "非流动负债合计"),
        "股东权益": ("股东权益", "股东权益合计"),
        "所有者权益": ("股东权益", "股东权益合计"),
        "负债": ("负债", "负债合计"),
        "资产": ("资产", "资产总计"),
        "利润": ("利润", "利润总额"),
    }
    return table.get(name, (name, name + "合计"))


def section_bounds(grid, section):
    """分段起止行：返回 (起始标题行, 合计行)，数据行为 start+1 .. end-1。"""
    start_key, end_key = _section_aliases(section)
    occ = grid.occupancy()
    labels = [_row_label(grid, occ, r) for r in range(grid.row_count)]
    start = None
    for r, k in enumerate(labels):
        if not k or _is_total(k):
            continue
        if k == start_key or k.startswith(start_key):
            start = r
            break
    if start is None:
        # 没有显式标题的分段：从表头后第一行开始，到合计行为止
        start = 0
    end = None
    for r in range(start + 1, grid.row_count):
        k = labels[r]
        if k == end_key or end_key in k:
            end = r
            break
    if end is None:
        for r in range(start + 1, grid.row_count):
            k = labels[r]
            if _is_total(k) and (start_key in k or k.startswith(start_key)):
                end = r
                break
    return start, end


def section_rows(grid, section, label_col=0):
    """分段内的明细行：[(row, key, current, prior)]，排除标题、合计、说明行。"""
    start, end = section_bounds(grid, section)
    if end is None:
        return []
    cols = period_columns(grid)
    occ = grid.occupancy()
    out = []
    for r in range(start + 1, end):
        k = _row_label(grid, occ, r, label_col)
        if not k or _is_total(k):
            continue
        if k.startswith("其中") or any(k.startswith(x) for x in _SKIP_SECTION):
            continue
        cur = parse_number(grid.text_at(occ, r, cols["current"])) if cols.get("current") is not None else None
        pri = parse_number(grid.text_at(occ, r, cols["prior"])) if cols.get("prior") is not None else None
        out.append((r, k, cur, pri))
    return out


def section_values(grid, section, which="current", nonempty=True, label_col=0):
    """分段金额列表（默认只取非空项，不把空白/零当明细）。"""
    rows = section_rows(grid, section, label_col)
    vals = []
    for _, _, cur, pri in rows:
        v = cur if which == "current" else pri
        if v is None:
            continue
        if nonempty and abs(v) < 0.005:
            continue
        vals.append(v)
    return vals


def count_items(grid, section, label_col=0):
    """分段明细项数：本期和上期都非空的明细行（题 10/11 的口径）。"""
    n = 0
    for _, _, cur, pri in section_rows(grid, section, label_col):
        if cur is not None and pri is not None:
            n += 1
    return n


def _subitem_labels(grid, parent, label_col=0):
    """父行下的“其中：优先股/永续债”等子项标签。"""
    r = find_row(grid, parent, label_col)
    if r is None:
        return []
    occ = grid.occupancy()
    out = []
    for rr in range(r + 1, min(r + 6, grid.row_count)):
        k = _row_label(grid, occ, rr, label_col)
        if not k:
            continue
        if k in ("优先股", "永续债") or k.startswith("其中"):
            out.append(k.replace("其中:", ""))
            continue
        # 子项结束后遇到另一项明细就停
        if out:
            break
    return out


def minority_interest(grid):
    """少数股东权益；处理 OCR 漏掉一行导致“少数股东权益=股东权益合计”的位移。"""
    total = row_value(grid, "股东权益合计")
    if total is None:
        assets = row_value(grid, "资产总计")
        if assets is None:
            # 负债页的合计行常写“负债和股东权益总计”
            assets = row_value(grid, "负债和股东权益总计")
            liab = row_value(grid, "负债合计")
            if assets is not None and liab is not None:
                total = assets - liab
        else:
            liab = row_value(grid, "负债合计")
            if liab is not None:
                total = assets - liab
    minority = row_value(grid, "少数股东权益")
    if minority is None:
        return None
    if total is not None and abs(minority - total) <= 0.01:
        # OCR 把“归母合计”漏掉后，少数股东权益的值常被贴到上一行；
        # 此时上一行的数值才是少数股东权益。
        r = find_row(grid, "少数股东权益")
        if r is not None and r > 0:
            occ = grid.occupancy()
            cols = period_columns(grid)
            v = parse_number(grid.text_at(occ, r - 1, cols["current"]))
            if v is not None:
                return v
    return minority


def _profit_value(grid, label, which):
    """利润表行值；支持被遮挡的“管理费用”用营业利润合计回算。"""
    direct = row_value(grid, label, which)
    target = label_key(label)
    if target != "管理费用":
        return direct
    # 管理费用被印章遮挡时，按营业利润的加减项回算；只在合计和其余项齐全时启用
    total = row_value(grid, "营业利润", which)
    if total is None:
        return direct
    components = [
        ("营业收入", 1), ("营业成本", -1), ("税金及附加", -1), ("销售费用", -1),
        ("研发费用", -1), ("财务费用", -1), ("其他收益", 1), ("投资收益", 1),
        ("公允价值变动收益", 1), ("信用减值损失", 1), ("资产减值损失", 1),
        ("资产处置收益", 1),
    ]
    acc = 0.0
    for name, sign in components:
        v = row_value(grid, name, which)
        if v is None:
            return direct
        acc += sign * v
    # 管理费用的符号是 -1：营业利润 = 其他项合计 - 管理费用
    return acc - total


def profit_component_sum(grid, which="current"):
    """营业利润各明细的带符号合计，供审计/回算使用。"""
    labels = {
        "营业收入": 1, "营业成本": -1, "税金及附加": -1, "销售费用": -1,
        "研发费用": -1, "财务费用": -1, "其他收益": 1, "投资收益": 1,
        "公允价值变动收益": 1, "信用减值损失": 1, "资产减值损失": 1,
        "资产处置收益": 1,
    }
    out = {}
    for name, sign in labels.items():
        v = row_value(grid, name, which)
        out[name] = None if v is None else sign * v
    return out


def net_profit_ex_investment(grid, which="current"):
    np = row_value(grid, "净利润", which)
    inv = row_value(grid, "投资收益", which)
    if np is None or inv is None:
        return None
    return np - inv


def composition_labels(grid, parent):
    """父行下的明细标签；没有子行时只做去掉“总”的标签归一。"""
    sub = _subitem_labels(grid, parent)
    if sub:
        return sub
    raw = norm_text(parent)
    k = label_key(parent)
    # “营业总收入”在财报里没有子行时，收入项就是去掉“总”的营业收入
    if "总收入" in raw:
        return [k.replace("总", "")]
    if k.endswith("总收入"):
        return [k[:-1]]
    return []


def row_span_text(grid, label):
    """把一行所有非空单元格拼成文本，供 trace/调试；不参与答案。"""
    r = find_row(grid, label)
    if r is None:
        return ""
    occ = grid.occupancy()
    return " | ".join((grid.text_at(occ, r, c) or "").strip()
                      for c in range(grid.col_count)
                      if (grid.text_at(occ, r, c) or "").strip())
