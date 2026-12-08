# -*- coding: utf-8 -*-
"""表模型：一切链接、分解、执行都只认这一个对象，不再各自去翻 Grid。

它回答四件事：
1. 有哪些列、列名是什么、属于哪个期别；
2. 有哪些行、行标签是什么；
3. 每个值格挂在哪个行标签、哪条表头路径下；
4. 一个词到底更像列名、行标签，还是某个值。

约定：模型只提供“位置与候选”，不给答案；答案一律由执行器从原文取。
"""
import re

from .flat import flatten, col_names, sections, section_items, parse_num
from .grid import norm
from .matching import lcs_len
from .normalize import header_path, cell_period, money_unit, period_axis, label_keys

_NUMISH = re.compile(r"^[-−—(（]?[\d,，\.]+[)）]?%?$")
_EMPTY = ("", "-", "—", "–", "－", "/", "·", "N/A", "不适用", "无")


_TIME = re.compile(r"^\d{1,2}\s*[:：]\s*\d{2}")


_PCT = re.compile(r"^[-−(（]?\d+(\.\d+)?\s*[)）]?\s*[%％]$")

# 带量纲的数值：37B / 1.6T / 12万 / 8亿。模型参数表常用这种写法，
# 旧 parse_num 不认，会把整行参数当表头（058 的 he=4）。
_UNIT_NUM = re.compile(r"^[-−—(（]?[\d,，\.]+\s*[KMBTkmbt]\+?[)）]?$")

# 列指纹用的“量纲词”：问句里出现哪类词，就去找值长成哪样的列（ICE 的思路）。
_TYPE_HINTS = {
    "count": ("数量", "个数", "多少个", "多少项", "多少条", "多少家", "几个", "几条",
              "几项", "几家", "件数", "人数", "笔数", "户数", "台数", "项数", "条数"),
    "money": ("金额", "余额", "收入", "成本", "费用", "利润", "资产", "负债", "支出", "总额"),
    "pct": ("占比", "比例", "百分比", "比重", "率"),
    "year": ("年份", "年度", "时间", "日期"),
}


def _is_datacell(t):
    """像数据而不是表头的格子：数值、百分比、时间。"""
    if not t:
        return False
    if parse_num(t) is not None or _PCT.match(t.strip()):
        return True
    if _UNIT_NUM.match(t.strip()):
        return True
    return bool(_TIME.match(t))


def _loose(s):
    """去掉分隔符与空白再比：表里写“学分Credits”，问题里写“学分/Credits”。"""
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]", "", s or "").lower()


def _score(needle, hay):
    """needle 与 hay 的贴合度：整串命中最高，其余按 LCS 覆盖率。"""
    n, h = norm(needle), norm(hay)
    if not n or not h:
        return 0.0
    if n == h:
        return 3.0
    if n in h:
        return 2.0 + len(n) / max(1, len(h))
    if h in n and len(h) >= 2:
        return 1.5 + len(h) / max(1, len(n))
    return lcs_len(n, h) / max(1, len(n))


