# -*- coding: utf-8 -*-
"""表头与列对齐：论文类表格的通用硬伤，全部用代码判定，不靠提示词。

三类问题（这批 058~062 全是这三类）：
  1) 表头少了最左的标签列（Benchmark / Category / Subcategory / Difficulty / Version），
     数据行是 9 列，columns 只声明 7~8 个；
  2) 中间凭空多出一个整列空白的“幽灵列”，把 3+3 摆成 3+1+3；
  3) 表头是两层（Instruction Following / DS Gem Tie …），拍平后叶子数对不上。
"""
import re
from collections import Counter


def dominant_width(sec):
    """众数行宽 = 这张表真实的列数（个别行多一格属噪声）。"""
    rows = sec.get("rows") or []
    if not rows:
        return 0
    return Counter(len(r) for r in rows).most_common(1)[0][0]


def width_of(sec):
    rows = sec.get("rows") or []
    return max((len(r) for r in rows), default=0)


def empty_cols(sec):
    """整列全空、且左右两侧都有内容的列 → 幽灵列。"""
    rows = [r for r in (sec.get("rows") or []) if any(str(x).strip() for x in r)]
    w = width_of(sec)
    if w < 3 or len(rows) < 3:
        return []
    out = []
    for c in range(1, w - 1):
        if any(str(r[c]).strip() for r in rows if c < len(r)):
            continue
        left = any(str(r[c - 1]).strip() for r in rows if c - 1 < len(r))
        right = any(str(r[c + 1]).strip() for r in rows if c + 1 < len(r))
        if left and right:
            out.append(c)
    return out


def drop_columns(sec, cols):
    """删幽灵列；只删被判定为全空的那几列，动完必须每行等宽。"""
    if not cols:
        return False
    rows = sec.get("rows") or []
    keep = [c for c in range(width_of(sec)) if c not in cols]
    new_rows = []
    for r in rows:
        if len(r) != len(keep) + len(cols):
            return False
        new_rows.append([r[c] for c in keep])
    sec["rows"] = new_rows
    return True


def leaf_count(cols):
    return len(cols or [])


def header_paths(sec):
    out = []
    for c in sec.get("columns") or []:
        if isinstance(c, dict):
            out.append([str(x) for x in (c.get("path") or [])])
        elif isinstance(c, (list, tuple)):
            out.append([str(x) for x in c])
        else:
            out.append([str(c)])
    return out


