# -*- coding: utf-8 -*-
"""列角色识别 v3：行 = 数字行，标签贴行，列 = 竖线优先 / 数值右缘兜底。

v3 相对 v2 补的三件事（都是我人眼读的时候天然做了、代码里缺的）：

1. **按栏裁剪**：表只占一栏，另一栏的正文不能算进这张表的行/标签/表头。
   做法：表的横向范围由**自己的数字**定（`min(anchor) - 2w` 到 `max(anchor) + 0.7w`），
   落在外面的字一律不看；列的横向界限也只有 **落在表范围内的字** 才参与。
2. **有框线就数线**：表上真有竖线时（070 有 6 根），列界就是那些线，
   不再从数字右缘猜——人读有框线的表也是先数格子。
3. **组名不进列名**：表头一行先按字间距连成"格"；一格的字宽有 ≥70% 落在同一列 → 是叶子名；
   跨两列及以上 → 是**组名**（`Before Perturb`），不塞进相邻列的名字里。

行怎么长：种子行（数字最多的那行）当尺子，往下/往上扫"至少有 2 个数字落在同一批右缘上"的行；
中间夹的分组小标题行（`Reasoning`、`& Knowledge`）允许穿过，最多连穿 5 行。
"""
import re
from collections import Counter

from . import pdfgrid

DASH = ("–", "—", "-", "−")

# 列名上的上标（`MDE/s¹` 里的 1 是脚注标记），读列名时要脱掉
_SUP = "¹²³⁴⁵⁶⁷⁸⁹⁰"


def clean(s):
    return re.sub(r"[%s]" % _SUP, "", str(s or "")).strip()


def _lines_of(ws, tol=3.0):
    """按 y 把词聚成行。"""
    out = []
    for w in sorted(ws, key=lambda w: (w[1], w[0])):
        for ln in out:
            if abs(ln[0][1] - w[1]) <= tol:
                ln.append(w)
                break
        else:
            out.append([w])
    out.sort(key=lambda ln: ln[0][1])
    return out


def _is_num(t):
    t = str(t).strip().replace(",", "")
    return bool(re.fullmatch(r"[-−–—]?\d+(\.\d+)?%?", t))


def _is_dash(t):
    return str(t).strip() in DASH


def _val(t):
    return _is_num(t) or _is_dash(t)


