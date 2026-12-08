# -*- coding: utf-8 -*-
"""无线表读法 v2：数值右边缘聚类定列，锚点间的“大跳”切表，行间大空白切表。

067 这种“一页 4 张无线财报表（2×2 排布）”的读法是：
1. 全页数值右边缘聚类 → 得到 10 条列位（左右两栏各 5 条）；
2. 相邻列位间距里出现一次明显更大的跳（左栏末列 → 右栏首列）→ 说明换了一张表；
3. 同一栏里上下叠着的表，靠“表头行（2022 2023 2024E 2025E 2026E）”和行间空白切开。
"""
import re
import sys

NUM = re.compile(
    r"^[<>≤≥~]?\s*[（(]?[-−]?[\d,]+(?:\.\d+)?(?:[–\-~][\d.,]+)?[)）]?%?$")

YEAR = re.compile(r"^(19|20)\d{2}[AE]?$")


def _words(pg):
    out = []
    for w in pg.get_text("words"):
        if w[4].strip():
            out.append((w[0], w[1], w[2], w[3], w[4].strip()))
    return out


def _num_anchors(words, tol=4.5, need=4):
    rights = sorted(w[2] for w in words if NUM.match(w[4]))
    if not rights:
        return []
    groups, cur = [], [rights[0]]
    for x in rights[1:]:
        if x - cur[-1] <= tol:
            cur.append(x)
        else:
            groups.append(cur)
            cur = [x]
    groups.append(cur)
    return sorted(sum(g) / len(g) for g in groups if len(g) >= need)


