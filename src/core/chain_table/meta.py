# -*- coding: utf-8 -*-
"""meta 类题型：表标题 / 语言 / 列数 / 最左最右表头。

这类题不问数值，只问“表长什么样”，但占 908 里的 201 道。
全部用规则从表模型里读，不调用模型，也不猜。
"""
import re

from .flat import parse_num

_CJK = re.compile(r"[\u4e00-\u9fff]")
_LAT = re.compile(r"[A-Za-z]")


def _cells(model, r):
    return [model.text(r, c) for c in range(model.width)]


def _banner_row(model):
    """整行合并成一句话的横幅行（通常是表标题）。"""
    for r in range(len(model.rows) - 1):
        uniq = [t for t in dict.fromkeys(_cells(model, r)) if t]
        if len(uniq) == 1 and 2 <= len(uniq[0]) <= 60:
            return r, uniq[0]
    return None, ""


_UNIT_TITLE = re.compile(r"[$¥€£%]|'000|千元|万元|亿元|百万元")


def _auto_caption(model):
    """表内标题与列名互证：auto_caption 必须出现在列路径里。

    只在当前标题像单位/金额（如 "$'000"）或短字段名（如 "联系方式"）时
    才用互证标题覆盖；完整产品名/章节名不覆盖，避免把 015 的
    "Component & Specification" 当成主标题。
    """
    base = (model.caption or "").strip()
    if not base:
        r, t = _banner_row(model)
        base = t if r is not None else ""
        if not base:
            for rr in range(min(3, len(model.rows))):
                for cc in range(model.width):
                    v = model.text(rr, cc)
                    if v and parse_num(v) is None:
                        base = v
                        break
                if base:
                    break
    ac = (model.grid.auto_caption() or "").strip()
    if not ac or ac == base or re.search(r"[:：]\s*$", ac):
        return ""
    norm = lambda s: re.sub(r"\s+", " ", str(s or "")).strip().lower()
    cols = norm(" ".join(str(v) for v in (model.cols or {}).values()))
    if not norm(ac) or norm(ac) not in cols:
        return ""
    if _UNIT_TITLE.search(str(base or "")) or (base and len(str(base).strip()) <= 6):
        return ac
    return ""


def _flat_header_text(value):
    """表头文字里的 OCR 换行按一个空格处理；保留单行原样。"""
    if value is None:
        return None
    return re.sub(r"\s*\n\s*", " ", str(value)).strip()


def _region_title_candidate(model):
    """主区域自己的标题，而不是整页第一行。

    只采用四类可验证信号：
    - 区域首行是 "1.1 / 2.3" 形式的章节编号；
    - 主区域上方是同一句、且大写字母占多数的分节横幅；
    - 表内有 "Item Name / 名称" 键值；
    - 首行为空首列 + 多列短模型名（无年份）。
    """
    try:
        from . import regions
        reg = regions.profile(model.grid).get("region") or {}
        r0 = int(reg.get("r0") or 0)
    except Exception:
        return ""
    if 0 <= r0 < len(model.rows):
        t = _flat_header_text(model.text(r0, 0))
        if t and re.match(r"^\d+(?:\.\d+)+\s+\S", t) and len(t) > 6:
            return t
    if r0 > 0:
        vals = [_flat_header_text(model.text(r0 - 1, c)) for c in range(model.width)]
        vals = [v for v in vals if v]
        if vals and len(set(vals)) == 1 and len(vals[0]) > 6:
            letters = [c for c in vals[0] if c.isalpha()]
            upper = (sum(c.isupper() for c in letters) / len(letters)) if letters else 1.0
            if upper >= 0.6:
                return re.sub(r"^(?:ART\.?\s*\d+\.?\s*[-–—.]?\s*)", "",
                              vals[0], flags=re.I).strip()
    for r in range(min(4, len(model.rows))):
        for c in range(model.width - 1):
            key = _flat_header_text(model.text(r, c)).lower().strip(":：")
            if key in ("item name", "item", "名称", "项目名称"):
                val = _flat_header_text(model.text(r, c + 1))
                if val:
                    return val
    if not (model.caption or "").strip():
        vals = [_flat_header_text(model.text(0, c)) for c in range(model.width)]
        vals = [v for v in vals if v]
        if (len(vals) >= 3 and not _flat_header_text(model.text(0, 0))
                and all(len(v) <= 30 and parse_num(v) is None
                        and not re.search(r"\b(?:19|20)\d{2}\b", v)
                        for v in vals)):
            return vals[0]
    return ""