def anchors_of(lines, tol=3.0, min_count=3):
    """数字右缘直方图峰值。"""
    hist = Counter()
    tot = 0
    for ln in lines:
        for w in ln:
            if _val(w[4]):
                hist[round(w[2] / tol) * tol] += 1
                tot += 1
    if tot < 4:
        return []
    peaks = sorted((x, n) for x, n in hist.items() if n >= min_count)
    merged = []
    for x, n in peaks:
        if merged and abs(x - merged[-1][0]) <= tol * 3.2:
            if n > merged[-1][1]:
                merged[-1] = [x, n]
        else:
            merged.append([x, n])
    xs = [x for x, _ in merged]
    if len(xs) < 3:
        return xs
    gaps = sorted(b - a for a, b in zip(xs, xs[1:]))
    med = gaps[len(gaps) // 2]
    best, cur = [], [xs[0]]
    for x in xs[1:]:
        if x - cur[-1] > max(24.0, 2.6 * med):
            if len(cur) > len(best):
                best = cur
            cur = [x]
        else:
            cur.append(x)
    if len(cur) > len(best):
        best = cur
    return best


def _cluster_rights(ln, tol=4.0):
    rs = sorted(w[2] for w in ln if _val(w[4]))
    cl = []
    for r in rs:
        if cl and abs(r - cl[-1][-1]) <= tol:
            cl[-1].append(r)
        else:
            cl.append([r])
    return [sum(g) / len(g) for g in cl]


def _span(anchors):
    """表的横向范围：标签列左边到最后一个数值列右边。"""
    gaps = sorted(b - a for a, b in zip(anchors, anchors[1:]))
    w = gaps[len(gaps) // 2] if gaps else 30.0
    return min(anchors) - 2.0 * w, max(anchors) + 0.7 * w, w


def tables(ls):
    """返回 [(行下标, 行, anchors)]：一张表一段。"""
    used = [False] * len(ls)
    out = []
    order = sorted(range(len(ls)), key=lambda k: -sum(1 for w in ls[k] if _val(w[4])))
    for seed in order:
        if used[seed]:
            continue
        if sum(1 for w in ls[seed] if _val(w[4])) < 2:
            continue      # 只有 2 个数值列的小表（068 表 3）也要能当种子，不能 break
        anchors = _cluster_rights(ls[seed])
        if len(anchors) < 2:
            continue
        left, right, _w = _span(anchors)

        def ok(k):
            if used[k]:
                return False
            n = 0
            for w in ls[k]:
                if not _val(w[4]):
                    continue
                if not (left - 4 <= w[2] <= right):
                    continue          # 另一栏的数字，不算
                if any(abs(w[2] - a) <= 4.5 for a in anchors):
                    n += 1
            return n >= 2

        if not ok(seed):
            continue
        hits = [k for k in range(len(ls)) if ok(k)]
        if seed not in hits:
            continue
        segs, cur = [], [seed]
        for k in hits:
            if k <= seed:
                continue
            if k - cur[-1] <= 5:      # 中间夹分组小标题也并进来
                cur.append(k)
            else:
                segs.append(cur)
                cur = [k]
        segs.append(cur)
        seg = next(s for s in segs if s[0] <= seed <= s[-1]) if any(
            s[0] <= seed <= s[-1] for s in segs) else [seed]
        lo, hi = seg[0], seg[-1]
        for s in segs:
            if s[0] > hi and s[0] - hi <= 5:
                hi = s[-1]
        if hi - lo + 1 < 2:
            continue
        rows = ls[lo:hi + 1]
        anchors = anchors_of(rows, min_count=2) or anchors
        for k in range(lo, hi + 1):
            used[k] = True
        out.append((list(range(lo, hi + 1)), rows, anchors))
    out.sort(key=lambda x: x[0][0])
    # 两段其实是一张表：行号挨着、锚点几乎一样 → 合起来（059 的下半段数字右缘偏了 5pt）
    merged = []
    for seg in out:
        if merged:
            pi, pr, pa = merged[-1]
            if (min(seg[0]) - max(pi) <= 6
                    and len(pa) == len(seg[2])
                    and max(abs(a - b) for a, b in zip(pa, seg[2])) <= 6):
                idxs = list(range(min(pi), max(seg[0]) + 1))
                ls_all = [ls[k] for k in idxs]
                rows = [ls[k] for k in idxs if _nval(ls[k], seg[2]) >= 2]
                merged[-1] = (idxs, rows, seg[2])
                continue
        merged.append(seg)
    return merged


def _nval(ln, anchors):
    """这一行有几个数字落在锚点上（竖排组名 `Knowledge & Reasoning` 是 0）。"""
    return sum(1 for w in ln if _val(w[4]) and _hit(w, anchors))


def _hit(w, anchors, wcol=30.0):
    """这个值算不算落在某一列的列位上。

    缺测符 `–` 也是值，但它的右缘不像数字那样收到锚点上（068 表 3 的 `–` 右缘差 5.4pt），
    所以对符号放宽：右缘落在"锚点往左一个列宽"之内就算命中。
    """
    if _is_dash(w[4]):
        return any(-0.65 * wcol <= a - w[2] <= 10.0 for a in anchors)
    return any(abs(w[2] - a) <= 6.0 for a in anchors)


def label_of(ln, anchors, ls, idx, left):
    first = min(anchors)
    got = [w for w in ln if w[2] < first + 2 and w[0] >= left - 2 and not _val(w[4])]
    if got:
        return " ".join(w[4] for w in sorted(got, key=lambda w: w[0])).strip()
    cand = []
    for j in (idx - 1, idx + 1):
        if 0 <= j < len(ls) and abs(ls[j][0][1] - ln[0][1]) <= 5.0:
            cand += [w for w in ls[j] if w[2] < first + 2 and w[0] >= left - 2
                     and not _val(w[4])]
    return " ".join(w[4] for w in sorted(cand, key=lambda w: w[0])).strip()


def _cells(ln, gap=6.0):
    ws = sorted(ln, key=lambda w: w[0])
    cells, cur = [], [ws[0]]
    for w in ws[1:]:
        if w[0] - cur[-1][2] > gap:
            cells.append(cur)
            cur = [w]
        else:
            cur.append(w)
    cells.append(cur)
    return cells


def label_left(rows, anchors, fallback):
    """表的左界：从最左那个数值**往左走**，走到"词间断开"为止。

    069 是右栏一张表，左栏的正文也在第一个数字左边——按公式（锚点 − 2 列宽）估，
    会把整栏正文都算进来（左刀落在 69，行数 14）。人读时不会走错：表里的名字
    `Eisenschlos et al. (2020)` 紧贴着数字，再往左是 27pt 的栏间空档。
    所以从紧邻数字的词开始，词间距 ≤10pt 的连成一片，碰到大空档就停。
    """
    first = min(anchors) + 2
    cand = [w for ln in rows for w in ln
            if not _val(w[4]) and w[2] <= first and str(w[4]).strip()
            and (w[3] - w[1]) < 2.0 * max(1.0, w[2] - w[0])]      # 排除竖排字
    if not cand:
        return fallback
    cand.sort(key=lambda w: -w[2])
    left = cand[0][0]
    for w in cand[1:]:
        if w[2] < left - 10:        # 词间断开 → 是另一栏
            break
        left = min(left, w[0])
    return left - 2


def cells_for(ln, gap=6.0):
    ws = sorted([w for w in ln if str(w[4]).strip()], key=lambda w: w[0])
    if not ws:
        return []
    cells, cur = [], [ws[0]]
    for w in ws[1:]:
        if w[0] - cur[-1][2] > gap:
            cells.append(cur)
            cur = [w]
        else:
            cur.append(w)
    cells.append(cur)
    # 格内去掉缺测符（`–` 单独成格时不参与表头）
    cells = [c for c in cells if not all(_is_dash(w[4]) for w in c)]
    return cells


def _small_chars(pg):
    """字号明显偏小的字符 = 上标/脚注号（`MDE/s¹`、`Error³`）。

    人读时这几个数字我一眼就知道是脚注标号、不算列名的一部分——依据是**字更小**，
    所以这里按字号取，不按"末尾数字"这种字符串规则猜。
    """
    chars, szs = [], []
    for b in pg.get_text("rawdict")["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                for c in sp["chars"]:
                    chars.append((c["bbox"], c["c"], sp["size"]))
                    szs.append(sp["size"])
    if not szs:
        return []
    szs.sort()
    med = szs[len(szs) // 2]
    return [(bb, ch) for bb, ch, sz in chars if sz < 0.85 * med]


def _clean_name(w, small):
    """剥掉词尾的**脚注数字**：既要是数字结尾，又要有字号偏小的字压在词尾。

    只剥数字、不剥字母——`Benchmark (Metric)` 里的 `(Metric)` 是排得小一点的正文，
    那是名字的一部分；`MDE/s¹` 的 `1` 才是脚注号。
    """
    txt = clean(w[4])
    if not txt or not small:
        return txt
    cut = 0
    while cut < len(txt) and txt[-1 - cut].isdigit():
        cut += 1
    if not cut:
        return txt
    x0, y0, x1, y1 = w[0], w[1], w[2], w[3]
    tiny = 0
    for bb, ch in small:
        if (bb[0] >= x0 + 0.45 * (x1 - x0) and bb[2] <= x1 + 1
                and bb[1] < y1 and bb[3] > y0 and ch.isdigit()):
            tiny += 1
    if tiny >= min(cut, 1) and cut < len(txt):
        return txt[:-cut]
    return txt


def _lab_name(parsed, lab0, small=None):
    """标签列的名字（`Benchmark (Metric)`、`Model`）可能在**另一排**，整块表头里找。"""
    got = []
    for cells, _ln in parsed:
        for c in cells:
            if max(w[2] for w in c) <= lab0 + 1:
                txt = " ".join(_clean_name(w, small) for w in c).strip()
                if txt:
                    got.append(txt)
    return max(got, key=len) if got else ""


def names_of(head, cols, left, right, small=None):
    """表头怎么对上列：**数格子**——一行里有几个名字、底下有几列数字，就一一对应。

    人读 `Before Perturb / dev test ...` 时并不看名字落在哪一格的边界里，而是：
    - 上排 2 个名字、纵跨 9 个数列 → 组名，不当列名；
    - 下排 9 个名字、正好 9 个数列 → 一一对应，顺序读下来。
    所以规则只有两条：**名字个数 == 数列个数 → 按顺序对位；不等 → 这排是组名/子表头，跳过。**
    """
    ncol = len(cols)
    lab0 = cols[0][1] if ncol > 1 else right    # 标签列的右界
    centers = [(a + b) / 2 for a, b in cols]
    best, best_hit = None, -1
    parsed = [(cells_for(ln), ln) for ln in head]
    for cells, _ln in parsed:
        if not cells:
            continue
        lab = [c for c in cells if max(w[2] for w in c) <= lab0]
        body = [c for c in cells if max(w[2] for w in c) > lab0]
        longest = [max(len(w[4]) for w in c) for c in body] or [0]
        if len(body) >= 3 and all(n <= 8 for n in longest):
            # 整排短词 = 档位/子表头（`Max xHigh High ...`、`Base Base Base`）
            continue
        if len(body) == ncol - 1 and len(body) > best_hit:
            best_hit, best = len(body), (lab, body)
    if best is not None:
        lab, body = best
        out = [_lab_name(parsed, lab0, small)]
        out += [" ".join(_clean_name(w, small) for w in c).strip() for c in body]
        if len(out) < ncol:
            out += [""] * (ncol - len(out))
        return out[:ncol]

    # 兜底：名字挨得太近被粘成一片（059 的名字只隔 2pt），就逐词找"最近的列心"。
    # 一格拆成两个字（`V` + 下标 `P`）时也在这里合回去；要求**每一列都有字**才认。
    for cells, _ln in parsed:
        words = [w for c in cells for w in c if max(w[2] for w in c) > lab0]
        if not words:
            continue
        buckets = [[] for _ in cols]
        for w in words:
            cx = (w[0] + w[2]) / 2
            k = min(range(1, ncol), key=lambda i: abs(centers[i] - cx))
            buckets[k].append(w)
        if any(not b for b in buckets[1:]):
            continue
        out = [_lab_name(parsed, lab0, small)]
        out += [" ".join(_clean_name(w, small) for w in
                         sorted(b, key=lambda z: z[0])).strip() for b in buckets[1:]]
        return out[:ncol]
    return ["" for _ in cols]


def _vcols(pg, y0, y1, anchors):
    """表有框线时用竖线当列界；线数要和数值列数对得上才认。

    070 那种表整张是格子：每条竖边可能画成**一个帖子矩形的一边**（宽 70pt），
    按"细线"筛就全被扔掉——所以矩形只要**纵向盖住表的高度**，它的左右边都算线。
    """
    H = max(1.0, y1 - y0)
    xs = []
    for d in pg.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                p, q = it[1], it[2]
                if abs(p.x - q.x) <= 0.8 and abs(p.y - q.y) > 3:
                    lo, hi = min(p.y, q.y), max(p.y, q.y)
                    # 070 的格子线是**一格一段短竖线**，不贯穿整表，所以只要求落在表身高度内
                    if lo <= y1 + 8 and hi >= y0 - 8:
                        xs.append(round(p.x, 1))
            elif it[0] == "re":
                r = it[1]
                if r.y0 <= y1 + 8 and r.y1 >= y0 - 8:
                    xs += [round(r.x0, 1), round(r.x1, 1)]
    xs = sorted(set(xs))
    cuts = []
    for x in xs:
        if not cuts or x - cuts[-1] > 1.5:
            cuts.append(x)
    if len(cuts) - 1 < 2:
        return []
    if not (len(anchors) - 1 <= len(cuts) - 1 <= len(anchors) + 2):
        return []
    return [(a, b) for a, b in zip(cuts, cuts[1:]) if b - a > 6]


def _cols(anchors, rows):
    """无竖线的兜底：数值列从"右缘 - 半列宽"起算，标签列取它左边那一块。"""
    left, right, w = _span(anchors)
    half = max(6.0, 0.45 * w)
    cuts = sorted(set(round(x, 1) for x in [left] + [a - half for a in anchors] + [right]))
    return [(a, b) for a, b in zip(cuts, cuts[1:]) if b - a > 6]


def _hlines(pg):
    """横线（表格框线）的 y。表头就夹在"第一行数据上面那条横线"与数据之间。"""
    ys = []
    for d in pg.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                p, q = it[1], it[2]
                if abs(p.y - q.y) <= 0.8 and abs(p.x - q.x) > 40:
                    ys.append(round((p.y + q.y) / 2, 1))
            elif it[0] == "re":
                r = it[1]
                if r.height <= 1.6 and r.width > 40:
                    ys += [round(r.y0, 1), round(r.y1, 1)]
    return sorted(set(ys))


def read_page(pg, words=None):
    ws = words if words is not None else pdfgrid._words(pg)
    ls = _lines_of(ws)
    small = _small_chars(pg)          # 上标/脚注号：字号偏小，不算名字
    out = []
    for idxs, rows, anchors in tables(ls):
        left, right, _w = _span(anchors)
        y0 = min(w[1] for ln in rows for w in ln)
        y1 = max(w[3] for ln in rows for w in ln)
        vcols = _vcols(pg, y0, y1, anchors)
        if vcols:
            left2, right = vcols[0][0], vcols[-1][1]   # 有格线：表身边界就是格线
        else:
            left2 = label_left(rows, anchors, left)    # 无格线：从标签文字往左走
        # 一行里可能同时夹着隔壁栏的正文（069 就是），所以行、列、表头**只看表身内**的字
        def inr_of(ln):
            return [w for w in ln if w[0] >= left2 - 2 and w[2] <= right + 2]

        gaps_a = sorted(b - a for a, b in zip(anchors, anchors[1:]))
        wcol = gaps_a[len(gaps_a) // 2] if gaps_a else 30.0
        keep = [(i, ln) for i, ln in zip(idxs, rows)
                if sum(1 for w in inr_of(ln)
                       if _val(w[4]) and _hit(w, anchors, wcol)) >= 2]
        if len(keep) < 2:
            # 068 表 3 前两行是 `– | 48.8`：只有 1 个真数 + 1 个缺测符，也要算数据行
            keep = [(i, ln) for i, ln in zip(idxs, rows)
                    if sum(1 for w in inr_of(ln)
                           if _val(w[4]) and _hit(w, anchors, wcol)) >= 1]
        if len(keep) < 2:
            continue
        idxs = [i for i, _ln in keep]
        rows = [ln for _i, ln in keep]
        y0 = min(w[1] for ln in rows for w in ln)
        y1 = max(w[3] for ln in rows for w in ln)
        cols = vcols or _cols(anchors, [inr_of(ln) for ln in rows])
        if len(cols) < 2:
            continue
        first = min(idxs)
        # 表头 = 紧贴数据的几行，且由**短词**组成；碰到长词（正文）或行距突然拉开就停。
        # 069 的表头和左栏正文压在同一行，靠"短词 + 只取表身内"这两条切开。
        head = []
        prev_y = y0
        skip = 0
        for i in range(first - 1, max(-1, first - 7), -1):
            ln = ls[i]
            inr = inr_of(ln)
            if not inr:
                # 表头和数据之间可能夹着一行**完全在表外**的正文（068 表 3），跳过一次
                if skip < 1 and ln[0][1] >= prev_y - 22:
                    skip += 1
                    prev_y = ln[0][1]
                    continue
                break
            if any(_val(w[4]) and _hit(w, anchors, wcol) for w in inr):
                break                      # 有数字落在列位上 → 已经是数据
            if ln[0][1] < prev_y - 22:
                break                      # 行距突然拉开 → 表头结束
            if max(len(w[4]) for w in inr) > 14:
                break                      # 长词 → 是正文
            head.insert(0, inr)
            prev_y = ln[0][1]
        out.append({
            "cols": cols,
            "names": names_of(head, cols, left2, right, small),
            "rows": len(rows),
            "labels": [label_of(ln, anchors, ls, i, left2) for i, ln in zip(idxs, rows)],
            "y0": y0,
            "y1": y1,
            "head_lines": len(head),
        })
    return out
