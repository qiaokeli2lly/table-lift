# -*- coding: utf-8 -*-
"""文件名映射：题目里写 58.pdf，磁盘上是 058.pdf。
匹配只看编号+扩展名，不用文件名猜答案（合规：仅用于关联文件，不参与答题）。
"""
import os
import re


def _key(name):
    stem, ext = os.path.splitext(os.path.basename(name))
    m = re.search(r"(\d+)", stem)
    num = int(m.group(1)) if m else None
    return num, ext.lower().lstrip(".")


def build_map(refs, files_dir):
    """refs: 题面里出现的文件名集合。返回 {ref: 磁盘文件名 or None}"""
    disk = os.listdir(files_dir)
    index = {}
    for f in disk:
        num, ext = _key(f)
        if num is not None:
            index.setdefault((num, ext), []).append(f)
        index.setdefault(("raw", f.lower()), []).append(f)

    result, problems = {}, {}
    for ref in sorted(refs):
        num, ext = _key(ref)
        hit = index.get((num, ext))
        if not hit:
            # 换扩展名再试（webp/jpg 互换等）
            for (n, e), fs in index.items():
                if n == num and n != "raw":
                    hit = fs
                    break
        if hit:
            result[ref] = hit[0]
            if hit[0] != ref:
                problems[ref] = {"mapped_to": hit[0], "kind": "renamed"}
        else:
            result[ref] = None
            problems[ref] = {"mapped_to": None, "kind": "missing"}

    unused = []
    used = set(result.values())
    for f in disk:
        if f not in used:
            unused.append(f)
    return result, problems, sorted(unused)
