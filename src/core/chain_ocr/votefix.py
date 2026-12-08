# -*- coding: utf-8 -*-
"""votefix.py —— 同一张表内的「字符级」纠正。只做两件事，都不改结构。

1) vote(matrix)：同一个词的多种写法，取出现次数最多的那种。
   分组键 = 去掉空白和标点再小写，所以 "% age of" 和 "%age of" 会归到一组，
   而 "IInd" 和 "IIIrd" 键不同，绝不会被并掉。

2) ordinals(row)：序数系列的一致性。
   依据：`11nd` / `111rd` 不是合法英文序数（11 只能是 11th），所以那些竖笔只能是罗马数字 I。
   一旦判定这一行是罗马序数系列，就按列的先后把前缀统一成 I / II / III，
   后缀（st/nd/rd）保留原样。阿拉伯序数（1st/2nd/3rd）不动。

判据来源：012 人读时对 `Ist` 做过 16x 像素比对（首字符与 IIIrd 的竖笔一致、与序号 1 的旗+底衬线不同）。
"""
import re
from collections import Counter

_PUNCT = re.compile(r"[\s\u3000.,;:!?()\[\]{}'\"‘’“”/\\|_\-–—%&*+=<>~`]+")


def _key(s):
    return _PUNCT.sub("", str(s or "")).lower()


def vote(matrix, min_len=6):
    """同键不同写法 → 取多数；票数相同取更长的那个（信息更全）。"""
    groups = {}
    for r, row in enumerate(matrix):
        for c, v in enumerate(row):
            if not v or len(v) < min_len:
                continue
            groups.setdefault(_key(v), []).append((r, c, v))
    fixed = 0
    for k, items in groups.items():
        forms = Counter(v for _, _, v in items)
        if len(forms) < 2:
            continue
        top = max(forms.items(), key=lambda kv: (kv[1], len(kv[0])))
        best, n = top
        # 必须有严格多数，避免把少数正确写法改成多数错误写法
        if n * 2 <= len(items):
            continue
        for r, c, v in items:
            if v != best:
                matrix[r][c] = best
                fixed += 1
    return matrix, fixed


ORD = re.compile(r"^([1IlLi]{1,4})(st|nd|rd|th)\b", re.I)
ROMAN = "I"


def ordinals(row):
    """一行里的序数系列：判定罗马/阿拉伯，罗马则按列序统一前缀。"""
    hits = []
    for c, v in enumerate(row):
        if not v:
            continue
        m = ORD.match(v.strip())
        if m:
            hits.append((c, m.group(1), m.group(2), v))
    if len(hits) < 2:
        return row, 0
    lens = [len(p) for _, p, _, _ in hits]
    # 罗马判据：出现多字符前缀（II/III/11/111），或前缀长度与后缀不匹配阿拉伯序数
    roman = any(n >= 2 for n in lens)
    if not roman:
        return row, 0
    if any(lens[i] > lens[i + 1] for i in range(len(lens) - 1)):
        return row, 0                      # 长度不是递增的，说明不是同一套系列，不动
    fixed = 0
    for rank, (c, pre, suf, v) in enumerate(hits):
        want = ROMAN * (rank + 1) + suf
        new = re.sub(r"^[1IlLi]{1,4}(st|nd|rd|th)", want, v.strip(), count=1, flags=re.I)
        if new != v:
            row[c] = new
            fixed += 1
    return row, fixed


def brackets(s):
    """括号配对：`[All year together)` 这种一开一闭不同类的，按闭合符改开符。

    依据是排版常识（同一对括号必须同类），不涉及任何表外信息。
    """
    if not s:
        return s, 0
    pairs = {"(": ")", "[": "]", "{": "}", "（": "）", "【": "】"}
    closes = {v: kk for kk, v in pairs.items()}
    out, n = list(s), 0
    stack = []
    for i, ch in enumerate(s):
        if ch in pairs:
            stack.append((i, ch))
        elif ch in closes:
            if stack:
                i0, op = stack.pop()
                if pairs[op] != ch:
                    out[i0] = closes[ch]
                    n += 1
    return "".join(out), n


def fix(matrix):
    matrix, n1 = vote(matrix)
    n2 = n3 = 0
    for row in matrix:
        _, k = ordinals(row)
        n2 += k
        for c, v in enumerate(row):
            new, k3 = brackets(v)
            if k3:
                row[c] = new
                n3 += k3
    return matrix, {"vote": n1, "ordinal": n2, "bracket": n3}
