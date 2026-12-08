# -*- coding: utf-8 -*-
"""R 段：用文字层（colrole）给表定列名。

只做一件事——**在不该动的地方一定不动**。启用条件三条同时满足：
  1. 旧路自相矛盾：columns 个数 ≠ 行宽，或有效列名少于列数（有空格名）；
  2. colrole 读出的列数与旧的行宽/列数一致（说明是同一张表，不是隔壁表）；
  3. colrole 的行数与旧行数差 ≤ 1，且**每一列都有名字**（宁可不补，不补半张）。
满足才用 colrole 的列名整组替换。数值、行标签一律不动。
"""


def _eff(names):
    n = 0
    for x in names:
        s = str(x).strip().strip("/|.-_ ")
        if s:
            n += 1
    return n


def _old_names(sec):
    out = []
    for c in sec.get("columns") or []:
        p = c.get("path") or [] if isinstance(c, dict) else []
        out.append(p[-1] if p else "")
    return out


def fit(sec, cands, used=None):
    """返回 {"columns": [...], "why": "..."} 或 None。"""
    used = used if used is not None else set()
    rows = sec.get("rows") or []
    if not rows:
        return None
    nr = len(rows)
    nw = max(len(r) for r in rows)
    cols = sec.get("columns") or []
    ncol = len(cols)
    old = _old_names(sec)
    old_eff = _eff(old)
    if ncol == nw and old_eff == nw:
        return None                      # 旧路本来就完整，不碰
    best = None
    for k, c in enumerate(cands):
        if k in used:
            continue
        nk = len(c.get("cols") or [])
        if nk not in (nw, ncol):
            continue
        if abs(int(c.get("rows") or 0) - nr) > 1:
            continue
        names = [str(x).strip() for x in (c.get("names") or [])]
        if len(names) != nk or _eff(names) != nk:
            continue                     # 有一个名字空，就不算读全
        gain = _eff(names) - old_eff
        if gain <= 0:
            continue
        if best is None or gain > best[0]:
            best = (gain, k, names)
    if not best:
        return None
    gain, k, names = best
    used.add(k)
    return {
        "columns": [{"path": [nm], "width": 1} for nm in names],
        "why": "旧列%d名%d → 文字层列%d名%d" % (ncol, old_eff, len(names), len(names)),
        "from": k,
    }
