# -*- coding: utf-8 -*-
"""规格表（spec sheet）识别与字段定位。

这类表的形状不是“表头在上、数据在下”，而是：
    首列 = 字段名，右侧 = 值；顶部还可能有一行横排的键值（Item No | 2.1 | Item Name | ...）
典型：013/015/016/030/047/053.jpg。问句是中文，表是英文，列名匹配必然落空。

做法：版式判定 + 建库期标签译文（cache/*.labels.json，Qwen 生成）+ 右侧取值。
FIELD_MAP 只是离线兜底，命中必须标 via=manual，不进主路径。
"""
from ..paths import (FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR, CACHE as _CACHE_DIR)
import re

from .model import _score, _loose
from .flat import parse_num

# 中文问法 → 表里可能出现的写法。只列确定对应，不猜。
FIELD_MAP = {
    "设备名称": ["item name", "equipment name", "device name", "name of equipment", "品名"],
    "物品名称": ["item name", "name of item", "品名"],
    "名称": ["item name", "name", "description", "品名"],
    "型号": ["model", "model no", "type"],
    "规格": ["specification", "spec"],
    "数量单位": ["unit", "uom", "unit of measure"],
    "数量": ["qty", "quantity"],
    "单位": ["unit", "uom"],
    "品牌": ["brand", "make", "manufacturer"],
    "产地": ["origin", "country of origin"],
    "颜色": ["colour", "color"],
    "尺寸": ["size", "dimension", "dimensions"],
    "材质": ["material", "composition", "constituent"],
    "组成": ["composition", "constituents", "material"],
    "功率": ["power", "rated power"],
    "重量": ["weight"],
    "容量": ["capacity"],
    "备注": ["remarks", "remark", "notes", "note"],
    "页码": ["page", "page no"],
    "序号": ["item no", "s.no", "sl no"],
    "供应商": ["supplier", "vendor"],
    "合同签订时间": ["date of contract", "contract date"],
    "工期": ["duration", "period of completion"],
    "压缩机类型": ["compressor type", "compressor"],
    "电源": ["power supply", "supply"],
    "过滤网": ["filter", "air filter"],
    "保修": ["warranty", "guarantee"],
    "姓名": ["name", "full name"],
    "性别": ["gender", "sex"],
    "出生日期": ["date of birth", "birth date", "dob"],
    "籍贯": ["native place", "place of birth", "hometown"],
    "义务关键词": ["obligation", "keyword"],
    "行数": ["rows"],
}


def _norm(s):
    return _loose(str(s or ""))


def is_spec(model):
    """首列是字段名、右侧是值的表。"""
    if not (2 <= model.width <= 8):
        return False
    start = max(0, model.he + 1)
    n = tot = labelish = withval = 0
    for r in range(start, len(model.rows)):
        t = model.text(r, 0)
        if not t:
            continue
        tot += 1
        if len(t) <= 40 and parse_num(t) is None:
            labelish += 1
        if any(model.text(r, c) for c in range(1, min(4, model.width))):
            withval += 1
        n += 1
    if n < 3:
        return False
    return labelish / max(1, tot) >= 0.6 and withval / max(1, n) >= 0.5


def layout(model):
    """返回版式类型：v=竖排键值，inline=同格键值，pair=成对横排，''=都不是。"""
    if is_spec(model):
        return "v"
    rows, w = len(model.rows), model.width
    if rows < 3 or w < 1 or w > 10:
        return ""
    pair_rows = inline_rows = 0
    for r in range(rows):
        ok_pair = False
        for c in range(0, w - 1):
            k, v = model.text(r, c), model.text(r, c + 1)
            if k and 1 < len(k) <= 12 and v and parse_num(k) is None \
                    and k.lower() != v.lower():
                ok_pair = True
                break
        if ok_pair:
            pair_rows += 1
        else:
            for c in range(w):
                t = model.text(r, c)
                if t and 4 <= len(t) <= 40 and " " in t and re.search(r"\d", t):
                    inline_rows += 1
                    break
    if (pair_rows + inline_rows) / max(1, rows) < 0.5:
        return ""
    return "pair" if pair_rows >= inline_rows else "inline"


def is_kv(model):
    """kv 版式：竖排（首列键）之外，还包括“键值成对横排”和“键值同格”两种。

    判据只看版式比例，不看具体字段名——换题库不用改代码。
    """
    return layout(model) != ""


def _aliases(field):
    out = []
    for k, vs in FIELD_MAP.items():
        if k in field or field in k:
            out.extend(vs)
    out.append(field)
    seen, res = set(), []
    for a in out:
        a = _norm(a)
        if a and a not in seen:
            seen.add(a)
            res.append(a)
    return res


