# -*- coding: utf-8 -*-
"""选表：表名提示 + 问句字段落地，两张表都像时只做“明显更好”的替换。

scope 原来只看 hint/table_name；题面里写“应收账款表”“固定资产情况表”
时 hint 常为空，只能退回面积主表。这里把题面表名抽出来，并用 link 的
行列落地分数在候选表之间比较，避免一页多表时全押主表。
"""
import re

from .link import link
from .model import TableModel
from .pdf import pick_by_hint, pick_main, _table_text

_VERB = re.compile(r"^(?:请|从|在|对|把|将|恢复|还原|给出|提取|查找|查|看|根据)+")
_SKIP_NAME = ("该", "这张", "这个", "第一", "第二", "第三", "每", "图",
              "下", "上", "附", "如下", "此", "主", "本")


def table_name(question):
    """题面里明确写的表名，返回去掉“表/情况表/明细表”后的核心名。

    只认“X表，/X表中/X表的”这种带句法边界的写法，避免把“表格”
    “第一个表”“这张表”当成表名。
    """
    q = question or ""
    for m in re.finditer(r"([\u4e00-\u9fffA-Za-z·]{2,20}表)(?=[，,。；;中里内的]|$)", q):
        name = m.group(1)
        if name.startswith(_SKIP_NAME):
            continue
        core = re.sub(r"(情况|明细|一览)?表$", "", name).strip()
        core = _VERB.sub("", core).strip()
        if len(core) >= 2:
            return core
    return ""


_MODELS = {}


def _model(g):
    key = id(g)
    if key not in _MODELS:
        _MODELS[key] = TableModel(g)
    return _MODELS[key]


def _score(item, g, core):
    m = _model(g)
    lx = link(item.get("question") or "", m)
    rows = lx.get("rows") or []
    cols = lx.get("columns") or []
    cells = lx.get("cells") or []
    bonus = sum(len(str(r.get("label") or r.get("text") or "")) for r in rows) / 10.0
    s = len(rows) + len(cols) + len(cells) \
        - 0.5 * len(lx.get("ungrounded") or []) + bonus
    if core:
        if core in (g.caption or ""):
            s += 8.0
        elif core in _table_text(g, cap=3000):
            s += 3.0
    return s


def select_table(item, grids):
    """有 hint 先按 hint，再用问句字段在候选表里做一次“明显更好”的替换。"""
    if not grids:
        return None
    if len(grids) == 1:
        return grids[0]
    hint = (item.get("hint") or item.get("table_name") or "").strip()
    base = pick_by_hint(grids, hint, item.get("question") or "") if hint else pick_main(grids)
    if base is None:
        base = pick_main(grids)
    if not base or (item.get("family") or "") in ("meta",):
        return base
    core = table_name(item.get("question") or "")
    base_s = _score(item, base, core)
    best, best_s = base, base_s
    for g in grids:
        if g is base:
            continue
        s = _score(item, g, core)
        if s > best_s:
            best, best_s = g, s
    # 只有明显更好才换：同分/微差保留 hint 或面积主表。
    return best if best_s >= base_s + 0.4 else base