def title(model):
    cap = (model.caption or "").strip()
    if cap:
        return {"value": cap, "trace": []}
    reg = _region_title_candidate(model)
    if reg:
        return {"value": reg, "trace": []}
    ac = _auto_caption(model)
    if ac:
        return {"value": ac, "trace": []}
    r, t = _banner_row(model)
    if r is not None:
        return {"value": t, "trace": [{"r": r, "c": 0, "raw": t}]}
    # 次选：表格上方第一行非空文本（若无表格结构，就是首行）
    for r in range(min(3, len(model.rows))):
        for c in range(model.width):
            t = model.text(r, c)
            if t and parse_num(t) is None:
                return {"value": t, "trace": [{"r": r, "c": c, "raw": t}]}
    return {"value": None, "trace": []}


def language(model):
    cjk = lat = 0
    sample = []
    for r in range(len(model.rows)):
        for c in range(model.width):
            t = model.text(r, c) or ""
            cjk += len(_CJK.findall(t))
            lat += len(_LAT.findall(t))
            if t.strip():
                sample.append(t.strip())
    total = cjk + lat
    if total == 0:
        return {"value": None, "trace": []}
    ratio = cjk / total
    # 纯中文/中文为主：短英文标签、品牌名、型号不算“双语”
    # 中英双语：中文和成段英文都达到规模，且中文占比不在两端
    if cjk == 0:
        v = _latin_language(" ".join(sample))
    elif lat < 200:
        v = "中文"
    elif cjk >= 20 and lat >= 1000 and 0.15 <= ratio <= 0.60:
        v = "中英双语"
    else:
        v = "中文"
    return {"value": v, "trace": []}


_LANG_NAME = {
    "en": "English", "es": "Spanish", "lt": "Lithuanian", "no": "Norwegian",
    "sk": "Slovak", "pt": "Portuguese", "nl": "Dutch", "fr": "French",
    "de": "German", "it": "Italian", "da": "Danish", "sv": "Swedish",
    "fi": "Finnish", "pl": "Polish", "cs": "Czech", "tr": "Turkish",
    "id": "Indonesian", "vi": "Vietnamese",
}


def _latin_language(text):
    """拉丁字母表：用 langdetect 判语种；失败就退回 English。"""
    text = text[:2000]
    try:
        from langdetect import detect, DetectorFactory
        DetectorFactory.seed = 0
        code = detect(text)
    except Exception:
        code = "en"
    return _LANG_NAME.get(code, "")


def _region_col_count(model, current):
    """B1 区域层的低风险列数候选。

    只在以下条件同时满足时覆盖当前列数：
    - 模型没有左侧裁列；
    - 区域列数 >=2 且小于当前列数；
    - 第一个逻辑列从 col0 开始（否则可能是漏了空行号列）；
    - 区域置信度 >=0.5，或“双面板重复”且面板列数 >=3。
    """
    if int(getattr(model, "c0", 0) or 0) != 0:
        return None
    try:
        from . import regions
        prof = regions.profile(model.grid)
    except Exception:
        return None
    region = prof.get("region") or {}
    n = int(prof.get("n_cols") or 0)
    if n < 2 or n >= current:
        return None
    cols = region.get("columns") or []
    if not cols or int(cols[0].get("c0", 0)) > 0:
        return None
    # 跨三列以上的长标题多半是块标题，不是可折叠的重复列（049 的商品名）。
    for col in cols:
        if int(col.get("c1", 0)) - int(col.get("c0", 0)) >= 2 \
                and len(str(col.get("header") or "")) > 20:
            return None
    reasons = region.get("reasons") or []
    conf = float(prof.get("confidence") or 0)
    if conf >= 0.5:
        return n
    if "repeated_panel" in reasons and n >= 3:
        return n
    # 低置信只接受“少一列”的无重复表头区域；这是表单页常见的
    # 末尾空白列/页脚列，而不是多级表头漏列。
    if n == current - 1:
        headers = [str(col.get("header") or "").strip().lower() for col in cols]
        if len(headers) == len(set(headers)):
            return n
    return None