def field_of(question):
    """从问句里取被问的字段名：优先引号里的，其次“提取X”“X是多少”。"""
    q = question or ""
    m = re.search(r"[\u201c\"\u300c\u300e]([^\u201d\"\u300d\u300f]{2,40})[\u201d\"\u300d\u300f]", q)
    if m:
        return m.group(1).strip(" \t:：。")
    m = re.search(r"(?:提取|给出|查找)\s*([^，,。？?；;]{2,16})", q)
    if m:
        return m.group(1).strip(" \t:：。“”\"")
    return ""


def fields_of(question):
    """一道题可能要多个字段：“列出以下字段的答案：A、B、C”。"""
    q = question or ""
    m = re.search(r"(?:列出|给出|按顺序)[^：:]*[：:]\s*(.+)$", q)
    if m:
        parts = [x.strip() for x in re.split(r"[、,，;；]", m.group(1)) if x.strip()]
        if len(parts) >= 2:
            return parts
    f = field_of(q)
    return [f] if f else []


def _lookup_field(model, field, top=3):
    aliases = _aliases(field)
    hits = []
    for r in range(len(model.rows)):
        for c in range(model.width):
            t = model.text(r, c)
            if not t or len(t) > 60:
                continue
            nt = _norm(t)
            best = 0.0
            for a in aliases:
                if not a:
                    continue
                if nt == a:
                    best = max(best, 3.0)
                elif a in nt or nt in a:
                    best = max(best, 2.0 + min(len(a), len(nt)) / max(len(a), len(nt)))
                else:
                    best = max(best, 0.85 * _score(field, t))
            if best >= 1.6:
                hits.append((best, r, c, t))
    hits.sort(key=lambda x: (-x[0], x[1], x[2]))

    out = []
    for s, r, c, t in hits[:6]:
        vals = []
        for cc in range(c + 1, model.width):
            v = model.text(r, cc)
            if v:
                vals.append(v)
            if len(vals) >= 2:
                break
        if not vals and r + 1 < len(model.rows):
            v = model.text(r + 1, c)
            if v:
                vals.append(v)
        if vals:
            out.append({"row": r, "col": c + 1 if len(vals) else c,
                        "label": t, "value": vals[0], "all": vals,
                        "score": round(s, 2), "field": field})
        if len(out) >= top:
            break
    return out


def load_labels(fname):
    """读建库期生成的标签译文（cache/{文件}.labels.json）。没有就返回 {}。"""
    import json, os
    p = os.path.join(_CACHE_DIR, f"{fname}.labels.json")
    if not os.path.exists(p):
        return {}
    try:
        return (json.load(open(p, encoding="utf-8")) or {}).get("items") or {}
    except Exception:
        return {}


def _best_label(items, field):
    """在译文表里找与问句字段最匹配的标签，返回 (score, label) 或 None。"""
    cands = []
    for lab, v in (items or {}).items():
        cn = (v or {}).get("cn") or ""
        if cn:
            cands.append((_score(field, cn), lab))
    cands.sort(key=lambda x: (-x[0], len((items.get(x[1]) or {}).get("cn") or ""), len(x[1])))
    if cands and cands[0][0] >= 1.2:
        return cands[0]
    return None


def _strip_prefix(text, lab):
    """'Calories 25' + 'Calories' → '25'；不是“标签+值”就返回 None。"""
    t, l = (text or "").strip(), (lab or "").strip()
    if not t.lower().startswith(l.lower()) or t.lower() == l.lower():
        return None
    rest = t[len(l):].strip(" :：-—|·\t")
    if not rest or len(rest) > 60:
        return None
    return rest


def _value_of_label(model, lab, top=1, field=""):
    """取标签对应的值，按可信度依次尝试：
    1) 标签格右侧第一个不同的值
    2) 同一格里“标签+值”的写法（单列表规格）
    3) 用问句字段当标签再切一次（标签被识别成“键+值”整段时）
    4) 标签正下方
    """
    right, below = [], []
    for r in range(len(model.rows)):
        for c in range(model.width):
            if model.text(r, c) != lab:
                continue
            vals = []
            for cc in range(c + 1, model.width):
                t2 = model.text(r, cc)
                if t2 and t2 != lab:      # 合并单元格常把同一段文字复制到右侧
                    vals.append(t2)
                if len(vals) >= 2:
                    break
            if vals:
                right.append({"row": r, "col": c + 1, "label": lab,
                              "value": vals[0], "all": vals})
            elif r + 1 < len(model.rows) and model.text(r + 1, c):
                below.append({"row": r, "col": c, "label": lab,
                              "value": model.text(r + 1, c),
                              "all": [model.text(r + 1, c)], "below": True})
    if right:
        return right[:top]
    for r in range(len(model.rows)):
        for c in range(model.width):
            rest = _strip_prefix(model.text(r, c), lab)
            if rest:
                return [{"row": r, "col": c, "label": lab, "value": rest,
                         "all": [rest], "inline": True}]
    if field:
        for r in range(len(model.rows)):
            for c in range(model.width):
                rest = _strip_prefix(model.text(r, c), field)
                if rest and len(model.text(r, c)) <= 60:
                    return [{"row": r, "col": c, "label": lab, "value": rest,
                             "all": [rest], "inline": True}]
    return below[:top]


