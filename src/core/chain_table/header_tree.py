# -*- coding: utf-8 -*-
"""表头树：按“合并单元格”建节点，文字只是往格里填名字。

依据：
- ST-Raptor（arXiv:2508.18190）：跨行/跨列的合并单元格即表头，其下方/右侧为子表；
- OHD（arXiv:2602.01969）：父子成立需 span_col(子) ⊆ span_col(父) 且 父行严格在子行之上；
- TUTA（arXiv:2010.12537）/ TRH2TQA（WACV2025）：colspan 来自结构（合并格矩形），不来自文字位置。

不变量（任一不满足即 degraded，退回字符串拼接）：
1) 叶子数 == 列数；2) 每个词恰好归属一个格；3) 顶层 span 之和 == 列数。
"""
import re

_NUMTOK = re.compile(r"^[-−—(）\d,，]+(\.\d+)?[)）]?%?$")


def _covers(cell, col_x):
    """格覆盖了哪几列：列中心落在格内即算。"""
    return [i for i, (a, b) in enumerate(col_x) if cell[0] - 1 <= (a + b) / 2 <= cell[2] + 1]


def _snap(cells, col_x, ratio=0.35):
    """把表头格的左右边界吸到最近的数据列边界（pdfplumber snap_tolerance）。

    表头区的线框常比表体粗，边界会落在列中间；容差取列宽中位数的比例，
    不写死像素，任何列宽的表都适用。
    """
    bs = [col_x[0][0]] + [b for _, b in col_x]
    widths = sorted(b - a for a, b in col_x)
    tol = ratio * widths[len(widths) // 2]
    out = []
    for x0, y0, x1, y1 in cells:
        n0 = min(bs, key=lambda b: abs(b - x0))
        n1 = min(bs, key=lambda b: abs(b - x1))
        if abs(n0 - x0) <= tol:
            x0 = n0
        if abs(n1 - x1) <= tol:
            x1 = n1
        if x1 - x0 > 0.5:
            out.append((x0, y0, x1, y1))
    return out


def build(cells, words, col_x):
    """cells: 表头区合并格矩形 [(x0,y0,x1,y1)]；words: 表头带词；col_x: 数据列区间。"""
    if not col_x:
        return {"rows": 0, "leaves": [], "cols": {}, "status": "empty"}
    cells = _snap(cells, col_x)
    nodes = []
    used = set()
    for c in cells:
        hit = _covers(c, col_x)
        if not hit:
            continue                      # 不覆盖任何数据列 → 行块标签/无关文字，不进列路径
        got = [(i, w) for i, w in enumerate(words)
               if c[0] - 1 <= (w[0] + w[2]) / 2 <= c[2] + 1
               and c[1] - 1 <= (w[1] + w[3]) / 2 <= c[3] + 1]
        nodes.append({"text": " ".join(w[4] for _, w in sorted(got, key=lambda x: x[1][0])),
                      "x0": c[0], "y0": c[1], "x1": c[2], "y1": c[3], "words": [w for _, w in sorted(got, key=lambda x: x[1][0])],
                      "cols": hit, "span": len(hit), "parent": None, "children": []})
        used |= {i for i, _ in got}
    if not nodes:
        return {"rows": 0, "leaves": [], "cols": {}, "status": "empty"}

    # OHD 判据：父 span 包含子 span，且父行严格在子行之上；取“最小的合格父”
    for j in sorted(range(len(nodes)), key=lambda i: -nodes[i]["span"]):
        cands = [i for i in range(len(nodes))
                 if i != j and nodes[i]["text"].strip()
                 and set(nodes[j]["cols"]) <= set(nodes[i]["cols"])
                 and nodes[i]["y1"] <= nodes[j]["y0"] + 1]
        if cands:
            p = min(cands, key=lambda i: nodes[i]["span"])
            nodes[j]["parent"] = p
            nodes[p]["children"].append(j)

    # 父格右边界被线框截短时，把紧邻的孤儿叶补回最近的父（只按相邻性，不加新列）
    for j in range(len(nodes)):
        if nodes[j]["parent"] is not None or nodes[j]["children"]:
            continue
        best, bgap = None, None
        for i in range(len(nodes)):
            if i == j or not nodes[i]["children"] or nodes[i]["y1"] > nodes[j]["y0"] + 1:
                continue
            cj, ci = set(nodes[j]["cols"]), set(nodes[i]["cols"])
            # 只补“右侧被截短”：孤儿必须紧贴父的右端，左侧孤儿不算
            if cj & ci or min(cj) == max(ci) + 1:
                gap = abs(min(cj) - min(ci))
                if best is None or gap < bgap:
                    best, bgap = i, gap
        if best is not None:
            nodes[j]["parent"] = best
            nodes[best]["children"].append(j)
            nodes[best]["cols"] = sorted(set(nodes[best]["cols"]) | set(nodes[j]["cols"]))
            nodes[best]["span"] = len(nodes[best]["cols"])

    leaves = [i for i in range(len(nodes)) if not nodes[i]["children"]]
    tops = [i for i in range(len(nodes)) if nodes[i]["parent"] is None]
    status = "ok"
    if sum(nodes[i]["span"] for i in leaves) != len(col_x):
        status = "degraded"
    if sum(nodes[i]["span"] for i in tops) != len(col_x):
        status = "degraded"
    if len(used) != len([w for w in words if not _NUMTOK.match(w[4])]):
        status = "degraded"

    def path(i):
        p, out = nodes[i]["parent"], []
        while p is not None:
            out.append(nodes[p]["text"])
            p = nodes[p]["parent"]
        return "/".join(list(reversed(out)) + [nodes[i]["text"]])

    cols = {}
    for i in leaves:
        node = nodes[i]
        if not node["text"].strip():
            continue                      # 空格子不生产列名，交给兄弟格
        if node["span"] == 1:
            cols[node["cols"][0]] = path(i)
            continue
        # 格内被并掉的细列：按词中心一列一个词，列名不跨列
        for w in node["words"]:
            xc = (w[0] + w[2]) / 2
            for ci in node["cols"]:
                a, b = col_x[ci]
                if a - 2 <= xc <= b + 2:
                    cols[ci] = (path(node["parent"]) + "/" + w[4]) if node["parent"] is not None else w[4]
                    break
        for ci in node["cols"]:
            cols.setdefault(ci, path(i))
    return {"rows": 1 + max((_depth(nodes, i) for i in leaves), default=0),
            "leaves": [nodes[i] for i in leaves], "cols": cols,
            "nodes": nodes, "status": status}


def _depth(nodes, i):
    d, p = 0, nodes[i]["parent"]
    while p is not None:
        d, p = d + 1, nodes[p]["parent"]
    return d