def _split_anchors(anchors, words=None, factor=2.2):
    """锚点之间的间距突然变大 → 换表（左右两栏）。"""
    if len(anchors) < 2:
        return [anchors] if anchors else []
    gaps = [anchors[i + 1] - anchors[i] for i in range(len(anchors) - 1)]
    med = sorted(gaps)[len(gaps) // 2]
    def has_label(a, b):
        """空当里是否夹着非数值、有宽度的字（＝另一张表的科目名）。"""
        if words is None:
            return True
        for w in words:
            if a - 1 <= w[0] <= b + 1 and w[2] > a and not NUM.match(w[4]) and (w[2] - w[0]) > 8:
                return True
        return False

    out, cur = [], [anchors[0]]
    for i, g in enumerate(gaps):
        if med > 0 and g > factor * med and has_label(anchors[i], anchors[i + 1]):
            out.append(cur)
            cur = [anchors[i + 1]]
        else:
            cur.append(anchors[i + 1])
    out.append(cur)
    return out


def _text_anchors(words, right_of, tol=6.0, need=4, min_w=8):
    """非数值 token 的左缘聚类 → 文字列的列位（Species / Key references 这类）。"""
    xs = sorted(w[0] for w in words
                if not NUM.match(w[4]) and (w[2] - w[0]) >= min_w and w[0] > right_of)
    if not xs:
        return []
    groups, cur = [], [xs[0]]
    for x in xs[1:]:
        if x - cur[-1] <= tol:
            cur.append(x)
        else:
            groups.append(cur)
            cur = [x]
    groups.append(cur)
    return [sum(g) / len(g) for g in groups if len(g) >= need]


def _merge_anchors(nums, texts, gap=10.0):
    """两套列位合并：靠得太近的（同一列）只留数值那条。"""
    out = []
    for a in sorted(nums):
        out.append((a, "num"))
    for t in texts:
        if all(abs(t - a) > gap for a, _ in out):
            out.append((t, "text"))
    return sorted(out)


def _lines(words, tol=3.0):
    ws = sorted(words, key=lambda w: (w[1], w[0]))
    lines, cur = [], []
    for w in ws:
        if cur and abs(w[1] - cur[-1][1]) <= tol:
            cur.append(w)
        else:
            if cur:
                lines.append(sorted(cur, key=lambda x: x[0]))
            cur = [w]
    if cur:
        lines.append(sorted(cur, key=lambda x: x[0]))
    return lines


NOTE_HEAD = ("注", "资料来源", "数据来源", "For ", "Note", "Source")


def _table_rows(words, anchors):
    """一个锚点组内逐行归列；最左锚点左边的非数值 token 归为行标签。

    只有标签、没有数字的行有两层含义：
      · 紧贴上一行、且是短标签（<=8 字）→ 上一格科目名的**折行续写**，接回去（067 的
        “短期借款及交易性金融 / 负债”、063 的“Nandakumar and / Mein, 1993”）；
      · 注释 / 资料来源 → 丢掉，不接（065 表下那行“注：摊薄每股收益…”）。
    """
    left = anchors[0] - 4
    rows = []
    pending = ""
    for ln in _lines(words):
        label, cells = [], [[] for _ in anchors]
        for w in ln:
            if w[2] <= left:
                label.append(w)
                continue
            pos_ = w[2] if NUM.match(w[4]) else w[0]
            k, best = 0, 1e9
            for ai, a in enumerate(anchors):
                d = abs(pos_ - a)
                if d < best:
                    best, k = d, ai
            cells[k].append(w)
        txt = " ".join(x[4] for x in label).strip()
        if not any(cells):
            if not txt or txt.startswith(NOTE_HEAD):
                continue
            # 孤标签行 = 下一行科目名的上半截，先存着，等下一条有数字的记录到来时挂上去
            if len(txt) <= 14:
                pending = (pending + txt).strip()
            continue
        full = (pending + txt).strip() or txt
        pending = ""
        rows.append((ln[0][1], full, [" ".join(x[4] for x in c).strip() for c in cells]))
    return rows


def _split_tables(rows, factor=1.7):
    """行距突然变大，或出现一行“纯年份表头”，就在那里切表。"""
    if not rows:
        return []
    ys = [r[0] for r in rows]
    diffs = sorted(ys[i + 1] - ys[i] for i in range(len(ys) - 1))
    med = diffs[len(diffs) // 2] if diffs else 1
    out, cur = [], [rows[0]]
    for i in range(1, len(rows)):
        big_gap = med > 0 and (ys[i] - ys[i - 1]) > factor * med
        is_head = (not rows[i][1]) and sum(1 for v in rows[i][2] if YEAR.match(v)) >= 3
        if big_gap or is_head:
            out.append(cur)
            cur = [rows[i]]
        else:
            cur.append(rows[i])
    out.append(cur)
    return [t for t in out if len(t) >= 3]


def read(path):
    import fitz
    pg = fitz.open(path)[0]
    words = _words(pg)
    anchors = _num_anchors(words)
    groups = _split_anchors(anchors, words)
    res = []
    prev_last = None
    for gi, g in enumerate(groups):
        # 左边界：不能越过上一组最后一条列位（否则会把上一表的数字抓进来），
        # 但要留够本表标签列的宽度
        lo = (prev_last + 1.5) if prev_last is not None else 0
        hi = g[-1] + 12
        sub = [w for w in words if w[0] >= lo and w[2] <= hi]
        # 拒识：整段里数值占比太低（正文段落）或列位太少，不认成表
        if len(g) < 3:
            prev_last = g[-1]
            continue
        dens = sum(1 for w in sub if NUM.match(w[4])) / max(1, len(sub))
        if dens < 0.32:
            prev_last = g[-1]
            continue
        for ti, t in enumerate(_split_tables(_table_rows(sub, g))):
            # 逐行“填了几个数字格”的中位数：表至少每行填一半列，正文段落只会零星命中
            fill = sorted(sum(1 for v in r[2] if v) for r in t)
            if not fill or fill[len(fill) // 2] < max(2, len(g) * 0.5):
                continue
            res.append({"group": gi, "table": ti, "anchors": [round(a, 1) for a in g],
                        "rows": [[r[1]] + r[2] for r in t]})
        prev_last = g[-1]
    return res


def main(argv):
    if not argv:
        print(__doc__)
        return
    show = "--rows" in argv
    for i, sec in enumerate(read(argv[0])):
        rows = sec["rows"]
        print("表%d 栏%db 锚点%d 行数%d 首行标签:%r" %
              (i, sec["group"], len(sec["anchors"]), len(rows), rows[0][0] if rows else ""))
        if show:
            for r in rows[:6]:
                print("   ", r)
            if len(rows) > 6:
                print("    ...")


if __name__ == "__main__":
    main(sys.argv[1:])