def _ask_label(fname, field, items, model_name="qwen-plus"):
    """问句字段 → 表内标签：先查本地缓存，再让 Qwen 在“已有标签清单”里选一个。

    只做受约束选择（return 序号），不许造新标签，避免模型凭空编字段。
    """
    import os, json
    cp = os.path.join(_CACHE_DIR, f"{fname}.fieldmap.json")
    cache = {}
    if os.path.exists(cp):
        try:
            cache = json.load(open(cp, encoding="utf-8")) or {}
        except Exception:
            cache = {}
    if field in cache:
        return cache[field] or None
    labs = list(items.keys())
    if not labs:
        return None
    try:
        from ..shared import providers
        body = "\n".join("%d. %s（中文：%s）" % (i + 1, lab,
                                                (items[lab] or {}).get("cn") or "")
                         for i, lab in enumerate(labs))
        prompt = ("下面是一张表格已有的字段名清单（英文原文 + 中文释义）。\n"
                  "要查找的字段是：「%s」。\n"
                  "请从清单里选出与该字段指同一个东西的那一条，只回它的序号；"
                  "清单里没有就回 0。不要解释。\n\n%s" % (field, body))
        r = providers.text_call(prompt, model=model_name, max_tokens=16)
        k = 0
        if r.get("ok"):
            import re as _re
            m = _re.search(r"\d+", r.get("text") or "")
            k = int(m.group()) if m else 0
        lab = labs[k - 1] if 1 <= k <= len(labs) else None
    except Exception:
        lab = None
    cache[field] = lab or ""
    try:
        os.makedirs(os.path.dirname(cp), exist_ok=True)
        json.dump(cache, open(cp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass
    return lab


def lookup_fields_labeled(model, items, question, top=1, fname="", strict=False):
    """按问句里的每个字段逐个取标签译文匹配结果；缺任一字段就整题不答。

    strict=True：只认“字段名与标签译文逐字/近逐字对上”的，不许模型代为联想。
    用于成对/同格 kv 版式——这类表大多本来就能靠通用路径答对，不能冒险改写。
    """
    fs = fields_of(question)
    if not fs or not items:
        return []
    out = []
    for f in fs:
        b = _best_label(items, f)
        if b and b[0] >= 1.6:
            lab, sc = b[1], round(b[0], 2)
        elif strict:
            return []
        else:
            lab = _ask_label(fname, f, items) if fname else None
            sc = round(b[0], 2) if b else 0.0
        if not lab:
            return []
        got = _value_of_label(model, lab, top=top, field=f)
        if not got:
            return []
        g = dict(got[0])
        g["field"], g["score"] = f, sc
        out.append(g)
    return out


def lookup_labeled(model, items, question, top=3):
    """建库期译文 → 中文名匹配 → 定位标签格 → 取右侧值。

    这是主路径：不再依赖手写词表，换题库只需重跑 tools/build_labels.py。
    """
    field = field_of(question)
    if not field or not items:
        return []
    cands = []
    for lab, v in items.items():
        cn = (v or {}).get("cn") or ""
        if cn:
            cands.append((_score(field, cn), lab))
    cands.sort(key=lambda x: -x[0])
    out = []
    for s, lab in cands:
        if s < 1.2:
            continue
        for g in _value_of_label(model, lab, top=top):
            g = dict(g)
            g.update({"score": round(s, 2), "via": "labels"})
            out.append(g)
        if len(out) >= top:
            break
    return out


def lookup(model, question, top=3):
    """单字段取值。"""
    f = field_of(question)
    return _lookup_field(model, f, top) if f else []


def lookup_many(model, question):
    """多字段：每个字段都要找到，缺一个就整题不答（不交残缺数组）。"""
    fs = fields_of(question)
    if len(fs) < 2:
        return []
    got, miss = [], []
    for f in fs:
        r = _lookup_field(model, f, top=1)
        if r:
            got.append({"field": f, "row": r[0]["row"], "col": r[0]["col"],
                        "value": r[0]["value"], "label": r[0]["label"]})
        else:
            miss.append(f)
    if miss:
        return []
    return got