def is_two_level(sec):
    ps = header_paths(sec)
    return bool(ps) and sum(1 for p in ps if len(p) >= 2) >= max(2, len(ps) // 2)


def missing_left(sec):
    """表头叶子数比数据行少几列（这些列在左侧）。"""
    return max(0, width_of(sec) - leaf_count(sec.get("columns")))


def set_left_header(sec, name, k=1):
    """把读出来的最左列名补进表头；name 可以是列表（一次补多列）。"""
    names = name if isinstance(name, (list, tuple)) else ([name] if name else [])
    cols = sec.get("columns") or []
    add = [{"path": [str(n)]} for n in names]
    while len(add) < k:
        add.append({"path": [""]})
    if not add:
        return False
    sec["columns"] = add[:k] + cols
    return True


def subtotal_rows(sec):
    """小计/合计行：行首或某格命中 Subtotal/Total/小计/总计。"""
    pat = re.compile(r"^(sub\s*total|total|小计|合计|总计)\b|(\(小计\)|\(总计\)|\(合计\))", re.I)
    out = []
    for i, r in enumerate(sec.get("rows") or []):
        if any(pat.search(str(x).strip()) for x in r if str(x).strip()):
            out.append(i)
    return out


def mark_roles(sec):
    idx = set(subtotal_rows(sec))
    for i, r in enumerate(sec.get("rows") or []):
        r_role = "subtotal" if i in idx else "data"
        sec.setdefault("row_roles", []).append(r_role)
    return True



def has_group(sec):
    cols = sec.get("columns") or []
    return bool(cols) and str((cols[0].get("path") or [""])[0]).startswith("Group")


def ensure_columns(sec, want=None):
    """列清单补齐到真实宽度：PDF 缺的列都在最左，所以左侧补空名。"""
    rows = sec.get("rows") or []
    if not rows:
        return False
    # 用“众数宽度”定真实列数：个别行多带一格的噪声不至于把整表撑宽
    if not want:
        cnt = Counter(len(r) for r in rows)
        want = cnt.most_common(1)[0][0]
    cols = list(sec.get("columns") or [])
    if len(cols) == want:
        return False
    if len(cols) < want:
        pad = [{"path": [], "width": 1} for _ in range(want - len(cols))]
        lead = has_group(sec)
        cols = (cols[:1] + pad + cols[1:]) if lead else (pad + cols)
    else:
        cols = cols[-want:]
    sec["columns"] = cols
    return True


_NUM = re.compile(r"^[-+]?\d[\d,.]*%?$")


def group_prefix(sec):
    """行里夹着"分组名"（同一组的多行都带同一个名字）时，把它抽成独立一列。

    判据（按人读）：宽行（比其他行多一格）且首格是**非空、非数字**的短标签；
    这样的名字去重后不超过 8 种；否则不认。
    """
    rows = sec.get("rows") or []
    if len(rows) < 4:
        return False
    lens = set(len(r) for r in rows)
    w = max(lens)
    if lens != {w - 1, w}:
        return False

    def is_label(v):
        if not isinstance(v, str) or not v.strip():
            return False
        return not _NUM.match(v.strip())

    group_rows = [i for i, r in enumerate(rows) if len(r) == w and is_label(r[0])]
    if len(group_rows) < 2 or len(group_rows) >= len(rows):
        return False
    labels = {rows[i][0].strip() for i in group_rows}
    if len(labels) > 8:
        return False

    out, cur = [], ""
    for i, r in enumerate(rows):
        if i in set(group_rows):
            cur, body = r[0], r[1:]
        elif len(r) == w:
            body = r[1:]          # 多一格但首格为空：丢掉那格空壳，沿用当前分组
        else:
            body = r
        out.append([cur] + list(body))
    sec["rows"] = out
    sec["columns"] = [{"path": ["Group (分组)"], "width": 1}] + list(sec.get("columns") or [])
    return True


def empty_names(sec):
    """列清单里从左边数连续空名的个数（缺几列名就看这个，而不是列数与宽度的差）。"""
    return sum(1 for c in (sec.get("columns") or []) if not (c.get("path") or []))


def _key(x):
    return re.sub(r"[\s\u00aa\u00b2\u00b3\u207b\u1d47\u1d48]", "", str(x)).lower()


def fill_head_names(sec, cells):
    """用锚点表头（cells）给列清单补名：去重 → 差集前置 → 对齐行宽。返回补了几列。"""
    if not cells:
        return 0
    rows = sec.get("rows") or []
    if not rows:
        return 0
    width = max(len(r) for r in rows)
    cols = list(sec.get("columns") or [])
    names = [c.get("path") or [] for c in cols]
    filled = 0

    # 1) 去重：相邻同名的，只保留靠右那个（左边那个是名称错位的产物）
    i = 1
    while i < len(names):
        if names[i] and names[i - 1] and _key(names[i][0]) == _key(names[i - 1][0]):
            names.pop(i - 1)
            filled += 1
        else:
            i += 1

    # 2) 先把左端的空名去掉（ensure_columns 补的空位），再用差集前置把真正的名字填进去
    while names and not names[0]:
        names.pop(0)
        filled += 1
    have = {_key(n[0]) for n in names if n}
    lead = []
    for c in cells:
        k = _key(c)
        if k and k not in have:
            lead.append([c])
            have.add(k)
    if lead:
        names = lead + names
        filled += len(lead)

    # 3) 对齐到行宽
    while len(names) < width:
        names.append([])
        filled += 1
    if len(names) > width:
        names = names[-width:]
        filled += 1

    sec["columns"] = [{"path": n, "width": 1} for n in names]
    return filled



def audit(sec):
    w = width_of(sec)
    return {"width": w, "cols": leaf_count(sec.get("columns")),
            "missing_left": missing_left(sec), "empty_cols": empty_cols(sec),
            "two_level": is_two_level(sec), "subtotals": subtotal_rows(sec)}