class TableModel:
    def __init__(self, grid, header_rows=None):
        self.grid = grid
        self.page = getattr(grid, "page", 0)
        self.source = getattr(grid, "source", "")
        self.caption = getattr(grid, "caption", "") or ""
        self.occ = grid.occupancy()
        self.rows, self.he = flatten(grid)
        self.c0 = self._leading_empty_cols()
        self.width = max(1, grid.col_count - self.c0)
        self._he_by_rule()
        self.cols = self._align_cols(
            {c - self.c0: n for c, n in col_names(self.rows, self.he).items()
             if c >= self.c0})
        self.units = money_unit(self.caption) or self._detect_units()
        self.header_rows = self.he if header_rows is None else int(header_rows)
        self._cells = None
        self._profiles = {}
        if self.he < 0 and self._looks_like_header():
            he = 0
            while he + 1 < len(self.rows) - 1 and self._row_is_header_like(he + 1):
                he += 1
            self.he = he
            self.cols = self._align_cols(col_names(self.rows, self.he))
        self._trim_header()
        # 第 7/8 级：表头树优先。树给了列路径就用树的，he 由树的层数显式给，
        # 不再靠 _he_by_rule 反推（反推只在无树时兜底）。
        tree = getattr(grid, "header_tree", None)
        if tree and tree.get("status") not in (None, "empty") and tree.get("cols"):
            tree_cols = {c - self.c0: v for c, v in tree["cols"].items()
                         if c >= self.c0 and (v or "").strip()}
            if tree_cols:
                self.cols = self._align_cols(tree_cols)
                if header_rows is None:
                    self.he = max(0, int(tree.get("rows", 1)) - 1)
                    self.header_rows = self.he
        # 结构性自检：只记录，不改列名 —— 供上层给出准确原因码
        self.parts = self._detect_parts()
        self.no_header = not any((v or "").strip() for v in self.cols.values())
        self.col_gap = self._col_gap()
        # 离线表级语义（cache/{文件}.sem.json）：只补规则补不出的列名与行标签列，
        # 每一条都要能在表头带里逐字找到，否则丢弃。
        self.sem = None
        self.label_col = None
        self._use_sem(getattr(grid, "sem", None))
        if self.label_col is None:
            self.label_col = self._detect_label_col()

    def _detect_label_col(self):
        """两级行头：首列是大类（跨多行合并），第二列才是每行叶子名。

        判据：第二列几乎每行都有文字且互不相同，首列只有少数几行有字（合并组名）。
        061 的 Category/Subcategory 就是这种；普通表（首列 Name、第二列 Qty）不满足。
        """
        if self.width < 3:
            return None
        rows = range(max(0, self.he) + 1, len(self.rows))
        n = len(list(rows))
        if n < 20:
            return None

        def texts(c):
            return [(self.text(r, c) or "").strip() for r in rows]

        t0, t1 = texts(0), texts(1)
        n0 = sum(1 for t in t0 if t and not _NUMISH.match(t))
        n1 = sum(1 for t in t1 if t and not _NUMISH.match(t))
        u0 = len({t for t in t0 if t})
        u1 = len({t for t in t1 if t})
        if n1 >= 0.8 * n and n0 <= 0.6 * n1 and u0 <= 0.5 * n1 and u1 >= 0.7 * n1:
            return 1
        return None

    def category_blocks(self):
        """按小计行切大类块：返回 [{category, start, end}]，end 含小计行。"""
        blocks, start, frag = [], max(0, self.he) + 1, []
        for r in range(max(0, self.he) + 1, len(self.rows)):
            lab = self.row_label(r)
            k = norm(lab)
            if "subtotal" in k or "小计" in lab:
                blocks.append({"category": "".join(frag), "start": start, "end": r})
                start, frag = r + 1, []
                continue
            t0 = (self.text(r, 0) or "").strip()
            if t0 and t0 not in _EMPTY and not _NUMISH.match(t0):
                frag.append(t0)
        if start < len(self.rows):
            blocks.append({"category": "".join(frag), "start": start,
                           "end": len(self.rows) - 1})
        return blocks

    def category_scope(self, text):
        """题面点到某个大类名 → 返回该块 (start, end)，否则 None。

        只在已判定“首列是大类、第二列是叶子”的表上启用；普通表不猜。
        """
        if self.label_col is None:
            return None
        q = norm(text)
        if not q:
            return None
        qlatin = re.sub(r"[^a-z]", "", str(text).lower())
        hit = []
        for b in self.category_blocks():
            cat = norm(b["category"])
            if len(cat) < 3:
                continue
            # 大类名常带中文注释（MediaWriting(媒体文本)），英文主干也要能命中
            latin = re.sub(r"[^a-z]", "", str(b["category"]).lower())
            if latin == "total" and "subtotal" in q:
                continue  # “Subtotal”里含 total，不能把总计块也算进来
            names = [cat] + ([latin] if len(latin) >= 4 else [])
            if any((x in q if x is cat else x in qlatin) for x in names):
                hit.append(b)
        return (hit[0]["start"], hit[0]["end"]) if len(hit) == 1 else None

    def _col_gap(self):
        """表头带里最宽一行的 colspan 总和 < 列数 → 有列没被解析出来（OCR 漏列）。

        010.png 就是这种：r0 只有 Day1..Day6 六个格，col_count=7，最左“时间”列整列消失。
        """
        total = int(getattr(self.grid, "col_count", 0) or 0)
        widest = 0
        for r in range(max(0, self.he) + 1):
            s, seen = 0, set()
            for c in range(total):
                cell = self.occ.get((r, c))
                if cell is None or id(cell) in seen:
                    continue
                seen.add(id(cell))
                s += max(1, int(cell.colspan or 1))
            widest = max(widest, s)
        if widest and widest < total:
            return total - widest
        return 0

    # ---------- 表级语义（离线缓存） ----------
    def _use_sem(self, sem):
        """消费离线表级语义：补列名、修 he、给 label_col。

        三条硬约束：
        1. 列名必须在表头带（0..he）里逐字出现，找不到就当模型编的，丢弃；
        2. 已经有列名的列一律不覆盖，保证 608 基线不受影响；
        3. he 只在规则判“无表头”（he<0）时才采纳语义给的值。
        """
        if not isinstance(sem, dict):
            return
        from .table_sem import cols_of

        cols = cols_of(sem)
        if not cols:
            return
        he = sem.get("he")
        if self.he < 0 and isinstance(he, int) and 0 <= he < len(self.rows) - 1:
            self.he = he
            self.header_rows = he
        band = range(0, max(0, self.he) + 1)
        added = 0
        for c, item in cols.items():
            if not (0 <= c < self.width):
                continue
            name = item["name"]
            if not name or (self.cols.get(c) or "").strip():
                continue
            if not self._verbatim(name, c, band):
                continue
            self.cols[c] = name
            added += 1
        if added:
            self._cells = None
        self.sem = sem
        self.no_header = not any((v or "").strip() for v in self.cols.values())

        lc = sem.get("label_col")
        if isinstance(lc, int) and 0 <= lc < self.width:
            start = max(0, self.he + 1)
            total = max(1, len(self.rows) - start)
            filled = sum(1 for r in range(start, len(self.rows)) if self.text(r, lc))
            texty = sum(1 for r in range(start, len(self.rows))
                        if self.text(r, lc) and not _NUMISH.match(self.text(r, lc)))
            if filled / total >= 0.5 and texty / max(1, filled) >= 0.5:
                self.label_col = lc

    def _verbatim(self, name, c, band):
        """列名的每一段（多级表头用 / 分隔）都要能在该列的表头带里找到原文。"""
        buf = "".join(_loose(self.text(r, c)) for r in band)
        if not buf:
            return False
        parts = [p for p in re.split(r"[/／]", name) if p.strip()]
        if not parts:
            return False
        return all(_loose(p) in buf for p in parts)

    def sem_score(self, question, c):
        """问句 ↔ 该列语义描述的重合度（0~1）。只在列名零命中时作兜底，不参与常规打分。"""
        if not self.sem:
            return 0.0
        from .table_sem import cols_of

        item = cols_of(self.sem).get(c) or {}
        text = (item.get("meaning") or "") + " " + (item.get("name") or "")
        q = _loose(question)
        if not q or not text.strip():
            return 0.0
        best = 0.0
        for tok in re.split(r"[\s，,、/／；;：:（）()]+", text):
            t = _loose(tok)
            if len(t) >= 2 and t in q:
                best = max(best, min(1.0, len(t) / 6))
        return round(best, 3)

    def _detect_parts(self):
        """复合列：一个物理列装两个逻辑列（表头 "ALL V P"，数据 "57.4 14.0%"）。

        两个条件同时成立才认：
          1. 叶子表头里能切出 ≥2 个名字（连续单字母并成一个词：V P → VP）；
          2. 该列 ≥60% 的非空数据格能切成同样多的段。
        只认这两条：单看表头会把 "Total Assets" 误拆，单看数据会把 "4,598,638 $"
        这类"数值+单位"误拆。

        依据：TSR 顶向下/底向上（arXiv:2010.04565）的启发式——表头里并排的标签
        在垂直空白处拆列；TableFormer（arXiv:2203.01017）把多行文本表头当结构。
        """
        out = {}
        for c in range(self.width):
            name = (self.cols.get(c) or "").strip()
            if not name:
                continue
            leaf = name.split("/")[-1].strip()
            toks = [t for t in re.split(r"\s+", leaf) if t]
            merged, buf = [], ""
            for t in toks:
                if len(t) == 1 and t.isalpha():
                    buf += t
                    continue
                if buf:
                    merged.append(buf)
                    buf = ""
                merged.append(t)
            if buf:
                merged.append(buf)
            if len(merged) < 2:
                continue
            vals = hit = 0
            for r in range(self.he + 1, len(self.rows)):
                raw = (self.text(r, c) or "").strip()
                if not raw:
                    continue
                vals += 1
                segs = [s for s in re.split(r"\s+", raw) if s]
                if len(segs) == len(merged):
                    hit += 1
            if vals >= 3 and hit >= max(2, int(vals * 0.6)):
                out[c] = merged
        return out

    def _row_is_header_like(self, r):
        """还能再算一层表头的行：多个短文字、无数据、不是分组行。"""
        vals = [t for t in (self.text(r, c) for c in range(self.width)) if t]
        if len(vals) < 2 or len(set(vals)) < 2:
            return False
        if any(_is_datacell(t) or len(t) > 24 for t in vals):
            return False
        return True

    def _header_duplicated(self):
        """表头行里的文字又出现在下面的数据行 → 说明表头多吞了一行。

        只比该行自己的格，不比 rowspan 继承下来的值：合并格（“类别”跨 4 行）
        在下面每一行都“读得到”同一个词，那是同一个格，不是重复。
        用 text() 比继承值会把多层表头一路削平（006.pdf 的 he 就是这么从 2 削到 0 的）。
        """
        r = self.he
        for c in range(self.width):
            t = self.text(r, c)
            if not t or t.strip() in _EMPTY:
                continue
            # 只比紧邻的 1~2 行：同一格里再出现一次说明表头多吞了一行；
            # 扫全表会把“第二张表的同名表头”当成重复（017.jpg 的 District 2
            # 表头重复 District 1 的 Ranking/Pts/School，把 he 从 2 削到 1）。
            for rr in range(r + 1, min(len(self.rows), r + 3)):
                cell = self.occ.get((rr, c))
                if cell is None or cell.row != rr:
                    continue
                if (cell.text or "").strip() == t:
                    return True
        return False

    def _trim_header(self):
        while self.he > 0 and (self._header_duplicated() or self._header_has_value()
                               or self._header_redundant() or self._header_data_row()):
            self.he -= 1
            self.cols = self._align_cols(col_names(self.rows, self.he))

    def _header_redundant(self):
        """表头最后一行没带来任何新列名（整行是上一层的重复、或合并格回填）→ 不算一层。

        ICPR-2016 的 header extension 判据反向使用：一层表头必须“新增至少一个
        与上层不同的非空格”，否则它只是被解析器复制出来的噪声。
        """
        r = self.he
        if r <= 0:
            return False
        for c in range(self.width):
            t = self.text(r, c)
            if not t:
                continue
            if not any(self.text(rr, c) == t for rr in range(0, r)):
                return False
        return True

    def _header_data_row(self):
        """表头带最后一行其实是“指标名 + 重复取值”的数据行。

        058 的模型对比表：row0 是模型名，row1 是 Base，row2 是
        Architecture/MoE/MoE/MoE。row2 的 c1 是长指标名、c2 起是同一个
        短值重复出现，这不是列名层，应该退回 row1。
        """
        r = self.he
        if r <= 0 or self.width < 4:
            return False
        label = (self.text(r, 1) or "").strip()
        if len(label) < 6:
            return False
        rest = [(self.text(r, c) or "").strip() for c in range(2, self.width)]
        rest = [t for t in rest if t and t not in _EMPTY]
        return len(rest) >= 2 and len(set(rest)) == 1

    def _header_has_value(self):
        """表头行里出现数值/百分比/时间 → 那其实是数据行。"""
        return any(_is_datacell(self.text(self.he, c)) for c in range(self.width))

    def _he_by_rule(self):
        """表头行数不靠上游传，按规则现场判：表头行是纯文字行。

        explode-data 的写法：首个“真正带数据”的行之前都是表头。
        判“带数据”要同时满足两条（SPARTAN 的逐层判法）：
        1) 至少两个数据格 —— 一格数字可能是表头里的年份/序号；
        2) 排除纯年份（19xx/20xx）—— 年份是列名层，不是数据。
        扫描上限放到 8 行：006.pdf 的坏账表是 4 层表头，旧的上限 4 行
        扫不到第 5 行的数据，he 一直是 0，列名退化成“类别/类别/类别”。
        """
        for r in range(min(8, len(self.rows))):
            n = 0
            for c in range(self.width):
                t = self.text(r, c)
                if t and _is_datacell(t) and not re.fullmatch(r"(19|20)\d{2}", t.strip()):
                    n += 1
            if n >= 2:
                if r > 0:
                    self.he = r - 1
                break
        # 表头带尾部的整行合并标题（High Risk Errors / Historical Results /
        # Income Statement）保留在 he 里：col_names 会把它当噪声跳过，数据仍从
        # 它下面开始；若在这里把 he 一路削掉，080 的年份列会变成数据行。
        # 旧版这里会把 080 的 he 从 2 削到 0，轴查询因此定位到横幅行。

    def _looks_like_header(self):
        """flatten 判“无表头”，但首行其实是表头的表（首列空的模型对比表）。"""
        if len(self.rows) < 3:
            return False
        head = [t for t in (self.text(0, c) for c in range(self.width)) if t]
        if len(head) < 2 or len(set(head)) < 2 or max(len(t) for t in head) > 32:
            return False
        num = tot = 0
        for r in range(1, len(self.rows)):
            for c in range(self.width):
                t = self.text(r, c)
                if t:
                    tot += 1
                    num += _is_datacell(t)
        return tot > 0 and num / tot >= 0.15

    # ---------- 表头对齐 ----------
    def _leading_empty_cols(self):
        """整列全空的左侧列（PDF 版式常见），按偏移量裁掉。"""
        n = int(getattr(self.grid, "col_count", 0) or 0)
        for c in range(n):
            if any((self.grid.text_at(self.occ, r, c) or "").strip()
                   for r in range(len(self.rows))):
                return c
        return 0

    def _col_numeric_ratio(self, c):
        tot = hit = 0
        for r in range(max(0, self.he + 1), len(self.rows)):
            t = self.text(r, c)
            if not t:
                continue
            tot += 1
            if parse_num(t) is not None:
                hit += 1
        return hit / tot if tot else 0.0

    # ---------- 列指纹（没有可用列名时的第二方案） ----------
    def col_profile(self, c):
        """一列“长什么样”：填充率、数值率、百分比率、整数率、单位、示例值。

        只看值不看列名，所以表头为空、为“col1/列1”、或列名与问句措辞完全对不上时
        仍然能用（ICE 的做法：用列内容代替列名）。
        """
        if c in self._profiles:
            return self._profiles[c]
        start = max(0, self.he + 1)
        total = max(1, len(self.rows) - start)
        texts = []
        for r in range(start, len(self.rows)):
            t = self.text(r, c)
            if t:
                texts.append(t)
        nums = [n for n in (parse_num(t) for t in texts) if n is not None]
        n = max(1, len(texts))
        ints = sum(1 for v in nums if abs(v - round(v)) < 1e-9)
        p = {
            "fill": round(len(texts) / total, 3),
            "numeric": round(len(nums) / n, 3),
            "pct": round(sum(1 for t in texts if t.strip().endswith(("%", "％"))) / n, 3),
            "int": round(ints / max(1, len(nums)), 3),
            "unit": money_unit(self.header_of(c)) or "",
            "samples": texts[:3],
        }
        self._profiles[c] = p
        return p

    def fingerprint_score(self, question, c):
        """问句要的量纲 ↔ 这一列的形态，0~1。

        只在“按列名一条都没命中”时供 link 兜底，不参与正常列名打分，
        因此不会把已经在 608 里答对的题改到别的列上。
        """
        q = question or ""
        p = self.col_profile(c)
        if p["fill"] < 0.3 or not p["samples"]:
            return 0.0
        head = self.header_of(c)
        s = 0.0
        if any(w in q for w in _TYPE_HINTS["pct"]) and p["pct"] >= 0.5:
            s += 0.6
        if any(w in q for w in _TYPE_HINTS["count"]):
            if p["numeric"] >= 0.5 and p["pct"] < 0.3 and p["int"] >= 0.6:
                s += 0.5
        if any(w in q for w in _TYPE_HINTS["money"]):
            if p["numeric"] >= 0.5 and p["pct"] < 0.3:
                s += 0.4
            if p["unit"] or any(w in head for w in ("金额", "余额", "收入", "成本",
                                                    "费用", "资产", "负债")):
                s += 0.2
        for words in _TYPE_HINTS.values():
            if any(w in head and w in q for w in words):
                s += 0.3
                break
        return min(1.0, s)

    def _align_cols(self, cols):
        """表头与数据列错位的通用修正（PDF 里“编制单位”占了数据列的位置）。

        做法：把“期别列”（本期/上期/期末…）对齐到数据里真正的数值列，
        整体平移列名。只有两边数量一致且偏移不为 0 时才动，避免误伤。
        """
        cols = dict(cols or {})
        numeric = [c for c in range(self.width) if self._col_numeric_ratio(c) >= 0.5]
        period_cols = [c for c, n in cols.items() if period_axis({c: n}).get(c)]
        if len(numeric) >= 2 and len(period_cols) == len(numeric):
            k = numeric[0] - min(period_cols)
            if k:
                new = {c + k: n for c, n in cols.items() if 0 <= c + k < self.width}
                if len(new) >= max(2, len(cols) - abs(k)):
                    cols = new
        return cols

    # ---------- 基础 ----------
    def _detect_units(self):
        for c in self.grid.cells:
            u = money_unit(c.text or "")
            if u:
                return u
        return ""

    def text(self, r, c, seg=None):
        """格内文本；seg=None 取整格，seg=n 取第 n 段（按换行切，从 0 起）。"""
        raw = (self.grid.text_at(self.occ, r, c + self.c0) or "").strip()
        if seg is None:
            return raw
        parts = self.grid.segs(self.occ, r, c + self.c0)
        return parts[seg][1] if 0 <= seg < len(parts) else ""

    def header_of(self, c):
        """列名：优先用对齐后的列名表，退回表头区纵向拼接。"""
        n = self.cols.get(c)
        if n:
            # 多层表头里“整行同值”的子层会被 col_names 当标题行丢掉
            # （058 的 Base 行）。若完整路径只是在列名后多一层，就用完整路径，
            # 这样问句里的 “DeepSeek-V4-Pro Base” 才能落到这一列。
            p = header_path(self.occ, self.he + 1, c + self.c0)
            if p and p != n and p.startswith(n + "/"):
                return p
            return n
        return header_path(self.occ, self.he, c + self.c0)

    @property
    def numeric_cols(self):
        """整表的数值列（≥50% 非空单元格可解析为数）。"""
        return [c for c in range(self.width) if self._col_numeric_ratio(c) >= 0.5]

    def period_of_col(self, c):
        return cell_period(self.header_of(c))

    @property
    def col_periods(self):
        """{col: current/prior}：列名上的期别轴。"""
        return period_axis(self.cols)

    def columns_for_period(self, period):
        got = [c for c, p in self.col_periods.items() if p == period]
        if got:
            return got
        # 年份列：表头就是 "2012..2017" 这种，col_periods 只记本期/上期，没记年份。
        p = str(period or "").strip()
        if re.fullmatch(r"(19|20)\d{2}", p):
            return [c for c in range(self.width) if p in (self.header_of(c) or "")]
        return []

    def _is_group_row(self, r):
        """分组小标题行：非空格子都写同一句话（“Base|Base|Base”），不是数据行。"""
        vals = [t for t in (self.text(r, c) for c in range(self.width)) if t]
        return len(vals) >= 2 and len(set(vals)) == 1 and len(vals[0]) <= 12

    def row_label(self, r):
        """行标签：该行最左侧 3 列里第一个非空、非纯数字的文字。

        只由符号组成的格子不算标签（084.png 的勾选列“✓”会把标签顶掉）。
        """
        if self.label_col is not None:
            t = self.text(r, self.label_col)
            if t and t not in _EMPTY and not _NUMISH.match(t) and _loose(t):
                return t
        for c in range(min(3, self.width)):
            t = self.text(r, c)
            if t and t not in _EMPTY and not _NUMISH.match(t) and _loose(t):
                return t
        for c in range(self.width):
            t = self.text(r, c)
            if t and t not in _EMPTY and not _NUMISH.match(t) and _loose(t):
                return t
        return ""

    def row_label_variants(self, r):
        """层级行标签：合并格的上级分组 + 本行叶子，给出几种可匹配写法。

        081.png：c0 “ABC Public School”(rowspan 2) + c2 “XI” 同属一行，
        题面问“ABC Public School XI”，单取第一个非空格子永远匹配不上。
        返回顺序：叶子 / 逐级拼接（最多 4 个），供检索做多写法召回。
        """
        labels = []
        leaf = ""
        for c in range(min(3, self.width)):
            cell = self.occ.get((r, c + self.c0))
            t = (cell.text or "").strip() if cell else ""
            if not t or t in _EMPTY or _NUMISH.match(t) or not _loose(t):
                continue
            if cell.row == r:
                leaf = t                     # 最右的本行格子更像真正的叶子标签
        groups = []
        for c in range(min(3, self.width)):
            cell = self.occ.get((r, c + self.c0))
            t = (cell.text or "").strip() if cell else ""
            if not t or cell.row >= r or cell.rowspan <= 1:
                continue
            if t in _EMPTY or _NUMISH.match(t) or not _loose(t):
                continue
            if t != leaf and t not in groups:
                groups.append(t)
        base = leaf or self.row_label(r)
        if base:
            labels.append(base)
        acc = ""
        for g in groups:
            acc += g
            labels.append(acc + base if base else acc)
        # 保守起见把原 row_label 也留作一种写法，避免叶子判定把真标签挤掉
        rl = self.row_label(r)
        if rl:
            labels.append(rl)
        uniq = []
        for x in labels:
            x = (x or "").strip()
            if x and x not in uniq:
                uniq.append(x)
        return uniq[:4]

    @property
    def cells(self):
        """所有值格（表头区之外、非空、且不是行标签本身）。"""
        if self._cells is not None:
            return self._cells
        out = []
        for r in range(max(0, self.he + 1), len(self.rows)):
            label = self.row_label(r)
            for c in range(self.width):
                cell = self.occ.get((r, c + self.c0))
                if cell is None or cell.row != r or cell.col != c:
                    continue
                t = (cell.text or "").strip()
                if not t or t in _EMPTY:
                    continue
                out.append({
                    "r": r, "c": c, "text": t, "num": parse_num(t),
                    "row_label": label, "col_path": self.header_of(c),
                    "period": self.period_of_col(c),
                    "is_label": norm(t) == norm(label) and not _NUMISH.match(t),
                })
        self._cells = out
        return out

    # ---------- 链接 ----------
    def column_groups(self):
        """叶子表头重复出现的块 = 上层组名块，返回 [{name, c0, c1}]。

        062 这种 “DS Gem Tie DS% …” 左右各来一遍的表，靠重复模式切块，
        再把块上方的碎片组名按列序拼起来（Writing + Quality + (写作质量)）。
        """
        cached = getattr(self, "_col_groups", None)
        if cached is not None:
            return cached
        names = [norm(self.text(self.he, c)) for c in range(self.width)]
        cuts, period = [], None
        for p in range(3, self.width // 2 + 1):
            if names[2:2 + p] and names[2:2 + p] == names[2 + p:2 + 2 * p]:
                period = p
                break
        if period:
            c = 2 + period
            while c + period <= self.width:
                cuts.append(c)
                c += period
        bounds = [0] + cuts + [self.width]
        out = []
        for a, b in zip(bounds, bounds[1:]):
            if b - a < 2:
                continue
            frag = []
            for r in range(self.he):
                for c in range(a, b):
                    t = (self.text(r, c) or "").strip()
                    if t and t not in frag:
                        frag.append(t)
            out.append({"name": " ".join(frag), "c0": a, "c1": b - 1})
        self._col_groups = out if len(out) > 1 else []
        return self._col_groups

    def find_columns(self, text, top=3):
        out = []
        # 同一组列名在左右两块重复出现时（DS…DS% 两遍），题面点到大组名就只在该块里找
        allowed = None
        for g in self.column_groups():
            gn = norm(g["name"])
            cjk = re.findall(r"[\u4e00-\u9fa5]{2,}", g["name"])
            if (gn and gn in norm(text)) or any(x in str(text) for x in cjk):
                allowed = set(range(g["c0"], g["c1"] + 1))
                break
        # 中文问句 ↔ 英文表头：先扩出等价英文词，再按 token 命中给分。
        # 不做这步，“住宅客户 Total”只能落到 fingerprint，两个 Total 列形状一样必然打平。
        from . import lexicon
        qx = lexicon.expand(text)
        qtok = {w for w in re.findall(r"[a-z]{3,}", str(qx).lower())}
        cjk = lexicon._has_cjk(text)
        for c, name in self.cols.items():
            if allowed is not None and c not in allowed:
                continue
            if not norm(name):
                continue
            s = _score(text, name)
            # 多层表头：每一段单独也算命中
            for part in str(name).split("/"):
                if len(norm(part)) >= 2:
                    s = max(s, _score(text, part) * 0.9)
            # 整条路径覆盖问句里的所有词（"After ALL" 同时命中组名与叶子名）；
            # 单看某一段会把 After ALL 判给 Before ALL。
            qw = [w for w in re.findall(r"[a-z]{2,}", str(text).lower())]
            if len(qw) >= 2:
                # 按词比，不按子串：ALL 不能命中 ALLd
                pth = set(re.findall(r"[a-z]{2,}", str(name).lower()))
                if all(w in pth for w in qw):
                    s = max(s, 2.4)
            if cjk and qtok:
                words = {w for w in re.findall(r"[a-z]{3,}", str(name).lower())}
                hit = len(qtok & words)
                if hit:
                    # 一个 token 命中就够压过 fingerprint 兜底（1.25~1.75），
                    # 命中的 token 越多越靠前，但不超过“整串命中”的 2.0+
                    s = max(s, 1.0 + 0.4 * hit)
            if s >= 0.5:
                out.append({"col": c, "name": name, "score": round(s, 3),
                            "period": self.period_of_col(c), "kind": "column"})
        # 复合列的子列：After Perturb/VP 与 After Perturb/ALL 共用一个物理列，
        # 只有在问句点到了子列名时才建虚拟列（part=i），值由执行器按段取。
        for c, names in (self.parts or {}).items():
            if allowed is not None and c not in allowed:
                continue
            grp = "/".join((self.cols.get(c) or "").split("/")[:-1])
            for i, nm in enumerate(names):
                full = (grp + "/" + nm).strip("/")
                s2 = max(_score(text, nm), 0.9 * max(
                    [_score(text, p) for p in full.split("/") if len(norm(p)) >= 2] or [0.0]))
                qw = [w for w in re.findall(r"[a-z]{2,}", str(text).lower())]
                if len(qw) >= 2:
                    pth = set(re.findall(r"[a-z]{2,}", full.lower()))
                    if all(w in pth for w in qw):
                        s2 = max(s2, 2.4)
                if s2 >= 1.0:
                    out.append({"col": c, "part": i, "name": full, "score": round(s2, 3),
                                "period": self.period_of_col(c), "kind": "column",
                                "via": "part"})
        out.sort(key=lambda d: (-d["score"], d["col"], 0 if d.get("part") is not None else 1))
        if not out:
            # 列名一条都没命中（表头为空、列名写的是“列1/col1”、或措辞完全对不上）：
            # 改用列指纹——问句要什么量纲，就找值长成那样的列。
            fp = []
            for c in range(self.width):
                s = max(self.fingerprint_score(text, c), 0.9 * self.sem_score(text, c))
                if s >= 0.5:
                    fp.append({"col": c, "name": self.header_of(c) or f"col{c}",
                               "score": round(1.25 + 0.5 * s, 3),
                               "period": self.period_of_col(c),
                               "kind": "column", "via": "fingerprint"})
            fp.sort(key=lambda d: (-d["score"], d["col"]))
            return fp[:2]
        return out[:top]

    def find_rows(self, text, top=3, min_score=0.75):
        out, seen = [], set()
        scope = self.category_scope(text)
        # Twice times a year / Two times a year 这类同义写法先归一，否则 LCS 只有 0.6 落不下来
        from . import lexicon
        alt = lexicon.rewrite(text)
        # 中文行名（“总样本量”→ Sample Size）：row 标签是英文时靠词表桥接
        alt = lexicon.expand(alt)
        for r in range(max(0, self.he + 1), len(self.rows)):
            if scope and not (scope[0] <= r <= scope[1]):
                continue
            lab = self.row_label(r)
            if not lab or r in seen:
                continue
            if self._is_group_row(r):
                continue
            # 行标签可能不止首列（“Long Context | LongBench-V2 (EM)”两级行头），
            # 前 3 列的非数值文字都参与比对
            s = max(_score(text, lab), _score(alt, lab))
            for k in label_keys(lab)[1:]:
                s = max(s, _score(text, k) * 0.98, _score(alt, k) * 0.98)
            for c in range(min(3, self.width)):
                if self.label_col is not None and c < self.label_col:
                    continue  # 首列是跨行大类，不是叶子行名
                t = self.text(r, c)
                if not t or t == lab or _NUMISH.match(t) or len(t.strip()) < 6:
                    continue
                for k in label_keys(t):
                    s = max(s, _score(text, k) * 0.97)
            # 只比行标签，避免把含该词的长文本整行算进来
            if s >= min_score:
                seen.add(r)
                out.append({"row": r, "label": lab, "score": round(s, 3), "kind": "row"})
        out.sort(key=lambda d: (-d["score"], d["row"]))
        return out[:top]

    def find_values(self, text, top=5, threshold=0.8):
        out = []
        for cell in self.cells:
            if cell["is_label"] or _NUMISH.match(cell["text"]):
                continue
            s = _score(text, cell["text"])
            if s >= threshold:
                out.append({"r": cell["r"], "c": cell["c"], "text": cell["text"],
                            "score": round(s, 3), "kind": "cell",
                            "row_label": cell["row_label"],
                            "col_path": cell["col_path"]})
        out.sort(key=lambda d: (-d["score"], d["r"], d["c"]))
        return out[:top]

    def find_anywhere(self, text, top=3, threshold=0.85):
        """在整个表里找标签（不限首列），用于“标签|值”横排的键值表。

        命中后值不一定在下面，也可能在右边，由调用方看邻居决定。
        """
        lt = _loose(text)
        if len(lt) < 2:
            return []
        out = []
        for r in range(len(self.rows)):
            for c in range(self.width):
                t = self.text(r, c)
                if not t or len(t) > 40:
                    continue
                h = _loose(t)
                if not h:
                    continue
                s = 3.0 if h == lt else (2.0 + len(lt) / len(h) if lt in h else
                                         lcs_len(lt, h) / len(lt))
                if s >= threshold:
                    out.append({"r": r, "c": c, "text": t, "score": round(s, 3)})
        out.sort(key=lambda d: (-d["score"], d["r"], d["c"]))
        return out[:top]

    def find_sections(self, text, top=3):
        out = []
        for title, items in sections(self.rows, self.he, self.width):
            if not title:
                continue
            s = _score(text, title)
            if s >= 0.9:
                out.append({"section": title, "row": items[0].r if items else None,
                            "n": len(items), "score": round(s, 3), "kind": "section"})
        out.sort(key=lambda d: -d["score"])
        return out[:top]

    def section_rows(self, title):
        return section_items(self.rows, self.he, self.width, title)


def build_model(grid, header_rows=None):
    return TableModel(grid, header_rows)
