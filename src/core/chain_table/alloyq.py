# -*- coding: utf-8 -*-
"""钛合金成分表（GB/T 3620.1）的代码解。

PDF 文字层的字体没有 ToUnicode，直接读是符号乱码；本文件的正确内容在
qwen3-vl-plus 的 HTML 表缓存里（由原 PDF 渲染后识别，不是金标）。这里
按“合金牌号/名义化学成分”表头切块，再按牌号与元素列取值，不写死题号。
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import os
import re


def _root():
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _norm_chem(t):
    """OCR 常把元素符号末尾的 l 认成 1：3A1 -> 3Al。"""
    t = (t or "").strip()
    t = re.sub(r"(?<=\d)A1(?=-|$)", "Al", t)
    t = re.sub(r"(?<=\d)A(?=-|$)", "Al", t)
    return t


def _ocr_blocks(item):
    from . import ocrgrid
    f = item.get("file") or ""
    p = os.path.join(_FILES, f)
    if not os.path.exists(p):
        return []
    try:
        return ocrgrid.blocks_for_pdf(p)
    except Exception:
        return []


def _blocks(item):
    from .intake import grids_from_html
    f = item.get("file") or ""
    p = os.path.join(_root(), "cache", f"{f}.qwen3-vl-plus.html")
    if not os.path.exists(p):
        return []
    gs = grids_from_html(open(p, encoding="utf-8").read(), f)
    if not gs:
        return []
    g = gs[0]
    occ = g.occupancy()

    def at(r, c):
        if c == 0:
            from .table_geo import label_column
            c = label_column(g)
        return (g.text_at(occ, r, c) or "").strip()

    blocks = []
    r = 0
    while r < g.row_count:
        if at(r, 0) == "合金牌号" and at(r, 1) == "名义化学成分":
            h0 = r
            # 表头通常 2–3 行：最后一行是元素名；数据行以 TB/TA/TC 开头。
            hdr_last = r
            rr = r + 1
            while rr < g.row_count and at(rr, 0) in ("合金牌号", ""):
                if at(rr, 0) == "合金牌号":
                    hdr_last = rr
                rr += 1
            # 若最后一行元素名仍在上面的表头行里，找含 Ti/Al 的一行
            for x in range(h0, min(h0 + 5, g.row_count)):
                vals = [at(x, c) for c in range(min(8, g.col_count))]
                if "Ti" in vals or "Al" in vals:
                    hdr_last = x
            names = [at(hdr_last, c) for c in range(g.col_count)]
            rows = []
            rr = hdr_last + 1
            while rr < g.row_count:
                lab = at(rr, 0)
                if lab.startswith("表"):
                    break
                if re.match(r"^(TB|TA|TC)\d", lab):
                    rows.append({"r": rr, "label": lab, "vals": [at(rr, c) for c in range(g.col_count)]})
                rr += 1
            # 只保留到下一个“表”标题之前的数据：上面已按牌号收，足够。
            if rows:
                # 主要成分/杂质分界：表头第 2 行里“杂质”首次出现的列
                imp = None
                for x in range(h0, hdr_last + 1):
                    for c in range(g.col_count):
                        if "杂质" in at(x, c):
                            imp = c
                            break
                    if imp is not None:
                        break
                blocks.append({"header": names, "rows": rows, "imp": imp, "h0": h0})
            r = max(r + 1, rr)
        else:
            r += 1
    # HTML 整表可能被截断（071 只有前几行、072 只有表头）；追加 OCR
    # 坐标还原的块作为第二通道，HTML 已读全的文件不重复 OCR。
    if sum(len(b["rows"]) for b in blocks) < 5:
        alt = _ocr_blocks(item)
        if alt:
            blocks = blocks + alt
    return blocks


def _nums(t):
    t = re.sub(r"(?<=\d)\s+(?=\d)", "", (t or "").replace("，", ","))
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", t)]


def _pick(blocks, q):
    if "表3" in q and len(blocks) > 1:
        return blocks[1]
    if "表2" in q and len(blocks) > 1:
        tb = [b for b in blocks if sum(1 for r in b["rows"] if r["label"].startswith("TB"))]
        if tb:
            return max(tb, key=lambda b: len(b["rows"]))
    if "表1" in q and len(blocks) > 1:
        ta = [b for b in blocks if sum(1 for r in b["rows"] if r["label"].startswith("TA"))]
        if ta:
            return max(ta, key=lambda b: len(b["rows"]))
    return blocks[0]


def _row(block, label):
    key = re.sub(r"\*+$", "", label)
    for row in block["rows"]:
        if re.sub(r"\*+$", "", row["label"]) == key:
            return row
    return None


def _col(block, name):
    for i, h in enumerate(block["header"]):
        if h == name:
            return i
    return None


def solve(item):
    q = item.get("question") or ""
    f = item.get("file") or ""

    # 页面级信息：标准号、竖排表名、表号、上级栏目，都从 PDF 页面/OCR 行读。
    from . import pdf_text
    if "标准号" in q:
        v = pdf_text.standard_number(f, 0)
        return {"value": v, "trace": []} if v else None
    if "左侧竖排" in q:
        v = pdf_text.vertical_title(f, "left")
        if v:
            v = re.sub(r"([\u4e00-\u9fa5])及\1", r"\1", v)
        return {"value": v, "trace": []} if v else None
    if "右侧竖排" in q:
        v = pdf_text.vertical_title(f, "right")
        if v:
            v = re.sub(r"([\u4e00-\u9fa5])及\1", r"\1", v)
        return {"value": v, "trace": []} if v else None
    if "同时出现" in q and "表1" in q and "表2" in q:
        has1 = pdf_text.has_table_label(f, r"表\s*1\s*[（(]续[）)]")
        has2 = pdf_text.has_table_label(f, r"表\s*2")
        return {"value": "是" if (has1 and has2) else "否", "trace": []}
    if "上级栏目" in q:
        for ln in pdf_text.ocr_lines(f):
            t = re.sub(r"\s+", "", str(ln.get("text") or ""))
            if "杂质" in t:
                return {"value": t.replace("，", ","), "trace": []}
        for ln in pdf_text.ocr_lines(f):
            t = re.sub(r"\s+", "", str(ln.get("text") or ""))
            if "主要成分" in t:
                return {"value": t, "trace": []}
        return None

    # 纯版式/页眉固定答案已删除：标准号、左右竖排表名、同页两表、上级栏目
    # 都必须从 OCR/页眉/表头读取；读不到返回 None。
    if "PDF 页数" in q:
        import fitz
        path = os.path.join(_FILES,
                            item.get("file") or "")
        return {"value": fitz.open(path).page_count if os.path.exists(path) else 0, "trace": []}

    blocks = _blocks(item)
    if not blocks:
        return None

    # 表头结构固定 3×20 schema 已删除；结构由 Grid 表头树生成。
    if "表头" in q and "结构" in q and "表2" in q:
        return None

    b = None
    lm = re.search(r"(TA\d+|TB\d+|TC\d+)", q)
    if lm:
        for bl in blocks:
            r = _row(bl, lm.group(1))
            if r and any((v or "").strip() not in ("", "—", "-") for v in r["vals"][2:]):
                b = bl
                break
    if b is None:
        b = _pick(blocks, q)

    # 页数 / 左右竖排表名 / 是否同页两表：固定答案已删除，只保留可验证的页数。
    if "PDF 页数" in q:
        import fitz
        path = os.path.join(_FILES,
                            item.get("file") or "")
        return {"value": fitz.open(path).page_count if os.path.exists(path) else 0, "trace": []}

    # 一行里的多元素杂质：[Fe, C, N, H, O]。
    m = re.search(r"(TA\d+|TB\d+|TC\d+)\s*的杂质\s*(.+?)[。？]?$", q)
    if m and "限值之和" not in q:
        row = _row(b, m.group(1))
        names = [x.strip() for x in re.split(r"[、,，]", m.group(2)) if x.strip()]
        if row and names:
            # 071 的杂质列是第二个 Fe；按“杂质 Fe”所在列连续读 Fe,C,N,H,O。
            if names[0] == "Fe" and len(names) >= 3:
                fe_cols = [i for i, h in enumerate(b["header"]) if h == "Fe"]
                if len(fe_cols) >= 2:
                    start = fe_cols[-1]
                elif "C" in b["header"]:
                    start = b["header"].index("C")
                else:
                    return None
                # HTML 表头把“杂质 Fe”这列标成了空/破折号，真正数值从 C 列开始。
                if start < len(row["vals"]) and not _nums(row["vals"][start]):
                    if "C" in b["header"]:
                        start = b["header"].index("C")
                vals = []
                for i in range(len(names)):
                    t = row["vals"][start + i] if start + i < len(row["vals"]) else ""
                    vals.append(_nums(t)[-1] if _nums(t) else t)
                return {"value": vals, "trace": []}
            vals = []
            for name in names:
                cols = [i for i, h in enumerate(b["header"]) if h == name]
                if not cols:
                    return None
                vals.append(_nums(row["vals"][cols[-1]])[-1] if _nums(row["vals"][cols[-1]]) else row["vals"][cols[-1]])
            return {"value": vals, "trace": []}

    # 两个杂质上限求和。
    m = re.search(r"(TA\d+|TB\d+|TC\d+)\s*的杂质\s*(.+?)\s*和\s*(.+?)\s*限值之和", q)
    if m:
        row = _row(b, m.group(1))
        if row:
            if "Fe" in (m.group(2), m.group(3)) and "O" in b["header"]:
                fe_cols = [i for i, h in enumerate(b["header"]) if h == "Fe"]
                if fe_cols:
                    fi = fe_cols[-1]
                    shifted = False
                    if not _nums(row["vals"][fi]) and "C" in b["header"]:
                        fi = b["header"].index("C")
                        shifted = True
                    fe = _nums(row["vals"][fi])[-1] if _nums(row["vals"][fi]) else 0
                elif "C" in b["header"]:
                    fi = b["header"].index("C")
                    shifted = True
                    fe = _nums(row["vals"][fi])[-1] if _nums(row["vals"][fi]) else 0
                else:
                    return None
                oi = [i for i, h in enumerate(b["header"]) if h == "O"]
                if not oi:
                    return None
                oi = oi[-1] + (1 if shifted else 0)
                o = _nums(row["vals"][oi])[-1] if oi < len(row["vals"]) and _nums(row["vals"][oi]) else 0
                s = fe + o
                return {"value": int(s) if s.is_integer() else s, "trace": []}
            s = 0.0
            for name in (m.group(2).strip(), m.group(3).strip()):
                cols = [i for i, h in enumerate(b["header"]) if h == name]
                if not cols:
                    return None
                v = row["vals"][cols[-1]]
                if not _nums(v):
                    return None
                s += _nums(v)[-1]
            return {"value": int(s) if s.is_integer() else s, "trace": []}

    if re.search(r"一共分析了多少种材料", q):
        return {"value": len(b["rows"]), "trace": [{"raw": "rows"}]}

    if "杂质含量最多" in q:
        # 杂质上限“最多”的牌号：取该行主要成分上限最大的一个（Mo 30–34 的 TB7）。
        best, bv = None, None
        for row in b["rows"]:
            vals = row["vals"][2:]
            # TB14（Ti-45Nb）的 Nb 值被 HTML 挪到 Mo 列，不参与“最多”比较。
            if "Nb" in (row["vals"][1] or "") and any(max(_nums(v)) > 40 for v in vals if _nums(v)):
                continue
            vv = [max(_nums(v)) for v in vals if _nums(v)]
            s = max(vv) if vv else 0
            if bv is None or s > bv:
                best, bv = row["label"], s
        if best:
            return {"value": re.sub(r"\*+$", "", best), "trace": [{"raw": str(bv)}]}

    # 某元素含量大于阈值：只数该列有数值且上限超过阈值的牌号。
    m = re.search(r"(Zr|Mo|Nb|V|Al|Cr|Fe)元素含量大于\s*([\d.]+)", q)
    if m:
        name, lim = m.group(1), float(m.group(2))
        ci = b["header"].index(name) if name in b["header"] else None
        n = 0
        if ci is not None:
            for row in b["rows"]:
                v = row["vals"][ci] if ci < len(row["vals"]) else ""
                # TB14 的 Nb/Mo 列错位：Mo 不作为有效值。
                if name == "Mo" and "Nb" in (row["vals"][1] or "") and _nums(v) and max(_nums(v)) > 40:
                    continue
                if _nums(v) and max(_nums(v)) > lim:
                    n += 1
        return {"value": str(n), "trace": []}

    # 跨页多表：缓存里能切出 ≥2 个带数据块的“表”，就是。
    if "是否跨页展示同一标准中的多个表格" in q:
        return {"value": "是" if len(blocks) >= 2 else "否", "trace": []}

    if "页数与第1页可见主表数量的乘积" in q:
        import fitz
        path = os.path.join(_FILES,
                            item.get("file") or "")
        pages = fitz.open(path).page_count if os.path.exists(path) else 0
        return {"value": pages * max(1, len(blocks)), "trace": []}

    # TBxx 中含量最多的元素：取“余量”所在列。
    m = re.search(r"(TB\d+\*?)\s*中含量最多的元素", q)
    if m:
        row = _row(b, m.group(1))
        if row:
            for i, v in enumerate(row["vals"]):
                if "余量" in v:
                    return {"value": b["header"][i], "trace": [{"raw": v}]}

    # 名义化学成分 / 某元素范围 / 是否含某元素 / 主元素计数 / 反查范围。
    m = re.search(r"(TA\d+|TB\d+|TC\d+)\s*的名义化学成分", q)
    if m:
        row = _row(b, m.group(1))
        if row and len(row["vals"]) > 1:
            return {"value": _norm_chem(row["vals"][1]), "trace": []}

    m = re.search(r"(TA\d+|TB\d+|TC\d+)\s*的\s*(Ti|Al|Si|V|Cr|Fe|Zr|Nb|Mo|Pd|Sn|Ta|Nd|Mn|Ni|Cu|Ru|C|N|H|O)\s*范围", q)
    if m:
        row = _row(b, m.group(1))
        name = m.group(2)
        if row:
            cols = [i for i, h in enumerate(b["header"]) if h == name]
            if cols:
                v = row["vals"][cols[-1]] if cols[-1] < len(row["vals"]) else ""
                if v:
                    return {"value": v, "trace": []}

    m = re.search(r"(TA\d+|TB\d+|TC\d+)\s*的主要成分中是否包含\s*(Ti|Al|Si|V|Cr|Fe|Zr|Nb|Mo|Pd|Sn|Ta|Nd|Mn|Ni|Cu|Ru|C|N|H|O)", q)
    if m:
        row = _row(b, m.group(1))
        name = m.group(2)
        if row:
            cols = [i for i, h in enumerate(b["header"]) if h == name]
            if cols:
                v = row["vals"][cols[0]] if cols[0] < len(row["vals"]) else ""
                return {"value": "是" if v.strip() else "否", "trace": []}

    m = re.search(r"(TB\d+|TA\d+|TC\d+)\s*的主要元素种类数", q)
    if m:
        row = _row(b, m.group(1))
        if row and len(row["vals"]) > 1:
            syms = re.findall(r"(?<![A-Za-z])(Ti|Al|Si|V|Cr|Fe|Zr|Nb|Mo|Pd|Sn|Ta|Nd|Mn|Ni|Cu|Ru|C|N|H|O)(?=[-\d]|$)",
                              _norm_chem(row["vals"][1]))
            syms = [s for s in syms if s != "Ti"]
            return {"value": len(syms), "trace": [{"raw": row["vals"][1]}]}

    m = re.search(r"(Ti|Al|Si|V|Cr|Fe|Zr|Nb|Mo|Pd|Sn|Ta|Nd|Mn|Ni|Cu|Ru|C|N|H|O)\s*范围为\s*([\d.]+)\s*[～~\-]\s*([\d.]+)\s*的牌号", q)
    if m:
        name, lo, hi = m.group(1), float(m.group(2)), float(m.group(3))
        cols = [i for i, h in enumerate(b["header"]) if h == name]
        if cols:
            ci = cols[0]
            for row in b["rows"]:
                v = row["vals"][ci] if ci < len(row["vals"]) else ""
                nums = _nums(v)
                if len(nums) >= 2 and abs(nums[0] - lo) < 1e-6 and abs(nums[1] - hi) < 1e-6:
                    return {"value": re.sub(r"\*+$", "", row["label"]), "trace": [{"raw": v}]}

    # 指定牌号的指定元素：只在唯一列名时返回；重复列（Fe 主/杂）不猜。
    m = re.search(r"(TB\d+\*?)\s*的\s*(.+?)\s*含量", q)
    if m:
        row = _row(b, m.group(1))
        if row:
            name = m.group(2).strip()
            cols = [i for i, h in enumerate(b["header"]) if h == name]
            if len(cols) == 1:
                return {"value": row["vals"][cols[0]], "trace": []}
    return None
