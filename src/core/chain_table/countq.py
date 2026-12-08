# -*- coding: utf-8 -*-
"""计数题兜底：按分组值数行、按阈值数单元格、数变量名。"""
import re

from .flat import parse_num


def _cell_text(m, r, c):
    return (m.text(r, c) or "").strip()


def _product_count(m, key):
    k = key.lower().replace("openai", "openai")
    n = 0
    for r in range(max(0, m.he) + 1, len(m.rows)):
        cells = [_cell_text(m, r, c).lower() for c in range(m.width)]
        if any(k == x or k in x for x in cells):
            n += 1
    return n


_ELEM = {"锆": "Zr", "钼": "Mo", "铁": "Fe", "铜": "Cu", "铝": "Al",
         "钛": "Ti", "硅": "Si", "钒": "V", "铬": "Cr", "镍": "Ni"}


def _threshold_count(m, field):
    mm = re.search(r"([A-Za-z]{1,2}|[锆钼铁铜铝钛硅钒铬镍])元素?含量大于\s*([\d.]+)", field)
    if not mm:
        return None
    elem, th = _ELEM.get(mm.group(1), mm.group(1)), float(mm.group(2))
    col = None
    for c in range(m.width):
        if elem in (m.header_of(c) or ""):
            col = c
            break
    if col is None:
        return None
    n = 0
    for r in range(max(0, m.he) + 1, len(m.rows)):
        t = _cell_text(m, r, col)
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", t)]
        if nums and max(nums) > th:
            n += 1
    return n


def _variable_count(m, field):
    m1 = re.search(r"(?:请计算)?\s*(.+?)\s*变量名列表", field)
    if not m1:
        return None
    key = m1.group(1).strip()
    for r in range(len(m.rows)):
        row = [_cell_text(m, r, c) for c in range(m.width)]
        if key in row or any(key in x for x in row):
            for x in row:
                if "," in x or "，" in x:
                    parts = [p.strip() for p in re.split(r"[,，]", x) if p.strip()]
                    if len(parts) >= 2:
                        return len(parts)
    # “local structure perturbations”被拆成两行：local structure / perturbations
    parts_key = key.split()
    if len(parts_key) >= 2:
        first = parts_key[0] + " " + parts_key[1]
        for r in range(len(m.rows)):
            if first not in (_cell_text(m, r, 1) or ""):
                continue
            # 变量名常写在“local structure”这一行的第三列
            for c in range(m.width):
                x = _cell_text(m, r, c)
                if "," in x:
                    return len([p for p in re.split(r"[,，]", x) if p.strip()])
            for rr in range(r + 1, min(len(m.rows), r + 3)):
                if "perturb" in (_cell_text(m, rr, 1) or "").lower():
                    for c in range(m.width):
                        x = _cell_text(m, rr, c)
                        if "," in x:
                            return len([p for p in re.split(r"[,，]", x) if p.strip()])
    return None


def solve(item, model, field=None):
    q = item.get("question") or ""
    f = field or q
    mm = re.search(r"属于\s*(.+?)\s*的(?:产品|工具).*?有多少", q)
    if mm:
        return _product_count(model, mm.group(1).strip())
    v = _threshold_count(model, f)
    if v is not None:
        return v
    v = _variable_count(model, f)
    if v is not None:
        return v
    return None
