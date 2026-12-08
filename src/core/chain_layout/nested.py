# -*- coding: utf-8 -*-
"""格内竖排子表：一格装不下、被读成一列竖着排的整张表。

081 的形态：外层 SCHOOL|BOARD|CLASSES 只有 2 行，
CLASSES 这一格里其实嵌着 CLASS|STRENGTH|SPORTS × 2 行，
模型把它读成了"第 3 列从上到下 9 个值"，前两列全空。

人读时靠三条判定：
  1. 有一段连续 ≥4 行，只有某一列有字、其余列全空；
  2. 这段前面的几格是**短词**（≤16 字、不含数字），像表头；
  3. 剩余格数能被"表头个数"整除（n 个表头 + m×n 个值）。
第三条是关键：9 格只能是 3 表头 + 2 行 ×3 列，不可能是 4 或 5。
"""
import re


def _txt(v):
    return str(v).strip() if v is not None else ""


def _short_head(v):
    s = _txt(v)
    return bool(s) and len(s) <= 16 and not re.search(r"\d", s)


def _runs(rows, k):
    """第 k 列有字、其余列全空的连续行区间。"""
    out, s = [], None
    for i, r in enumerate(rows):
        only = bool(_txt(r[k]) if k < len(r) else "") and \
            all(not _txt(x) for j, x in enumerate(r) if j != k)
        if only and s is None:
            s = i
        elif not only and s is not None:
            out.append((s, i - 1))
            s = None
    if s is not None:
        out.append((s, len(rows) - 1))
    return out


def find(sec, min_rows=4, max_head=5):
    rows = sec.get("rows") or []
    if len(rows) < min_rows + 1:
        return None
    w = max(len(r) for r in rows)
    for k in range(1, w):
        for a, b in _runs(rows, k):
            blk = [_txt(r[k]) for r in rows[a:b + 1]]
            n = len(blk)
            if n < min_rows:
                continue
            for h in range(2, max_head + 1):
                if h >= n or (n - h) % h:
                    continue
                if not all(_short_head(x) for x in blk[:h]):
                    continue
                body = blk[h:]
                if any(not x for x in body):
                    continue
                return {"col": k, "start": a, "end": b, "head": blk[:h],
                        "body": body, "nrow": len(body) // h}
    return None


def split(sec):
    """把子表切出来。返回 (子 section 或 None)。主表由调用方按 start/end 删行。"""
    f = find(sec)
    if not f:
        return None, None
    h = len(f["head"])
    body = f["body"]
    cap = ""
    cols = sec.get("columns") or []
    if f["col"] < len(cols):
        p = cols[f["col"]].get("path") or []
        cap = str(p[0]).strip() if p else ""      # 格的表头 = 路径最外层（CLASSES），不是叶子
    sub = {
        "type": "matrix",
        "caption": cap,
        "columns": [{"path": [x], "width": 1} for x in f["head"]],
        "rows": [body[i:i + h] for i in range(0, len(body), h)],
        "_nested_of": sec.get("caption"),
    }
    return sub, f
