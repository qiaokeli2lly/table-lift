# -*- coding: utf-8 -*-
"""按“人读表”的方式读一页：一页多表 → 每表给标题、类型、表头路径、行。

为什么要有这个模块：
  现有 grid 解析把整页当一张网格，遇到“一页 4 张规格表”“两列键值表”“两级表头”就串行。
  这里让 Qwen 按页面语义切分并输出结构化结果，代码只做校验和取值，不再靠面积猜。

用法：
  python -m solver.read_spec 014.jpg          # 单文件
  python -m solver.read_spec 014.jpg 024.png

产物：cache/read/<文件名>.json
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import os
import sys
import json
import re

from ..shared import providers

CACHE = os.path.join(_OUT_DIR, "cache", "read")
FILES = _FILES
LOGDIR = os.path.join(CACHE, "_log")
POST_V = 8  # 整理规则版本：缓存里已经是这个版本就不再重复整理

PROMPT = """你是表格录入员。把图中所有表格按页面从上到下的顺序读成 JSON，只输出 JSON，不要解释。

规则：
1. 一页可能有多张表。每张表一个 section，用表格上方最近的一行标题作 caption（没有就空字符串）。
2. type 取 "matrix"（行列矩阵）或 "kv"（左边字段名、右边值的两列表；包括一行一个规格的清单）。
3. 没有表头的清单（每行都是“序号+条目+备注”这类并列条目），header 给 []，所有行放进 rows。
4. matrix 必须给 columns：按数据列从左到右，每个值列一项 {"path":["上级表头","下级表头"]}，
   路径从最上层写到你读到的最后一层；列数必须等于数据行的列数减 1（首列是行标签）。
   合并表头要把上级名写进它覆盖的每一列。
5. matrix 的 rows：每个数据行一个数组，第 0 位是行标签，后面按 columns 顺序给值；
   行标签的合并格只在第一行写，后面留空字符串。
6. kv 的 rows：每行 [字段名, 值]；值是整段原文，可跨列。
7. 所有文字照抄原文，不改写、不翻译、不换算、不补全；空格和换行用单个空格。
8. 表头的 Qty / Each 这类数量信息，如果能确定属于该表，写进 qty / each 字段，否则留空。
9. 页脚有页码（如 “Page 31 of 35”“EU/2016 Page 37 of 81”）就写进 page_no，只写当前页号，没有留空。
10. matrix 用 label 写首列（行标签列）的列名；kv 不用。
11. 同一水平位置并排的两张表（左右各一张、各自有表头）要分成两个 section，不要拼成一张宽表。
12. 表上方有 “Item No … Item Name …” 这类条目行时，用 Item Name 的值当 caption；
    不要用 “Component & Specification” 这种栏名当标题。
13. 表格用底色区分含义时（如红底=标准限值、绿底=实测值），逐行在 row_fills 里给底色
    （"红"/"绿"/"黄"/"蓝"/"灰"/""），长度与 rows 对齐，只按数据格的颜色给；没有底色就不给这个字段。
14. 分组标题行（如 ASSETS / LIABILITIES / EQUITY / Financial assets / 流动资产）必须作为 rows 保留，值留空；
    首列没有列名时 label 留空，不要把 "$000"、"单位：元" 这类单位当列名。
15. 首列纵向合并的分组（如 Young / Elderly、男 / 女）要单独占一行，值留空，不能跳过；
    一个指标下挂多个子列（如 Contact area 下的 A / B / C）时，每个子列单独给一个 path，不能只给一个。
16. 一个单元格里纵向挂着多个子项（如一格里排了三家公司、每家有各自的项目经理）时，按子项拆成多行，
    每一行的列顺序必须和表头一致；跨行合并的公共列（编号、名称、金额）要复制到这几行，不能整体左移。
17. 某列在这张图里是横向合并的大格（如"标段名称"一栏跨了很多行）时，其余行该列照抄第一行的值，
    不允许把后面的列往前挪位；拆完每行的格子数必须等于表头列数加一（首列标签）。
