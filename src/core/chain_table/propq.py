# -*- coding: utf-8 -*-
"""属性题：行数/列数/天数、是否含某类结构或字段。

只做能从当前表格对象稳定判断的属性；图像级属性（手写批注、二维码/图标）
先返回 None，交给后续第二通道，不用猜测硬答。
"""
import re

from .meta import n_cols

_TRUE = ("是", "有", "包含", "含")
_FALSE = ("否", "没有", "不包含", "不含")

_TOTAL = re.compile(r"(合计|总计|小计|grand\s*total|subtotal|total)", re.I)
_AUDIT = re.compile(r"(审核|复核|签字|签章|盖章|批准|制单|报关人员|海关批注)")
_MATERIAL = re.compile(r"(物料编码|物料号|料号|商品编号|物料编号)")
_SPEC = re.compile(r"(规格|型号)")
_QTY = re.compile(r"(数量|件数)")
_PRICE = re.compile(r"(价格|单价|金额|合价|总价)")
_TAX = re.compile(r"(税率|税额|增值税)")
_DATE = re.compile(r"(日期|时间|签订)")
_SEAL = re.compile(r"(签章|盖章|签字)")
_ORDER = re.compile(r"(订单号|订单编号|合同编号)")
_RETURN = re.compile(r"(退换|退货|7天|七天|无理由)")
_SPEC_AREA = re.compile(r"(Specifications?|规格区|规格参数)", re.I)
_FREE = re.compile(r"(自由调整|自由活动)")
_REVIEW = re.compile(r"(评审记录|评审|打分)")
_REPLAY = re.compile(r"(复盘)")
_DDR4 = re.compile(r"DDR4", re.I)
_RED = re.compile(r"(红色|红字|红框)")
_PERIOD = re.compile(r"(上午|中午|下午|晚上)")
_TIME = re.compile(r"\b\d{1,2}:\d{2}\b")
_DAY = re.compile(r"(?:Day|DAY|day)\s*([1-9][0-9]?)")
_ROADSHOW = re.compile(r"路演")
_MVP = re.compile(r"MVP", re.I)
_QR = re.compile(r"(二维码|QR\s*code|扫码)", re.I)


def _text(model):
    return " ".join(
        model.text(r, c) or ""
        for r in range(len(model.rows))
        for c in range(model.width)
    )


def _find(model, pat):
    for r in range(len(model.rows)):
        for c in range(model.width):
            t = model.text(r, c) or ""
            if t and pat.search(t):
                return {"r": r, "c": c, "raw": t}
    return None


def _yes(flag, trace=None):
    return {"value": "是" if flag else "否", "trace": [trace] if trace else [],
            "op": "property"}


def _row_count(model):
    n = len(model.rows)
    if model.he >= 0 and n:
        n -= 1
    return {"value": max(0, n), "trace": [], "op": "property"}


def _day_count(model):
    text = _text(model)
    days = {int(x) for x in _DAY.findall(text)}
    if not days:
        cn = re.findall(r"第([一二三四五六七八九十])天", text)
        mp = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
        days = {mp[x] for x in cn if x in mp}
    return {"value": len(days), "trace": [], "op": "property"}


def _multi_header(model):
    """多级表头：至少两层表头，且表内有真实数据行。

    表单（海关单、课程表）也会被 he 判成 2，但没有数值数据行；
    这类按“否”处理，避免把表单当多级表头。
    """
    if model.he < 1:
        return _yes(False)
    data_rows = range(model.he + 1, len(model.rows))
    numeric = 0
    for r in data_rows:
        for c in range(model.width):
            t = model.text(r, c) or ""
            if t and re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?%?", t.strip()):
                numeric += 1
    if numeric < 2:
        return _yes(False)
    return _yes(True)


def _has_detail(model):
    data = max(0, len(model.rows) - max(0, model.he + 1))
    return _yes(data >= 2)


def solve_property(item, model):
    q = item.get("question") or ""
    m = re.search(r"[“\"]([^”\"]+)[”\"]", q)
    field = (m.group(1) if m else "").strip()
    text = _text(model)

    if field in ("行数",):
        return _row_count(model)
    if field in ("列数",):
        return {"value": n_cols(model).get("value"), "trace": [], "op": "property"}
    if field in ("天数",):
        return _day_count(model)
    if "多级表头" in field:
        return _multi_header(model)
    if "手写批注" in field:
        return {"value": None, "trace": [], "op": "property"}
    if "二维码" in field or "图标" in field:
        tr = _find(model, _QR)
        if tr:
            return _yes(True, tr)
        return {"value": None, "trace": [], "op": "property"}
    if "红色配置文字" in field:
        tr = _find(model, _RED)
        return _yes(bool(tr), tr)
    if "税率" in field or "税" in field:
        tr = _find(model, _TAX)
        return _yes(bool(tr), tr)
    if "日期" in field:
        tr = _find(model, _DATE)
        return _yes(bool(tr), tr)
    if "签章" in field or "盖章" in field:
        tr = _find(model, _SEAL)
        return _yes(bool(tr), tr)
    if "单价" in field:
        tr = _find(model, _PRICE)
        return _yes(bool(tr), tr)
    if "金额" in field:
        tr = _find(model, _PRICE)
        return _yes(bool(tr), tr)
    if "订单号" in field or "订单编号" in field:
        tr = _find(model, _ORDER)
        return _yes(bool(tr), tr)
    if "多行明细" in field or "多行" in field:
        return _has_detail(model)
    if "退换" in field:
        tr = _find(model, _RETURN)
        return _yes(bool(tr), tr)
    if "Specifications" in field or "规格区" in field:
        tr = _find(model, _SPEC_AREA)
        return _yes(bool(tr), tr)
    if "自由调整" in field:
        tr = _find(model, _FREE)
        return _yes(bool(tr), tr)
    if "评审记录" in field:
        tr = _find(model, _REVIEW)
        return _yes(bool(tr), tr)
    if "复盘" in field:
        tr = _find(model, _REPLAY)
        return _yes(bool(tr), tr)
    if "明细行" in field:
        return _has_detail(model)
    if "合计区" in field:
        tr = _find(model, _TOTAL)
        return _yes(bool(tr), tr)
    if "审核" in field or "签字" in field:
        tr = _find(model, _AUDIT)
        return _yes(bool(tr), tr)
    if "物料编码" in field:
        tr = _find(model, _MATERIAL)
        return _yes(bool(tr), tr)
    if "规格型号" in field:
        tr = _find(model, _SPEC)
        return _yes(bool(tr), tr)
    if "数量列" in field:
        tr = _find(model, _QTY)
        return _yes(bool(tr), tr)
    if "价格列" in field:
        tr = _find(model, _PRICE)
        return _yes(bool(tr), tr)
    if "DDR4" in field.upper():
        tr = _find(model, _DDR4)
        return _yes(bool(tr), tr)
    if "上午" in field or "下午" in field or "晚上" in field:
        tr = _find(model, _PERIOD)
        if tr:
            return _yes(True, tr)
        times = set(_TIME.findall(text))
        return _yes(len(times) >= 4)
    if "项目路演" in field:
        tr = _find(model, _ROADSHOW)
        return _yes(bool(tr), tr)
    if "MVP" in field.upper():
        tr = _find(model, _MVP)
        return _yes(bool(tr), tr)
    if "横向拍摄" in field:
        try:
            from PIL import Image
            from .state import resolve_path
            p = resolve_path(item.get("file") or "")
            w, h = Image.open(p).size
            return _yes(w > h * 1.2)
        except Exception:
            return {"value": None, "trace": [], "op": "property"}
    return {"value": None, "trace": [], "op": "property"}
