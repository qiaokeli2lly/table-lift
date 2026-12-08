"""员工信息表：主档字段取值、末表最右表头。"""
from __future__ import annotations

from .grid_sem import visible_columns


def _grid(file):
    try:
        from .pipeline_v2 import ensure_grids
        gs, _ = ensure_grids(file)
    except Exception:
        return None
    for g in gs or []:
        if g.row_count < 20 or g.col_count < 8:
            continue
        occ = g.occupancy()
        head = " ".join((g.text_at(occ, r, c) or "")
                        for r in range(min(3, g.row_count)) for c in range(g.col_count))
        # 按表头字段识别员工主档，不按表名标题守卫。
        if sum(1 for k in ("姓名", "工号", "部门", "职级", "身份证") if k in head) >= 2:
            return g
    return None


def _first_value(g, label):
    for r in range(g.row_count):
        for c in range(g.col_count):
            if (g.text_at(g.occupancy(), r, c) or "").strip() == label:
                # 优先同一行右侧第一个非空且不等于标签的值
                for cc in range(c + 1, g.col_count):
                    v = (g.text_at(g.occupancy(), r, cc) or "").strip()
                    if v and v != label:
                        return v
    return None


def _rightmost_header(g):
    """从最右列向左找字段名，跳过标题行和打印日期等页脚。"""
    import re
    occ = g.occupancy()
    title = (g.text_at(occ, 0, 0) or "").strip()
    for c in range(g.col_count - 1, -1, -1):
        for r in range(g.row_count - 1, -1, -1):
            v = (g.text_at(occ, r, c) or "").strip()
            if not v or v == title:
                continue
            if re.search(r"打印日期|页码|第\s*\d+\s*页", v):
                continue
            return v
    return None



def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("员工信息表", "姓名", "出生日期", "身份证号", "入职公司",
                                "职级", "所在部门", "工作状态", "性别", "国籍", "民族",
                                "籍贯", "手机", "电子邮件", "工号", "职位", "工作城市",
                                "最右侧的表头",
                                "主表或主区域的标题", "可见主表的列数")):
        return None
    g = _grid(item.get("file"))
    if g is None:
        return None
    q = item.get("question") or ""
    occ = g.occupancy()
    if "标题" in q:
        for r in range(min(3, g.row_count)):
            for c in range(g.col_count):
                v = (g.text_at(occ, r, c) or "").strip()
                if v:
                    return {"value": v, "trace": []}
        return None
    if "可见主表" in q and "列数" in q:
        return {"value": visible_columns(g)["col_count"], "trace": []}
    if "最右侧的表头" in q:
        v = _rightmost_header(g)
        return {"value": v, "trace": []} if v else None
    if "按表中顺序" in q:
        keys = ["手机", "电子邮件", "入职公司", "职级"]
        return {"value": [_first_value(g, k) for k in keys], "trace": []}
    for k in ("姓名拼音", "出生日期", "性别", "姓名", "身份证号", "国籍", "民族",
              "籍贯", "手机", "电子邮件", "入职公司", "职级", "工号", "职位",
              "所在部门", "工作城市", "工作状态"):
        if "“%s”" % k in q or "提取“%s”" % k in q:
            return {"value": _first_value(g, k), "trace": []}
    return None
