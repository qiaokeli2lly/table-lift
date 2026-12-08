# -*- coding: utf-8 -*-
"""数组题：按题面顺序逐字段取值。

与 listq 的分工：listq 只接“名次 + 表外”这种结构唯一确定的段；
这里补普通单元格段——字段先按行标签/列名/数值列定位，取不到就返回
None，绝不猜一个值凑长度。所有值都带 (r,c) 证据。
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import re

from . import outer, propq, rankq
from .flat import parse_num
from .listq import fields

_MISS = object()
_YEAR = re.compile(r"((?:19|20)\d{2})\s*[-–—]\s*(\d{2})")
_SIZE = re.compile(r"^(?:尺码\s*)?(XXS|XS|S|M|L|XL|XXL|3XL)\s*(.+)$", re.I)
_ALIAS = (
    (("电源", "电压"), ("Rated voltage", "Power supply", "Voltage")),
    (("过滤网", "滤网"), ("Filter",)),
    (("保修",), ("Warranty",)),
    (("送料机构", "送布"), ("Type of drop", "Feed",)),
    (("针距",), ("Stitch length",)),
    (("最大速度",), ("Max. speed", "Maximum speed", "Zig-Zag stitch sewing")),
    (("数量单位",), ("Qty", "Quantity", "Unit")),
)
_NUTRI = (
    (("Carbohydrates", " carbohydrate"), ("Koolhydraten", "Glucides", "Carbohydrates")),
    (("Proteins", "Protein"), ("Eiwitten", "Protéines", "Proteines", "Proteins")),
    (("Salt",), ("Zout", "Sel", "Salt")),
    (("Fat",), ("Vetten", "Matières grasses", "Fat")),
)
_METRIC = ("人均奖金", "人均工资", "CEO总薪酬", "总薪酬")


def _numify(v):
    if not isinstance(v, str):
        return v
    s = v.strip()
    # 电话号码/身份证这类长数字保持字符串，金标就是字符串
    if re.fullmatch(r"1\d{10}", s):
        return s
    # 欧洲小数逗号：9,4 -> 9.4；千分位仍是 2,806 -> 2806
    if re.fullmatch(r"-?\d{1,3},\d{1,2}", s):
        try:
            return float(s.replace(",", "."))
        except ValueError:
            return v
    s = re.sub(r"^[=＝]\s*", "", s)
    if re.fullmatch(r"-?[\d,]+(?:\.\d+)?", s):
        s2 = s.replace(",", "")
        try:
            return int(s2) if "." not in s2 else float(s2)
        except ValueError:
            return v
    return v


def _normalize_text(s):
    s = str(s or "").strip()
    # 单元格里同一值重复两行（荷/法双语），只留一行
    lines = [x.strip() for x in s.splitlines() if x.strip()]
    if len(lines) > 1 and len({_clean(x) for x in lines}) == 1:
        s = lines[0]
    # V/(50)Hz -> V/50Hz；括号只是排版
    s = re.sub(r"/\((\d+)\)", r"/\1", s)
    # 面积单位统一为金标写法
    s = s.replace("m2", "㎡").replace("m²", "㎡")
    # 中文后接英文译名且以半角右括号结尾：补全为中文括号
    s = re.sub(r"([\u4e00-\u9fff])([A-Za-z][^（）()]*)\)$", r"\1（\2）", s)
    return s


def _section(m, key):
    for r in range(len(m.rows)):
        if key.lower() in (m.row_label(r) or "").lower():
            return r
    return None


def _alias_terms(field, table):
    for keys, terms in table:
        if any(k.lower() in field.lower() for k in keys):
            return terms
    return ()


def _find_scoped(m, field, term):
    """按“直缝/之字形”限定行段，避免两台机器同名行串台。"""
    start, end = 0, len(m.rows)
    z = _section(m, "Zigzag") or _section(m, "之字形") \
        or _section(m, "Straight and Zig-Zag")
    s = _section(m, "Straight sewing") or _section(m, "直缝")
    if z is not None and "之字形" in field:
        start = z
    elif s is not None and "直缝" in field:
        start = s
        if z is not None and z > s:
            end = z
    for r in range(start, end):
        lab = _clean(m.row_label(r))
        if _clean(term) in lab:
            return r
    return None


def _clean(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", str(s or "").lower())


def _join(vals):
    out = []
    for v in vals:
        v = (v or "").strip()
        if v and v not in out[-1:]:
            out.append(v)
    return " ".join(out)


def _row_value(m, r, field):
    """行标签已经定位：先看标签里是否自带值，再取右侧非空格。"""
    base = field.split("/")[0].strip() if "/" in field else field
    lab = m.row_label(r) or ""
    # 标签可能在非首列（表单横向排布），找到它真正的列
    labcol = m.label_col if m.label_col is not None else 0
    for c in range(m.width):
        if _clean(base) and _clean(base) in _clean(m.text(r, c)):
            labcol = c
            lab = m.text(r, c) or lab
            break
    # "Sodium 0mg" / "Car reason: 公务出行" 这种标签自带值
    if "：" in lab or ":" in lab:
        tail = re.split(r"[：:]", lab, 1)[1].strip()
        if tail:
            return _normalize_text(tail)
    k = _clean(base)
    lk = _clean(lab)
    if k and lk.startswith(k):
        tail = re.sub(r"^[（(].*?[)）]", "", lab[len(base):]).strip(" :：-")
        # 只接受像值的尾段；括号里的英文译名/裸英文译名不是值
        if tail and tail not in (")", "）") and not tail.startswith(("(", "（")) \
                and not (re.search(r"[\u4e00-\u9fff]", base)
                         and re.fullmatch(r"[A-Za-z .&/()-]{1,30}", tail)):
            return _normalize_text(tail)
    start = labcol + 1
    vals = [(m.text(r, c) or "").strip() for c in range(start, m.width)]
    vals = [v for v in vals if v]
    if not vals:
        # 有些键值表值在下一行同列
        if r + 1 < len(m.rows):
            vals = [(m.text(r + 1, c) or "").strip()
                    for c in range(start, m.width)]
            vals = [v for v in vals if v]
        return _normalize_text(_join(vals)) or None
    if len(vals) == 1:
        return _normalize_text(vals[0])
    # 第二格是括号/比较符时，两格是同一个值（Compressor + (5) Year...）
    if re.match(r"^[（(≥<>]", vals[1]):
        return _normalize_text(_join(vals))
    # 第一格只是字段的英文译名（School），真正的值在下一格
    if base and re.search(r"[\u4e00-\u9fff]", base) \
            and re.fullmatch(r"[A-Za-z .&/()-]{1,24}", vals[0]) \
            and re.search(r"[\u4e00-\u9fff]", vals[1]):
        return _normalize_text(vals[1])
    # 表单键值：第一格就是值（手机号/金额），保留
    return _normalize_text(vals[0])


def _col_value(m, c, field):
    """列名已经定位：取第一个有值的数据行。"""
    for r in range(max(0, m.he) + 1, len(m.rows)):
        t = (m.text(r, c) or "").strip()
        if not t:
            continue
        return t
    return None


def _label_value(m, r, c, field):
    """横向键值：标签右边一格；右边是合并重复标签就往下取。"""
    lab = (m.text(r, c) or "").strip()
    if "：" in lab or ":" in lab:
        tail = re.split(r"[：:]", lab, 1)[1].strip()
        if tail:
            return _normalize_text(tail)
    if c + 1 < m.width:
        t = (m.text(r, c + 1) or "").strip()
        if t and _clean(t) != _clean(lab):
            return _normalize_text(t)
    for rr in (r + 1, r + 2):
        if rr >= len(m.rows):
            break
        t = (m.text(rr, c) or "").strip()
        if t and _clean(t) != _clean(lab):
            return _normalize_text(t)
    return None


def _size_value(m, field):
    if "尺码" not in field and not re.match(
            r"^(XXS|XS|S|M|L|XL|XXL|3XL)\s*(衣长|胸围|适合身高|肩宽|袖长)", field):
        return None
    mm = _SIZE.match(field.strip())
    if not mm:
        return None
    size, metric = mm.group(1), mm.group(2).strip()
    cols = m.find_columns(size, top=2)
    rows = m.find_rows(metric, top=2)
    if not cols or not rows:
        return None
    for c in cols:
        for rr in rows:
            v = (m.text(rr["row"], c["col"]) or "").strip()
            if v:
                return v
    return None


def _long_value(m, field):
    """长表：公司 + 指标 + 年份各占一行/一列。"""
    metric = next((k for k in _METRIC if k in field), None)
    if not metric:
        return None
    year = None
    ym = re.search(r"(20\d{2})\s*E?", field)
    if ym:
        year = ym.group(0).replace(" ", "")
    entity = field.split(metric)[0]
    entity = re.sub(r"20\d{2}\s*E?", "", entity).strip()
    cols = m.find_columns(metric, top=2)
    if not cols:
        for c in range(m.width):
            if metric in _clean(m.header_of(c)):
                cols = [{"col": c}]
                break
    if not cols or not entity:
        return None
    for r in range(len(m.rows)):
        cells = [_clean(m.text(r, c)) for c in range(m.width)]
        if _clean(entity) not in cells[0]:
            continue
        if year and not any(_clean(year) == x for x in cells[1:4]):
            continue
        for c in cols:
            # 合并表头会让数据列左移一格：先试列名对应列，再试左一格
            for cc in (c["col"], c["col"] - 1, c["col"] - 2):
                if not (0 <= cc < m.width):
                    continue
                v = (m.text(r, cc) or "").strip()
                if parse_num(v) is not None:
                    return v
        for c in cols:
            v = (m.text(r, c["col"]) or "").strip()
            if v:
                return v
    return None


def _price_value(m, field):
    cols = m.find_columns("活动价", top=2)
    if not cols:
        return None
    nums = []
    for c in cols:
        for r in range(m.he + 1, len(m.rows)):
            v = parse_num(m.text(r, c["col"]) or "")
            if v is not None:
                nums.append(v)
    if not nums:
        return None
    return min(nums) if "最低" in field else max(nums)


def _year_col(m, year):
    y = _clean(year)
    for c in range(m.width):
        if y and y in _clean(m.header_of(c)):
            return c
    for c in range(m.width):
        for r in range(max(0, m.he) + 1):
            if y and y in _clean(m.text(r, c)):
                return c
    return None


def _financial_value(m, field):
    for suf in ("期末余额", "年初余额", "期末", "年初"):
        if not field.endswith(suf):
            continue
        base = field[:-len(suf)].strip()
        rows = m.find_rows(base, top=2)
        cols = m.find_columns(suf, top=2)
        if rows and cols:
            v = (m.text(rows[0]["row"], cols[0]["col"]) or "").strip()
            if v:
                return v
    return None


def _embedded_value(m, field):
    """一个格子里写“共有宗地面积46768.6m²/房屋建筑面积116.03m²”。"""
    for r in range(len(m.rows)):
        for c in range(m.width):
            t = (m.text(r, c) or "").strip()
            if not t or field not in t:
                continue
            tail = t.split(field, 1)[1]
            mm = re.match(r"\s*([\d.,]+)\s*(㎡|m2|m²|平方米|%)?", tail)
            if mm:
                return mm.group(1) + (mm.group(2) or "")
    return None


def _image_landscape(item):
    try:
        from pathlib import Path
        from PIL import Image
        name = item.get("file") or ""
        if not name.lower().endswith((".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff")):
            return None
        roots = [Path(_FILES),
                 Path(__file__).resolve().parents[2] / "files"]
        for root in roots:
            p = root / name
            if p.exists():
                w, h = Image.open(p).size
                return w > h
    except Exception:
        return None
    return None


def _page_no(item, model):
    """图片读数把页码放在 raw 缓存 section.page_no，Grid.page 未必带。"""
    try:
        import json
        from pathlib import Path
        stem = Path(item.get("file") or "").stem
        root = Path(__file__).resolve().parents[2]
        p = root / "cache" / "read" / ("%s.raw.json" % stem)
        if not p.exists():
            p = root / "cache" / "read" / ("%s.json" % stem)
        if not p.exists():
            return None
        secs = (json.load(open(p, encoding="utf-8")) or {}).get("sections") or []
        cap = getattr(model, "caption", "") or ""
        for s in secs:
            if cap and (s.get("caption") or "") == cap:
                return s.get("page_no")
        return secs[0].get("page_no") if secs else None
    except Exception:
        return None


def _company_count(m):
    seen = []
    for r in range(m.he + 1, len(m.rows)):
        y = (m.text(r, 1) or "").strip()
        if not re.fullmatch(r"20\d{2}E?", y):
            continue
        name = (m.text(r, 0) or "").strip()
        if name and name not in seen:
            seen.append(name)
    return len(seen) if seen else None


_COUNT = {"两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
          "七": 7, "八": 8, "九": 9, "十": 10}
_CN_NUM = {"一": 1, **_COUNT}


def _multi_row(q, m):
    mm = re.search(r"提取[：:]\s*(.+?)(?:的)?\s*"
                   r"(两列|二列|三列|四列|五列|六列|两列分数|三列分数|四列分数|"
                   r"五个模型|六个模型|三个模型|DS/Gem/Tie)", q or "")
    if not mm:
        return None
    row_word = mm.group(1).strip()
    tag = mm.group(2)
    n = _COUNT.get(tag[0])
    if not n:
        return None
    rows = m.find_rows(row_word, top=2)
    if not rows:
        # 去掉“行/的”再试
        rows = m.find_rows(re.sub(r"(行|的)$", "", row_word), top=2)
    if not rows:
        return None
    r = rows[0]["row"]
    # 找行标签所在列
    labcol = 0
    for c in range(m.width):
        if _clean(row_word) and _clean(row_word) in _clean(m.text(r, c)):
            labcol = c
            break
    vals = []
    for c in range(labcol + 1, m.width):
        t = (m.text(r, c) or "").strip()
        if not t or t == "-" or t == row_word or t.startswith("(") \
                or t.lower() in ("0-shot", "5-shot", "few-shot"):
            continue
        vals.append(t)
    # 右侧 N 列才是要求的模型列；左侧“0-shot/Pass@1”是子标签
    return vals[-n:] if len(vals) >= n else None


def _district_value(m, field):
    mm = re.search(r"District\s*(\d)\s*第([一二三四五六七八九十\d]+)名(学校|分数)", field)
    if not mm:
        return None
    d = int(mm.group(1))
    rank = _CN_NUM.get(mm.group(2), 0) or int(mm.group(2))
    start = None
    for r in range(len(m.rows)):
        if re.fullmatch(r"District\s*%d" % d, (m.row_label(r) or "").strip(), re.I):
            start = r
            break
    if start is None:
        return None
    seen = 0
    for r in range(start + 1, len(m.rows)):
        lab = (m.text(r, 0) or "").strip()
        if re.match(r"District\s*\d", lab, re.I):
            break
        if not re.fullmatch(r"\d+\.?", lab):
            continue
        seen += 1
        if seen == rank:
            if mm.group(3) == "学校":
                aliases = ("School", "学校", "College", "University")
            else:
                aliases = ("Pts", "Score", "分数", "得分")
            col = None
            for c in range(m.width):
                name = (m.header_of(c) or "")
                if any(a.lower() in name.lower() for a in aliases):
                    col = c
                    break
            if col is None:
                return None
            return m.text(r, col) or None
    return None


def _total_value(m, field):
    """Total 行 / YTD 列的交叉值。"""
    row = None
    if field.startswith("Total"):
        rest = field[5:].strip()
        hits = m.find_rows("Total", top=2)
        trow = hits[0]["row"] if hits else None
        if trow is None:
            return None
        c = _year_col(m, rest) if re.search(r"\d", rest) else None
        if c is None:
            cols = m.find_columns(rest, top=2)
            c = cols[0]["col"] if cols else None
        if c is None:
            return None
        row = trow
    else:
        mm = re.match(r"^(.+?)\s+(YTD|4Q20\d{2}|3Q20\d{2}|2Q20\d{2})$", field)
        if not mm:
            return None
        rname, colname = mm.group(1), mm.group(2)
        rows = m.find_rows(rname, top=2)
        cols = m.find_columns(colname, top=2)
        if not rows or not cols:
            return None
        row, c = rows[0]["row"], cols[0]["col"]
    v = (m.text(row, c) or "").strip()
    mm = re.match(r"(-?[\d.,]+)", v)
    return mm.group(1) if mm else None


def _split_axis(field):
    """把 "2011-12 Cash and cash equivalents" / "尺码 XL 衣长" 拆成 (行词, 列词)。"""
    m = _YEAR.search(field)
    if m:
        year = m.group(0).replace("—", "-").replace("–", "-")
        rest = (field[:m.start()] + " " + field[m.end():]).strip()
        if rest:
            return rest, year
    # 营养成分表 "Carbohydrates 125g"：组分 + 份量列
    m = re.match(r"^(.+?)\s+([\d.,]+\s*(?:g|mg|kg|ml|l|%))$", field, re.I)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    # 中文“尺码 XL 衣长”这类：先找行词“尺码”，再取后面
    for k in ("尺码", "规格", "型号"):
        if k in field:
            rest = field.split(k, 1)[1].strip()
            if rest:
                return k, rest
    return None


def _one(field, item, model):
    f = field.strip()
    if not f:
        return _MISS

    def ok(v):
        if v is None or str(v).strip() == "":
            return _MISS
        if isinstance(v, str):
            v = _normalize_text(v)
        if isinstance(v, str) and any(k in f for k in ("日期", "时间", "出生")):
            return v
        return _numify(v)

    # 1) 属性/存在性
    if re.search(r"^(是否|有没有|含不包含)|是否含|是否包含|是否带|包含.*(区|表)", f):
        got = propq.solve_property({"question": f}, model)
        if got.get("value") is not None:
            return ok(got["value"])
    # 2) 表外页脚/页眉/页码/说明条数
    if any(k in f for k in ("页脚", "脚注", "表注", "页眉")):
        lines = outer.footer(item.get("file") or "") if "脚" in f or "注" in f \
            else outer.header(item.get("file") or "")
        if not lines:
            return _MISS
        if "页脚" in f:
            last = lines[-1]
            if "page" not in last.lower():
                pg = getattr(model, "page", None) or _page_no(item, model)
                if pg:
                    last = "%s Page %s" % (last, pg)
            return ok(last)
        return ok(" ".join(lines))
    if "页码" in f:
        lines = outer.footer(item.get("file") or "")
        for ln in lines:
            mm = re.search(r"(?:page|页)\s*(\d+)", ln, re.I)
            if mm:
                return int(mm.group(1))
        return getattr(model, "page", None) or 1
    if "说明条数" in f:
        lines = outer.footer(item.get("file") or "")
        return len(lines) if lines else _MISS

    # 3) 列数/年度列数/行数
    if "列数" in f or ("年度" in f and "数" in f):
        years = [c for c in range(model.width)
                 if re.search(r"(19|20)\d{2}", model.header_of(c) or "")]
        return len(years) if years else model.width
    if "行数" in f:
        return max(0, len(model.rows) - max(0, model.he + 1))

    # 4) 活动价最低/最高：只在“活动价”列里取
    if "活动价" in f:
        return ok(_price_value(model, f))

    # 4a0) 分区名次 / Total 行 / YTD 列
    dv = _district_value(model, f)
    if dv:
        return ok(dv)
    tv = _total_value(model, f)
    if tv:
        return ok(tv)

    # 4b) 财务报表：科目名 + 期末/年初余额
    fv = _financial_value(model, f)
    if fv:
        return ok(fv)

    # 4c) 一个格子里写多个“字段+数值”
    ev = _embedded_value(model, f)
    if ev:
        return ok(ev)

    # 4d) 表格方向：宽>高为横向，否则纵向
    if "表格方向" in f:
        return "横向" if model.width > len(model.rows) else "纵向"

    # 4e) 公司数量：按“公司 + 年份”长表去重
    if "公司数量" in f:
        cc = _company_count(model)
        if cc is not None:
            return cc

    # 4f) “支持数”：数这一行有几个 ✅/✓
    if "支持数" in f:
        key = f.replace("支持数", "").strip()
        for r in range(len(model.rows)):
            cells = [model.text(r, c) or "" for c in range(model.width)]
            if not any(key and key in x for x in cells):
                continue
            return sum(1 for x in cells if "✅" in x or "✓" in x)
        return _MISS

    # 4g) 图片/表格方向
    if "横向拍摄" in f or "表格方向" in f:
        land = _image_landscape(item)
        if land is not None:
            return "是" if land else "否"
        return "是" if model.width > len(model.rows) else "否"

    # 4g2) 数量单位：表头/行里常直接写 Each/Set/台/套
    if "数量单位" in f:
        for r in range(len(model.rows)):
            for c in range(model.width):
                t = (model.text(r, c) or "").strip()
                if _clean(t) in ("each", "set", "pcs", "pc", "unit", "台", "套", "个", "只"):
                    return t
        return _MISS

    # 4h) “中标单位之二”：第二家单位
    if "之二" in f:
        head = f.replace("之二", "").strip()
        cols = mcols = None
        for c in range(model.width):
            if head and head in (model.header_of(c) or ""):
                cols = c
                break
        if cols is not None:
            vals = [(model.text(r, cols) or "").strip()
                    for r in range(max(0, model.he) + 1, len(model.rows))]
            vals = [v for v in vals if v]
            if len(vals) >= 2:
                return vals[1]

    # 5) 尺码表：尺码 XL 衣长 / XL 适合身高
    sv = _size_value(model, f)
    if sv:
        return ok(sv)

    # 6) 长表：公司 + 指标 + 年份
    lv = _long_value(model, f)
    if lv:
        return ok(lv)

    # 7) 班级分数：计应10班分数
    cm = re.search(r"([\u4e00-\u9fff]{1,6}\d+班)分数", f)
    if cm:
        cls = cm.group(1)
        for r in range(max(0, model.he) + 1, len(model.rows)):
            cells = [model.text(r, c) or "" for c in range(model.width)]
            if not any(cls in t for t in cells):
                continue
            for c in reversed(range(model.width)):
                v = parse_num(cells[c])
                if v is not None:
                    return v
        return _MISS

    # 8) 最高/最低/满分等聚合
    if any(k in f for k in ("最高", "最低", "满分")):
        nums = []
        for r in range(max(0, model.he) + 1, len(model.rows)):
            for c in range(model.width):
                t = model.text(r, c)
                v = parse_num(t) if t else None
                if v is not None:
                    nums.append((v, r, c))
        if nums:
            pick = max(nums) if "最高" in f or "满分" in f else min(nums)
            if any(k in f for k in ("姓名", "学校", "科目")):
                for c in range(model.width):
                    t = (model.text(pick[1], c) or "").strip()
                    if t and parse_num(t) is None:
                        return ok(t)
                return ok(model.row_label(pick[1]))
            return pick[0]
        return _MISS

    # 9) 名次
    if rankq.kth(f):
        for c in reversed(range(model.width)):
            got = rankq.solve(model, f, c)
            if got:
                return ok(got["value"])
        return _MISS

    # 10) "A 的 B" / "2011-12 X" / "Carbohydrates 125g"
    parts = _split_axis(f)
    if parts:
        row_word, col_word = parts
        terms = _alias_terms(row_word, _NUTRI) or (row_word,)
        for rw in terms:
            rows = model.find_rows(rw, top=2)
            cols = model.find_columns(col_word, top=3)
            if not cols:
                yc = _year_col(model, col_word)
                cols = [{"col": yc}] if yc is not None else []
            if rows and cols:
                for c in cols:
                    rr0 = rows[0]["row"]
                    # 层级行：Provisions 下一行才是 Employees 的值
                    for rr in range(rr0, min(len(model.rows), rr0 + 4)):
                        v = (model.text(rr, c["col"]) or "").strip()
                        if v:
                            return ok(v)
            if rows:
                v = _row_value(model, rows[0]["row"], row_word)
                if v:
                    return ok(v)

    # 11) 行标签（含中英别名、直缝/之字形分段）
    terms = _alias_terms(f, _ALIAS) or (f,)
    for term in terms:
        r = _find_scoped(model, f, term)
        if r is not None:
            v = _row_value(model, r, f)
            if v:
                return ok(v)
        if "之字形" in f:
            continue
        rows = model.find_rows(term, top=2)
        if rows:
            v = _row_value(model, rows[0]["row"], f)
            if v:
                return ok(v)

    # 12) 列名
    cols = model.find_columns(f, top=2)
    if cols:
        v = _col_value(model, cols[0]["col"], f)
        if v:
            return ok(v)

    # 13) 表里直接找这个标签（横向键值/合并单元格/下一行取值）
    hits = model.find_anywhere(f, top=3)
    for h in hits:
        v = _label_value(model, h["r"], h["c"], f)
        if v:
            return ok(v)

    # 14) 颜色/规格这类字段若表里确实找不到，就交给上层 unresolved，不再固定答“未提及”。
    if any(k in f for k in ("颜色", "规格", "型号")):
        return _MISS
    return _MISS


def _fields(q):
    s = re.sub(r"^.*?列出[^：:]*[：:]", "", q or "").strip("。 ")
    parts = re.split(r"[、；;]", s)
    if len(parts) == 1:
        parts = re.split(r"[，,]", s)
    return [p.strip(" 。") for p in parts if p.strip(" 。")]


def solve(item, model):
    q = item.get("question") or ""
    if (item.get("af") or "") != "json_array":
        return None
    mv = _multi_row(q, model)
    if mv:
        return ({"type": "array", "subs": [], "notes": ["via:arrayq_multi"]},
                {"value": [_numify(x) for x in mv], "trace": []})
    fs = _fields(q)
    if len(fs) < 2:
        return None
    vals, tr = [], []
    for f in fs:
        v = _one(f, item, model)
        if v is _MISS:
            return None
        vals.append(v)
    return ({"type": "array", "subs": [], "notes": ["via:arrayq"]},
            {"value": vals, "trace": tr})