18. 整页是一张"表单 / 单据 / 简历 / 信息卡"（左边字段名格、右边值格，一行里可能并排 2～4 组"字段名|值"）时，
    type 给 "form"：rows 每行按从左到右给 [字段名, 值, 字段名, 值, …]；字段名照抄标签原文，
    标签格里中英两行时用单个空格连接（如 "Vehicle department 用车部门"）。
    同一个外框里的表单只算一节，不许按行、按块拆成多节。表单没有表头行：第一行也是键值对，不许当表头。
19. form 里的空格子就是空的，值给 ""；只有原图确实有一条竖线贯穿多行（跨行合并）时，才可以复制上一行的值。
    一个字段的值是一段长文本（跨多行显示）时，整段放进同一个值里，不许拆成多行，也不许让同一行其它字段跟着复制。
20. 表单中间夹着一块"有列头 + 多行数据"的子表（如"车牌号|司机姓名|联系电话|接送地点"下面跟一行值）时，
    这块单独成一个 matrix 节，不要混进 form。
21. 同一字段名在原图出现多次（如中文简介一行、英文简介一行）时必须各占一行，不许合并、不许去重，
    即使字段名完全相同也照样输出两行。
22. 缩进表示层级的清单（如营养成分表里 Dietary Fiber 缩进在 Total Carbohydrate 下面）按 form 读，
    并给 levels 数组（与 rows 对齐，0=顶级，1=子项），长度必须等于 rows 的行数。
23. 表头是"上面大格 + 下面小字"两层（如 Day 1 / 机会发现、Residential / Inland）时，两层都写进 path；
    多列并列、共用同一批行标签（如 Day 1–Day 6 共用时间段）时是一张表，不许按列拆成多节。
24. 一个标签格里纵向排着两个名字（父项在上、子项在下，子项常以 waarvan / dont / of which / 其中 开头），
    或一个格子里上下排着两行数值时，父项、子项必须各占一行，不许并成一格 "3,5 g 3,5 g"。
25. 用条形图/信息图表示数值（条形长度代表大小、数字写在条形旁边）时，按数字的纵向位置与左侧行标签对齐；
    没写数字的格子留空，不许把上下行的数字挪过来；图注、单位说明（如"单位：万美元"）、设定说明框不是数据格，写进 notes。
26. 页面上的非表格元素不要读成表格行，但在顶层 layout 里列出中文名（如 ["logo","印章","复选框","脚注","水印"]），没有就给 []。
27. 一行里"标签、值、标签、值"交替出现（标签格常带底色、字数短，值格较长），或整张表只有一个外框、没有单独的表头行时，
    就是 form，按 form 输出键值对；不许把第一行当表头。
28. 表最上面几行（如 Serving Size / Servings Per Container、Item No / Item Name）同样是键值行，一行一对，不许并到一行。
29. 一行横跨所有列的合并格（如"自由调整 + 午餐""晚间休息""合计"）单独占一行：文字写在行首标签格，其余列一律留空，
    不许把上一行或下一行的内容抄进来。
30. matrix 每一行的格子数必须严格等于 columns 数量加一（首列标签）。空值写 ""，但原文里的占位符
    "-" "—" "N/A" "/" 是表格内容，必须照抄保留；不许因为某格是空的、或只是占位符，就把后面的值往左挪一格。
31. 两条细线之间的相邻两行，即使文字或数值完全相同（如父项 0 g 和子项 0 g），也是两行不同的数据，
    必须分别照抄；不许只读一行，也不许把上一行的值复制到下一行。

