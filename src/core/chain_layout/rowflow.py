# -*- coding: utf-8 -*-
"""行级结构工具：合并格展开、年份锚点逐行重读。

这里不靠“请模型注意空值”的提示词，而是把读图任务缩到一行，并用代码守卫贴回。
"""
import re
import difflib

import numpy as np
from PIL import Image


def rowspan_expand(sec):
    """尾部若干行只有相邻的少数列有值，其余列全空：把首行的共享格向下继承。

    只在“整行除驱动列外全空”时触发，所以不会把 057 某列的空值误继承。
    返回 (是否修改, 继承格数)。
    """
    rows = sec.get("rows") or []
    if str(sec.get("type")) != "matrix" or len(rows) < 2:
        return False, 0
    width = max(len(r) for r in rows)
    if width < 4 or any(len(r) != width for r in rows):
        return False, 0
    start = 0
    cols = sec.get("columns") or sec.get("paths") or []
    names = []
    for c in cols:
        if isinstance(c, dict):
            p = c.get("path") or []
            names.append(str(p[-1] if p else c.get("label") or ""))
        else:
            names.append(str(c))
    if names and len(rows[0]) == len(names):
        same = sum(str(a).strip() == str(b).strip() for a, b in zip(rows[0], names))
        if same >= max(2, len(names) - 1):
            start = 1                 # 第一行是列表头，不参与合并格推断
    data_rows = rows[start:]
    if len(data_rows) < 2:
        return False, 0
    # 驱动列 = 尾部空行里仍有值的列；044 是相邻的公司/经理两列。
    tail = data_rows[1:]
    drivers = [c for c in range(width)
               if all(str(r[c]).strip() for r in tail) and str(data_rows[0][c]).strip()]
    if len(drivers) < 1 or len(drivers) >= width - 1:
        return False, 0
    if drivers != list(range(min(drivers), max(drivers) + 1)):
        return False, 0
    # 所有后续行必须除了驱动列以外全空，避免覆盖真实空值表。
    if not all(all(not str(v).strip() for c, v in enumerate(r) if c not in drivers) for r in tail):
        return False, 0
    shared = [c for c in range(width) if c not in drivers and str(data_rows[0][c]).strip()]
    if len(shared) < 2:
        return False, 0
    n = 0
    for r in tail:
        for c in shared:
            r[c] = data_rows[0][c]
            n += 1
    sec["rowspan"] = {"drivers": drivers, "shared": shared, "rows": len(data_rows)}
    return True, n


def _bands_1d(on, min_h=8):
    out, s = [], None
    for i, v in enumerate(on):
        if v and s is None:
            s = i
        elif not v and s is not None:
            if i - s >= min_h:
                out.append((s, i - 1))
            s = None
    if s is not None and len(on) - s >= min_h:
        out.append((s, len(on) - 1))
    return out


def year_anchor_boxes(path, rows):
    """为“公司/年份/指标...”表生成逐行裁剪框。

    年份所在列的黑字带是行锚点。用带高的中位数过滤注释小字，锚点数必须与模型行数一致，
    否则宁可弃权。所有坐标最终换回原图，不用等分猜行。
    """
    n = len(rows)
    if n < 3 or n > 80:
        return []
    if not all(len(r) >= 3 and re.fullmatch(r"(?:19|20)\d{2}E?", str(r[1]).strip(), re.I)
               for r in rows):
        return []
    im = Image.open(path).convert("L")
    scale = min(1.0, 1000.0 / im.width)
    sm = im.resize((int(im.width * scale), int(im.height * scale))) if scale < 1 else im
    a = np.asarray(sm)
    h, w = a.shape
    # 年份一般在第二逻辑列；只扫左中部，避开右侧数字与注释。
    sub = a[:, int(0.17 * w):int(0.28 * w)]
    bands = _bands_1d((sub < 105).mean(axis=1) > 0.025, max(5, int(0.006 * h)))
    if len(bands) < n:
        return []
    hs = sorted(b - a + 1 for a, b in bands)
    med = hs[len(hs) // 2]
    solid = [(a, b) for a, b in bands if 0.88 * med <= b - a + 1 <= 1.6 * med]
    if len(solid) != n:
        return []
    out = []
    for a, b in solid:
        pad = max(2, int(0.15 * (b - a + 1)))
        out.append([0, max(0, int((a - pad) / scale)), im.width,
                    min(im.height, int((b + pad) / scale) + 1)])
    return out


def align_folded_labels(got, old):
    """整列读回的折行标签对齐到原物理行；只允许合并相邻行，且必须提高全列匹配分。"""
    if not isinstance(got, list) or any(isinstance(x, (list, dict)) for x in got):
        return None
    vals = [str(x).strip() for x in got]
    n = len(old)
    extra = len(vals) - n
    if extra < 0 or extra > 2:
        return None
    norm = lambda s: re.sub(r"\s+", "", str(s)).lower()
    # 有空标签锚点时，空行吸收前面的折行，直到下一行能作为下一个父标签的前缀。
    if any(not str(x).strip() for x in old) and len(vals) >= n:
        out, p, ok = [], 0, True
        for i, prev in enumerate(old):
            if str(prev).strip():
                if p >= len(vals):
                    return None
                out.append(vals[p])
                p += 1
            else:
                nxt = ""
                for q in range(i + 1, n):
                    if str(old[q]).strip():
                        nxt = norm(old[q])
                        break
                parts = []
                while p < len(vals):
                    if nxt and norm(vals[p]) and norm(vals[p]) in nxt:
                        break
                    parts.append(vals[p])
                    p += 1
                if not parts:
                    return None
                out.append(" ".join(parts))
        if p == len(vals) and len(out) == n:
            return out
    def score(seq):
        total = 0.0
        for new, prev in zip(seq, old):
            prev = str(prev).strip()
            if not prev:
                total += 1.0 if new else -2.0
            else:
                total += difflib.SequenceMatcher(None, re.sub(r"\s+", "", prev),
                                                 re.sub(r"\s+", "", new)).ratio()
        return total
    best = vals
    for _ in range(extra):
        cand = []
        for i in range(len(best) - 1):
            q = best[:i] + [(best[i] + " " + best[i + 1]).strip()] + best[i + 2:]
            cand.append(q)
        best = max(cand, key=score)
    return best if score(best) >= 0.72 * n else None


def normalize_row(got, old, width):
    """重读贴回守卫：列数不变、公司/年份两个锚点不变，否则整行丢弃。"""
    if not isinstance(got, list) or len(got) != width or any(isinstance(x, list) for x in got):
        return None
    vals = [str(x).strip() for x in got]
    # 公司名常在整组中央，逐行裁图时不可见：允许第一列为空并沿用旧锚点；年份必须对上。
    if not vals[0]:
        vals[0] = str(old[0])
    for c in (0, 1):
        a = re.sub(r"\s+", "", vals[c]).lower()
        b = re.sub(r"\s+", "", str(old[c])).lower()
        if not a or not (a in b or b in a):
            return None
    return vals