def n_cols(model):
    """可见主表列数：至少有一个非空单元格的列。

    原始 grid 的列数会把“合并表头/页脚打印列”算进去；已有
    grid_sem.visible_columns 给出了两种可靠的可见列判据：
    - serial_first_col：首列 1,2,3… 连续编号的清单表；
    - footer_col_trimmed：末列整列都是打印日期/页码。
    只在模型没有左侧裁列时采用，避免和 TableModel 的 c0/width 叠加。
    之后再由 regions 的区域画像处理多表页/重复表头；置信度不足就退回原列数。
    """
    used = [c for c in range(model.width)
            if any((model.text(r, c) or "").strip()
                   for r in range(len(model.rows)))]
    if not used:
        return {"value": 0, "trace": []}
    try:
        from .grid_sem import visible_columns
        if int(getattr(model, "c0", 0) or 0) == 0:
            vc = visible_columns(model.grid)
            if vc.get("reason") in ("serial_first_col", "footer_col_trimmed"):
                n = int(vc.get("col_count") or 0)
                if 2 <= n < len(used):
                    return {"value": n, "trace": []}
    except Exception:
        pass
    n = _region_col_count(model, len(used))
    if n is not None:
        return {"value": n, "trace": []}
    return {"value": len(used), "trace": []}


def _region_header_row(model, base):
    """主区域在下半页时，区域表头行比整页首行可靠；只接受文字行。"""
    try:
        from . import regions
        reg = regions.profile(model.grid).get("region") or {}
        r0 = int(reg.get("r0") or 0)
        hs = int(reg.get("header_start") or r0)
        if r0 >= 1 and r0 > base and 0 <= hs < len(model.rows):
            row = [(model.text(hs, c) or "").strip() for c in range(model.width)]
            row = [t for t in row if t]
            nums = sum(1 for t in row if parse_num(t) is not None)
            if len(row) >= 2 and nums <= 1:
                return hs
    except Exception:
        pass
    return base


def _header_row(model):
    """表头行：有 header 就用；无表头（键值/表单）就找第一行“多字段短文本”。"""
    base = None
    if model.he >= 0:
        base = model.he
        vals = [t for t in _cells(model, model.he) if t]
        merged_cells = {id(model.occ.get((model.he, c)))
                        for c in range(model.width)
                        if model.occ.get((model.he, c)) is not None
                        and ((model.occ.get((model.he, c)).text or "").strip())}
        if len(vals) == 1 or len(merged_cells) == 1:
            try:
                from .grid_sem import visible_columns
                hr = visible_columns(model.grid).get("header_row")
                if hr is not None and hr != model.he and 0 <= hr < len(model.rows):
                    prev_cells = {id(model.occ.get((hr, c)))
                                  for c in range(model.width)
                                  if model.occ.get((hr, c)) is not None
                                  and ((model.occ.get((hr, c)).text or "").strip())}
                    if len(prev_cells) >= 2:
                        base = hr
            except Exception:
                pass
        # 多层表头：当前 he 落在数据行，而更上方是一排短列名（分类/一级/二级）。
        if base == model.he and model.he > 0:
            try:
                from .grid_sem import visible_columns
                hr = visible_columns(model.grid).get("header_row")
                if hr is not None and 0 <= hr < model.he:
                    texts = []
                    for c in range(model.width):
                        t = (model.text(hr, c) or "").strip()
                        if t and t not in texts:
                            texts.append(t)
                    if (len(texts) >= 2 and all(len(t) <= 6 for t in texts)
                            and not all(parse_num(t) is not None for t in texts)):
                        base = hr
            except Exception:
                pass
    else:
        for r in range(len(model.rows)):
            vals = [t for t in _cells(model, r) if t]
            if len(vals) >= 3 and max(len(t) for t in vals) <= 24:
                base = r
                break
        if base is None:
            base = 0
    return _region_header_row(model, base)


def _left_column_header(model):
    """最左表头 = 最左列里第一个“真正的列名格”。

    表单/规格表常在列上方压一条整行合并的区块横幅（013 的
    Component & Specification、011 的 课程基本信息），它不是列名；
    带冒号的 Item No: 是键值字段，也不是列名。跳过这两类后，
    013 回到 row0 的 Item No，015 回到 row2 的 No. Of Turns。
    """
    c = 0
    limit = min(len(model.rows), max(8, max(0, model.he) + 1))
    for r in range(limit):
        cell = model.occ.get((r, c + model.c0))
        if cell is None:
            continue
        t = (cell.text or "").strip()
        if not t or t in ("-", "—", "–", "/"):
            continue
        if cell.colspan > 1:
            # 预算表/项目表的 "Program 1.1: ..." 虽然横跨整行，但它是
            # 行标签而不是分区横幅；只接受这种带编号的项目/产出词。
            if re.match(r"^(?:Program|Outcome|Output|Sub-program)\b\s*\d", t, re.I):
                return {"value": t, "trace": [{"r": r, "c": c, "raw": t}]}
            continue
        if re.match(r"^(?:Program|Outcome|Output|Sub-program)\b\s*\d", t, re.I):
            return {"value": t, "trace": [{"r": r, "c": c, "raw": t}]}
        # OCR 有时没把整行横幅合并出来；该行除首格全空且文字较长，按横幅跳过。
        others = [model.text(r, cc).strip() for cc in range(1, model.width)
                  if (model.text(r, cc) or "").strip()]
        if not others and len(t) > 8:
            continue
        if t.endswith((":", "：")):
            continue
        if parse_num(t) is not None:
            continue
        return {"value": t, "trace": [{"r": r, "c": c, "raw": t}]}
    return {"value": None, "trace": []}