输出格式：
{"layout":[],"sections":[{"caption":"","type":"matrix","qty":"","each":"","page_no":"","label":"","notes":[],"levels":[],"columns":[{"path":["1st Year","Subject Offered"]}],"rows":[["行标签","值1"]]}]}
"""


def _extract_json(text):
    if not text:
        return None
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        return json.loads(text[i:j + 1])
    except Exception:
        return None


def page_images(path, max_pages=2, dpi=2.2):
    """PDF 逐页渲染，图片原样；返回 [(tag, image_path)]"""
    if not path.lower().endswith(".pdf"):
        return [(os.path.splitext(os.path.basename(path))[0], path)]
    import fitz
    doc = fitz.open(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    tmp = os.path.join(CACHE, "_pages")
    os.makedirs(tmp, exist_ok=True)
    out = []
    for i in range(min(len(doc), max_pages)):
        pix = doc[i].get_pixmap(matrix=fitz.Matrix(dpi, dpi))
        p = os.path.join(tmp, f"{stem}.p{i + 1}.png")
        pix.save(p)
        out.append((f"{stem}.p{i + 1}", p))
    return out


def _is_prose(s):
    """整节都是单列长句 = 正文段落，不是表。"""
    rows = s.get("rows") or []
    if not rows or max(len(r) for r in rows) > 1:
        return False
    long_rows = sum(1 for r in rows if r and len(str(r[0])) > 40)
    total = sum(len(str(r[0])) for r in rows if r)
    return long_rows >= 2 and total > 100


def _split_serial(secs):
    """同一节里编号从 1 重新开始 = 其实是两张表（同栏上下排），按编号重启切开。"""
    out = []
    for s in secs:
        rows = s.get("rows") or []
        if not rows or not re.match(r"^\d+\.?$", str(rows[0][0]).strip()):
            out.append(s)
            continue
        groups, cur, mx = [], [], 0
        for r in rows:
            t = str(r[0]).strip().rstrip(".")
            if t.isdigit() and int(t) == 1 and cur and mx >= 2:
                groups.append(cur)
                cur = []
            cur.append(r)
            if t.isdigit():
                mx = max(mx, int(t))
        if cur:
            groups.append(cur)
        if len(groups) == 1:
            out.append(s)
            continue
        for i, g in enumerate(groups):
            s2 = dict(s)
            s2["rows"] = g
            s2["caption"] = s.get("caption") if i == 0 else ""
            out.append(s2)
    return out


def _norm_form(s):
    """表单节：一行里并排多组“字段|值”→ 拉平成 [[字段, 值]]，一行一对。
    模型对表单最常犯的错是把整张表单当矩阵，首列错位、值向后溢；这里只做形状归一，不猜值。
    """
    rows = s.get("rows") or []
    lv = s.get("levels") or []
    pairs = []
    for i, r in enumerate(rows):
        cells = [str(x) for x in (r or [])]
        while cells and not cells[-1].strip():
            cells.pop()
        if not cells:
            continue
        lvl = lv[i] if i < len(lv) and str(lv[i]).strip().isdigit() else ""
        if not lvl:
            # 模型没给 levels 时，按“标签是否重复出现”粗判不了层级，一律记 0
            lvl = 0
        for k in range(0, len(cells) - 1, 2):
            lab, val = cells[k].strip(), cells[k + 1].strip()
            if not lab and not val:
                continue
            pairs.append([lab, val, int(lvl)])
    out = []
    for p in pairs:
        # 相邻同名字段且值为空 = 上一格内容溢出到下一行，删掉
        if out and p[0] and p[0] == out[-1][0] and not p[1]:
            continue
        out.append(p)
    s["rows"] = [[p[0], p[1]] for p in out]
    s["levels"] = [p[2] for p in out]
    s["pairs"] = s["rows"]
    for k in ("columns", "paths", "header"):
        s.pop(k, None)


def _ratio(rows, c):
    if not rows:
        return 0.0
    n = sum(1 for r in rows if c < len(r) and str(r[c]).strip())
    return n / len(rows)


def _post(data):
    """读回来之后的确定性整理：行合并格向下继承、列路径拍平、标题去掉表头带值前缀。"""
    for s in data.get("sections") or []:
        cap = s.get("caption") or ""
        if cap.endswith((":", "：")) and len(cap) <= 14:
            s["caption"] = ""
            cap = ""
        if re.search(r"(?i)item\s*no|item\s*name", cap):
            cap = re.sub(r"(?i)item\s*no\.?\s*[:：]?\s*[\w.]+\s*", "", cap)
            cap = re.sub(r"(?i)item\s*name\s*[:：]?", "", cap).strip(" :：-")
            if cap:
                s["caption"] = cap
        if s.get("type") == "form":
            _norm_form(s)
            continue
        rows = s.get("rows") or []
        # 表头带值那一条（Item No | 1.1 ...）被读成数据行时去掉
        if rows:
            rows = [r for r in rows if not re.match(r"(?i)^\s*(item\s*(no|name)|component\s*&\s*specification)", str(r[0]) if r else "")]
            s["rows"] = rows
        # 首列继承：只在“这一列本来就稀疏”时做（有跨行合并）；每行都有标签的列不许填
        if s.get("type") == "matrix" and rows and _ratio(rows, 0) < 0.7:
            prev = ""
            for r in rows:
                if not r:
                    continue
                if not str(r[0]).strip() and prev:
                    r[0] = prev
                elif str(r[0]).strip():
                    prev = str(r[0])
        cols = s.get("columns")
        if cols:
            paths = []
            for c in cols:
                p = c.get("path") if isinstance(c, dict) else [c]
                paths.append(" / ".join([str(x).strip() for x in (p or []) if str(x).strip()]))
            paths = [p for p in paths if p]
            # 模型常把“标签列”也当值列写进 columns：多出来的第一列去掉
            if rows and paths and len(paths) >= len(rows[0]):
                paths = paths[1:]
            # 表头只给了最后一列时，前面补空，保证和使用 rows[1:] 对齐
            while rows and len(paths) < len(rows[0]) - 1:
                paths.insert(0, "")
            s["paths"] = paths
            # 行宽守卫：矩阵每行必须等于 列路径数+1。短的补空在尾部（绝不左移），并记账
            if s.get("type") == "matrix" and rows and paths:
                w = len(paths) + 1
                short = 0
                for r in rows:
                    if len(r) < w:
                        r.extend([""] * (w - len(r)))
                        short += 1
                if short:
                    s["short_rows"] = short
            # 单行“表单式”区块：一行里排着 字段|值 对，转成键值更可用
            if (rows and len(rows) == 1 and s.get("type") == "matrix" and paths
                    and len(rows[0]) == len(paths) + 1 and not str(rows[0][0]).strip()):
                vals = rows[0][1:]
                s["type"] = "kv"
                s["rows"] = rows = [[p.split(" / ")[-1], v] for p, v in zip(paths, vals)]
            # 层级列（不是最后一列、且有非空值）的空格向下继承
            if rows and paths:
                for c in range(1, len(paths)):
                    col = [str(r[c]).strip() if c < len(r) else "" for r in rows]
                    if not any(col) or any(x.replace(".", "").replace(",", "").isdigit() for x in col if x):
                        continue
                    if _ratio(rows, c) >= 0.7:  # 每行都有值 = 没有合并格，空格就是空的
                        continue
                    prev2 = ""
                    for r in rows:
                        if c >= len(r):
                            break
                        if not str(r[c]).strip() and prev2:
                            r[c] = prev2
                        elif str(r[c]).strip():
                            prev2 = str(r[c])
        # 表头行被当成数据行读进来：第一行的内容命中了列名
        if rows and s.get("paths") and len(rows) > 1:
            head = [str(x).strip() for x in rows[0][1:]]
            leaves = [p.split(" / ")[-1] for p in s["paths"] if p]
            if leaves and head and all(h in leaves or not h for h in head):
                s["rows"] = rows = rows[1:]
        # 单元格内换行（"Female / versus male"）被读成两行：首列相同、后一行数值全空 → 并回上一行
        if rows and len(rows[0]) >= 3:
            m = []
            for r in rows:
                if (m and str(r[0]).strip() and str(r[0]) == str(m[-1][0])
                        and all(not str(x).strip() for x in r[2:])
                        and str(r[1]).strip() and len(m[-1]) > 1
                        and not re.fullmatch(r"[\w.·%]{1,6}", str(r[1]).strip())):  # 年份/编号不是折行
                    m[-1][1] = (str(m[-1][1]) + " " + str(r[1])).strip()
                    for c in range(2, len(m[-1])):
                        if c < len(r) and str(r[c]).strip() and not str(m[-1][c]).strip():
                            m[-1][c] = r[c]
                    continue
                m.append(r)
            rows = s["rows"] = m
        # 只有标签、其余全空，且相邻行标签相同 —— 是合并格被多读了一行
        if rows:
            clean = []
            for i, r in enumerate(rows):
                empty_rest = r and all(not str(x).strip() for x in r[1:])
                near = ((i > 0 and str(rows[i - 1][0]) == str(r[0]))
                        or (i + 1 < len(rows) and str(rows[i + 1][0]) == str(r[0])))
                if empty_rest and near:
                    continue
                clean.append(r)
            s["rows"] = clean
        # 逐行底色 → 单元格数（数据列数 = 行长度 - 1）
        fills = s.get("row_fills")
        if fills and rows:
            cnt = {}
            for r, f in zip(rows, fills):
                f = str(f or "").strip()
                if f:
                    cnt[f] = cnt.get(f, 0) + max(0, len(r) - 1)
            s["color_counts"] = cnt
        # 表尾混进来的正文长句、以及重复出现的表头行，去掉
        rows = s.get("rows") or []
        if rows:
            leaves = set(p.split(" / ")[-1] for p in (s.get("paths") or []) if p)
            if s.get("label"):
                leaves.add(str(s["label"]))
            keep = []
            prev_row = None
            for i, r in enumerate(rows):
                if prev_row is not None and r == prev_row and any(str(x).strip() for x in r):
                    continue
                prev_row = r
                filled = [x for x in r if str(x).strip()]
                long_tail = (i == len(rows) - 1 and len(filled) <= 1
                             and any(len(str(x)) > 80 for x in r))
                hit_head = sum(1 for x in r
                               if any(str(x).strip() == lf or str(x).strip().startswith(lf)
                                      for lf in leaves if lf)) >= 2
                if long_tail or hit_head:
                    continue
                keep.append(r)
            # 末行是上一行的“照抄残行”（同列同值、尾部变空）= 空白占位行被编造，删掉
            if len(keep) >= 2:
                a, b = keep[-2], keep[-1]
                same_pos = sum(1 for i in range(1, min(len(a), len(b)))
                               if str(a[i]).strip() and str(a[i]) == str(b[i]))
                tail_empty = any(not str(x).strip() for x in b[1:])
                if same_pos >= 2 and tail_empty and len(b) >= 3:
                    keep = keep[:-1]
            s["rows"] = keep
    data["sections"] = _split_serial([s for s in (data.get("sections") or []) if not _is_prose(s)])
    return data


def _halves(image_path, tag, overlap=0.08):
    """把图上下切两块（带一点重叠），用于整页读不出东西时回退。"""
    from PIL import Image
    im = Image.open(image_path)
    w, h = im.size
    out = []
    tmp = os.path.join(CACHE, "_pages")
    os.makedirs(tmp, exist_ok=True)
    cuts = [(0, int(h * (0.5 + overlap))), (int(h * (0.5 - overlap)), h)]
    for i, (y0, y1) in enumerate(cuts):
        p = os.path.join(tmp, "%s_h%d.png" % (tag, i))
        im.crop((0, y0, w, y1)).save(p)
        out.append(p)
    return out


def _upscale(image_path, tag, min_side=900, factor=3):
    """小图（长边不足 min_side）先放大再送模型：小字号 ± 和角标会读丢。"""
    from PIL import Image
    im = Image.open(image_path)
    if max(im.size) >= min_side:
        return image_path
    tmp = os.path.join(CACHE, "_up")
    os.makedirs(tmp, exist_ok=True)
    p = os.path.join(tmp, "%s_x%d.png" % (tag, factor))
    im.convert("RGB").resize((im.width * factor, im.height * factor), Image.LANCZOS).save(p)
    return p


def log(rec):
    """每一次模型调用都留痕：看了哪张图、做了什么预处理、花了多少 token、读出几节。
    没有这份日志就没法回答“这张到底是怎么读出来的”。"""
    import time
    os.makedirs(LOGDIR, exist_ok=True)
    rec = dict(rec)
    rec["ts"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(os.path.join(LOGDIR, "read.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def read_page(image_path, tag, model=providers.MODEL_VL, force=False):
    fp = os.path.join(CACHE, tag + ".json")
    if os.path.exists(fp) and not force:
        return json.load(open(fp, encoding="utf-8"))
    data = None
    src = image_path
    for attempt in range(3):
        img = _upscale(src, tag)
        r = providers.vl_call(img, model=model, prompt=PROMPT, max_tokens=8192)
        log({"tag": tag, "model": model, "attempt": attempt + 1,
             "img": os.path.basename(src), "sent": os.path.basename(img),
             "pre": "upscale" if img != src else "as-is",
             "ok": r.get("ok"), "ms": r.get("ms"),
             "tokens": (r.get("usage") or {}).get("total_tokens")})
        if not r.get("ok"):
            continue
        data = _extract_json(r.get("text"))
        if data:
            break
    if not data:
        return {"ok": False, "reason": "bad_json", "raw": (r.get("text") or "")[:300]}
    data["ok"] = True
    data["usage"] = r.get("usage")
    # 原始输出单独存一份：整理规则以后改了要能重算，不能靠反复整理已整理的结果
    os.makedirs(CACHE, exist_ok=True)
    json.dump(data, open(os.path.join(CACHE, tag + ".raw.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    _post(data)
    data["post_v"] = POST_V
    _dedupe_sections(data)
    _merge_same(data)
    # 整页一节都没读出来：上下对半切开再读一次，合并结果
    if not data.get("sections") and not image_path.lower().endswith(".pdf"):
        merged = []
        for i, p in enumerate(_halves(image_path, tag)):
            sub = read_page(p, "%s_h%d" % (tag, i), model=model, force=True)
            merged.extend(sub.get("sections") or [])
        if merged:
            data["sections"] = merged
            data["split"] = True
            _post(data)
            _dedupe_overlap(data["sections"])
    os.makedirs(CACHE, exist_ok=True)
    json.dump(data, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    log({"tag": tag, "stage": "parsed", "post_v": POST_V,
         "secs": [[s.get("type"), len(s.get("rows") or [])] for s in data.get("sections") or []],
         "layout": data.get("layout") or []})
    return data


def _merge_same(data):
    """同一张表被读成两版（一版少行/少格）：按行首列对齐做并集，缺的行补进来，空格用另一版填。"""
    secs = data.get("sections") or []
    used = [False] * len(secs)
    out = []
    for i, a in enumerate(secs):
        if used[i]:
            continue
        ra = a.get("rows") or []
        for j in range(i + 1, len(secs)):
            b = secs[j]
            rb = b.get("rows") or []
            if used[j] or a.get("type") != b.get("type") == "matrix":
                continue
            pa, pb = a.get("paths") or [], b.get("paths") or []
            if not ra or not rb or not pa or not pb:
                continue
            if pa[0][:12] != pb[0][:12]:
                continue
            la = {str(r[0]).strip() for r in ra if str(r[0]).strip()}
            lb = {str(r[0]).strip() for r in rb if str(r[0]).strip()}
            if not la or not lb or (la - lb and lb - la):
                continue
            idx = {str(r[0]).strip(): r for r in rb}
            for r in ra:
                k = str(r[0]).strip()
                o = idx.get(k)
                if not o:
                    continue
                for c in range(1, min(len(r), len(o))):
                    if not str(r[c]).strip() and str(o[c]).strip():
                        r[c] = o[c]
            have = {str(r[0]).strip() for r in ra}
            for r in rb:
                if str(r[0]).strip() not in have:
                    ra.append(r)
            a["rows"] = ra
            used[j] = True
        out.append(a)
    data["sections"] = out


def _dedupe_sections(data):
    """同一页里同一张表被读了两遍（排版版 + 线性转写版、或 kv 重复）时节内完全相同的只留第一份。"""
    out, seen = [], set()
    for s in data.get("sections") or []:
        key = (s.get("type"), tuple(map(str, s.get("paths") or [])),
               tuple(tuple(map(str, r)) for r in (s.get("rows") or [])))
        if len(key[2]) >= 2 and key in seen:
            continue
        seen.add(key)
        out.append(s)
    data["sections"] = out


def _dedupe_overlap(sections):
    """切图半页有重叠：前一节末尾的几行会原样出现在下一节开头，按行首列对齐删掉。"""
    for i in range(len(sections) - 1):
        a, b = sections[i], sections[i + 1]
        ra, rb = a.get("rows") or [], b.get("rows") or []
        if not ra or not rb:
            continue
        best = 0
        for k in range(1, min(len(ra), len(rb)) + 1):
            tail = [str(r[0]).strip() for r in ra[-k:]]
            head = [str(r[0]).strip() for r in rb[:k]]
            if tail and tail == head:
                best = k
        if best:
            b["rows"] = rb[best:]


def _sig(data):
    """结构指纹：节数 + 每节的类型/行数/列路径数/标题。"""
    out = []
    for s in (data or {}).get("sections") or []:
        out.append((s.get("type"), len(s.get("rows") or []),
                    len(s.get("paths") or []), (s.get("caption") or "")[:20]))
    return out


def _lab_key(s):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(s or "").lower())


def _merge_forms(a, b):
    """表单页两版结果按“字段名”做并集：顺序跟 a，b 补 a 缺的字段和非空值。

    表单页单读最不稳（漏首行、长文本被拆成多行、值向右溢），挑“信息多的那份”救不回来；
    按字段名并集，才接近人读一遍再看一遍的效果。
    """
    sa = [s for s in a.get("sections") or [] if s.get("type") == "form"]
    sb = [s for s in b.get("sections") or [] if s.get("type") == "form"]
    if not sa or not sb:
        return 0
    n = 0
    for i, x in enumerate(sa):
        y = sb[i] if i < len(sb) else None
        if not y:
            continue
        ra, rb = x.get("rows") or [], y.get("rows") or []
        idx = {}
        for k, p in enumerate(ra):
            idx.setdefault(_lab_key(p[0]), k)
        for p in rb:
            k = _lab_key(p[0])
            if not k:
                continue
            if k in idx:
                t = ra[idx[k]]
                if not str(t[1]).strip() and str(p[1]).strip():
                    t[1] = p[1]
                    n += 1
            # 不在并集里追加：两版都可能把“内嵌子表的表头”当成字段，追加进来就是噪声。
            # 缺字段靠第三读兜底，不靠拼。
        x["rows"] = ra
        x["pairs"] = ra
        lv = x.get("levels") or []
        while len(lv) < len(ra):
            lv.append(0)
        x["levels"] = lv[:len(ra)]
    return n


def _mode_len(rows):
    from collections import Counter
    c = Counter(len(r) for r in rows if r)
    if not c:
        return 0, 0.0
    n, k = c.most_common(1)[0]
    return n, k / max(1, len(rows))


def _sec_fill(s):
    rows = s.get("rows") or []
    tot = sum(len(r) for r in rows)
    if not tot:
        return 0.0
    return sum(1 for r in rows for c in r if str(c).strip()) / tot


def _volume(x):
    """信息量 = (单节最大格子数, 全部有效节格子数之和)。

    有效 = 行长一致（众数覆盖 ≥60%）+ 格子填充率 ≥35%：
    整页被塞成 28 行 29 列、大半是空格的那种，再宽也不算信息。
    取“单节最大”在前：一页本来就只有一张表时，别被切成 12 段的小节骗过去。
    """
    best, tot = 0, 0
    for s in (x.get("sections") or []):
        rows = s.get("rows") or []
        n, k = _mode_len(rows)
        if n < 2 or k < 0.6 or _sec_fill(s) < 0.35:
            continue
        v = n * sum(1 for r in rows if len(r) == n)
        best = max(best, v)
        tot += v
    return (best, tot)


def fragmented(data):
    """一节只有一两行、这样的节又占多数 = 整块表被切碎了。"""
    secs = (data or {}).get("sections") or []
    if len(secs) < 4:
        return False
    small = sum(1 for s in secs if len(s.get("rows") or []) <= 1)
    return small / len(secs) >= 0.6


def read_hint(image_path, tag, hint, model=providers.MODEL_VL, force=True):
    """带“本页特别提示”重读一次：人和工具都会在第一遍读歪时凑近再看一眼。"""
    fp = os.path.join(CACHE, tag + ".json")
    if os.path.exists(fp) and not force:
        return json.load(open(fp, encoding="utf-8"))
    data = None
    src = _upscale(image_path, tag)
    for attempt in range(2):
        r = providers.vl_call(src, model=model, prompt=PROMPT + "\n\n本页特别注意：" + hint,
                              max_tokens=8192)
        log({"tag": tag, "stage": "hint", "hint": hint[:40], "attempt": attempt + 1,
             "ok": r.get("ok"), "ms": r.get("ms"),
             "tokens": (r.get("usage") or {}).get("total_tokens")})
        if r.get("ok"):
            data = _extract_json(r.get("text"))
            if data:
                break
    if not data:
        return {"ok": False, "sections": []}
    data["ok"] = True
    data["hint"] = hint
    data["usage"] = r.get("usage")
    json.dump(data, open(os.path.join(CACHE, tag + ".raw.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    _post(data)
    data["post_v"] = POST_V
    _dedupe_sections(data)
    _merge_same(data)
    json.dump(data, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return data


def read_twice(image_path, tag, model=providers.MODEL_VL, force=True):
    """同一页读两遍：表单页按字段名并集，其它按结构取“信息多”的那份。"""
    a = read_page(image_path, tag, model=model, force=force)
    b = read_page(image_path, tag + "_2", model=model, force=True)
    if not a.get("ok") or not b.get("ok"):
        return a if a.get("ok") else b, {"agree": False, "why": "one_failed"}
    sa, sb = _sig(a), _sig(b)

    merged = _merge_forms(a, b)
    if merged:
        sa = _sig(a)
        json.dump(a, open(os.path.join(CACHE, tag + ".json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    # 按“结构成立的信息量”挑，不按节数、也不按原始格子数：
    # 把一张表切成 12 个单行节，或者整页塞成 28 行 29 列，分数都不该高
    pick = a if (_volume(a), len(sa)) >= (_volume(b), len(sb)) else b
    info = {"agree": sa == sb, "a": sa, "b": sb,
            "vol": [_volume(a), _volume(b)],
            "picked": "a" if pick is a else "b", "form_merged": merged}
    # 两版都不像样（被切碎 / 没有一节结构成立）时补读第三遍：不稳定就多读一次，别硬挑
    if fragmented(pick) or _volume(pick)[0] == 0:
        c = read_page(image_path, tag + "_3", model=model, force=True)
        info["third"] = True
        info["vol"].append(_volume(c))
        if _volume(c) > _volume(pick):
            pick = c
            info["picked"] = "c"
            json.dump(pick, open(os.path.join(CACHE, tag + ".json"), "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
    if pick is b:
        json.dump({k: v for k, v in b.items() if k != "post_v"},
                  open(os.path.join(CACHE, tag + ".json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
    return pick, info


def summarize(data):
    if not data.get("ok"):
        return f"读取失败 {data.get('reason')}"
    out = []
    for s in data.get("sections") or []:
        cap = s.get("caption") or "(无标题)"
        rows = s.get("rows") or []
        heads = s.get("header") or []
        out.append(f"  [{s.get('type')}] {cap[:44]} | 表头{len(heads)}行 行{len(rows)} 列{len(rows[0]) if rows else 0}")
    return "\n".join(out)


def main():
    names = sys.argv[1:] or ["014.jpg"]
    for n in names:
        p = n if os.path.isabs(n) else os.path.join(FILES, n)
        if not os.path.exists(p):
            print(n, "文件不存在")
            continue
        for tag, img in page_images(p):
            d = read_page(img, tag)
            print(f"== {tag}")
            print(summarize(d))


if __name__ == "__main__":
    main()