_NUM_HEADER = re.compile(
    r"^[≤≥<>]?\s*[\d.,/%]+\s*(人|个|台|件|套|元|万元|%|kg|g|mm|cm|m|小时|天|年)?$"
)
_SYMBOL_HEADER = re.compile(r"^[\s·•\-—–/\\|]+$")


def _raw_side_header(model, side, current):
    """当前侧表头是纯数值/符号时，退回原始 grid 的表头带取文字。

    真实列名一般不是 "701.84/40,198" 或 "·"；只有在当前值明显是
    数值/符号时才启用，避免普通文本表头被改坏。
    """
    text = str(current or "").strip()
    if not (_NUM_HEADER.match(text) or _SYMBOL_HEADER.match(text)):
        return current
    try:
        from .grid_sem import visible_columns
        vc = visible_columns(model.grid)
        cols = vc.get("columns") or list(range(model.grid.col_count))
        hr = vc.get("header_row") or 0
        texts = []
        for r in range(hr, min(model.grid.row_count, hr + 2)):
            for c in cols:
                t = (model.grid.text_at(model.grid.occupancy(), r, c) or "").strip()
                if t:
                    texts.append(t)
        seq = texts if side == "left" else list(reversed(texts))
        for t in seq:
            if not _NUM_HEADER.match(t) and not _SYMBOL_HEADER.match(t):
                return t
    except Exception:
        pass
    return current


def _serial_left_header(model):
    """首列去掉合并横幅后直接是 1 的序号列：列名就是 "1"。"""
    for r in range(len(model.rows)):
        cell = model.occ.get((r, model.c0))
        if cell is None or cell.colspan > 1:
            continue
        t = (cell.text or "").strip()
        if not t:
            continue
        v = parse_num(t)
        return "1" if v is not None and abs(v - 1) < 1e-9 else ""
    return ""


def _side_header(model, side):
    """最左/最右的表头或字段名：跳过纯数值格（值不是表头）。"""
    def finish(value, trace=None):
        value = _flat_header_text(value)
        # 日程表列头 "Day 6\n路演与成果" 的列名是 Day 6，说明文字不算列名。
        m = re.match(r"^(Day\s*\d+)\b", str(value or ""), re.I)
        if m:
            value = m.group(1)
        return {"value": value, "trace": trace or []}

    if side == "left":
        serial = _serial_left_header(model)
        if serial:
            return finish(serial)
        got = _left_column_header(model)
        if got.get("value") is not None:
            return finish(_raw_side_header(model, "left", got.get("value")),
                          got.get("trace"))
    r = _header_row(model)
    cells = [(c, t) for c, t in enumerate(_cells(model, r)) if t]
    if not cells and side == "right":
        cells = [(c, t) for c, t in enumerate(_cells(model, 0)) if t]
    seq = cells if side == "left" else list(reversed(cells))
    for c, t in seq:
        if parse_num(t) is None:
            return finish(_raw_side_header(model, side, t),
                          [{"r": r, "c": c, "raw": t}])
    if seq:
        c, t = seq[0]
        return finish(_raw_side_header(model, side, t),
                      [{"r": r, "c": c, "raw": t}])
    return finish(None)


def solve_meta(item, model):
    q = item.get("question") or ""
    if "标题" in q:
        got = title(model)
    elif "语言" in q:
        got = language(model)
    elif "列数" in q:
        got = n_cols(model)
    elif "最左" in q:
        got = _side_header(model, "left")
    elif "最右" in q:
        got = _side_header(model, "right")
    else:
        got = {"value": None, "trace": []}
    got["op"] = "meta"
    return got
