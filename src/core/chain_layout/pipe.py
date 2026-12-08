# -*- coding: utf-8 -*-
"""固定流程：读一遍 → 代码查四类硬错 → 只把出错的那一块/那一行裁出来重抄 → 按坐标贴回去。

为什么不再靠提示词：
  054 凭规则 24 写明了“一格上下两个值要各占一行”，照样把 5% 读成 2%；规则 30 写明“占位符要保留”，
  045 首行照样把 "-" 读成重复值。规则是声明，模型按概率遵守，靠不住。
  所以改成：判断全部由代码做（行宽、行数、相邻重复、表单嫌疑），模型只承担“照抄这一小块”，
  问题从“看懂整页”退化成“认字”，这一步它几乎不会错。

四个检测器（纯代码，不问模型）：
  W  行宽不足：matrix 每行必须是 列数+1，短的补不回来（补了也是错位）→ 该行重抄
  R  行数塌了：节的行数 < 该块像素文字行数的一半 → 整块重抄
  D  相邻两行值完全相同，且两行之间有横线 → 父子行被复制，两行都重抄
  F  表单嫌疑：matrix、行数 ≤4、最宽 ≥6 列、多数格是短标签 → 该块按表单重抄

用法：
  python -m solver.pipe 057 045 054 047        # 跑并写 cache/read/<tag>.pipe.json
  python -m solver.pipe 057 --write            # 顺便覆盖回 <tag>.json（先备份）
"""
import os
import re
import sys
import json
import shutil

from PIL import Image

from ..shared import providers
from . import read_spec
from . import layout
from . import measure
from ..shared import geom
from . import rowflow
from . import axisflow
from . import headflow
from . import pdfgrid

CACHE = read_spec.CACHE
FILES = read_spec.FILES
MAX_ROUND = 2

P_ROW = """只做一件事：照抄图中这一行的每一个格子。
按从左到右输出 JSON 数组，一个格子一个字符串。合并格照抄它覆盖到的文字；空着的格子给空字符串 ""；
原文里的 "-" "—" "/" 是内容，照抄。不要合并相邻格，不要补内容，不要解释，只输出数组。"""

P_ROWS = """只做一件事：照抄图中这张表的每一行。
输出 JSON 数组的数组，每行从左到右一个格子一个字符串，空着的格子给 ""，原文的 "-" 照抄。
不要合并单元格，不要补空行，不要解释，只输出数组。"""

P_CELL = """只做一件事：照抄裁剪图中这一个格子的文字。
输出 JSON 数组，只有一个字符串；格子空白就输出 [""]。不要读取相邻行或相邻列，不要补值，不要解释。"""

P_COL = """只做一件事：按物理行从上到下照抄这一窄列。
输出 JSON 数组，每行一个字符串，空行给空字符串。不要把上下两行合并，不要读取其他列，不要解释。"""

P_FORM = """只做一件事：照抄图中这块表单。
这是表单：左侧是字段名、右侧是值，一行里可能并排 2~4 组"字段名|值"。
按行输出 JSON 数组的数组，每行是 ["字段名","值","字段名","值",…]，字段名照抄原文，空格子给 ""。
不要合并行，不要补空行，不要解释，只输出数组。"""


OS_ON = True   # 整页 OCR 旁路（缺口 I/L）。回归时可置 False 省调用


def _ask(prompt, img, tag, stage, max_tokens=2048):
    r = providers.vl_call(img, prompt=prompt, max_tokens=max_tokens)
    text = r.get("text") or ""
    read_spec.log({"tag": tag, "stage": "pipe:" + stage, "ok": r.get("ok"),
                   "ms": r.get("ms"), "tokens": (r.get("usage") or {}).get("total_tokens")})
    if not r.get("ok"):
        return None
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    i, j = text.find("["), text.rfind("]")
    if i < 0 or j <= i:
        return None
    try:
        return json.loads(text[i:j + 1])
    except Exception:
        return None


def _words_lines(words, tol=3.0):
    """按 y 聚成文字行，行内按 x 排序。"""
    ws = sorted(words, key=lambda w: (w[1], w[0]))
    lines, cur = [], []
    for w in ws:
        if cur and abs(w[1] - cur[-1][1]) <= tol:
            cur.append(w)
        else:
            if cur:
                lines.append(sorted(cur, key=lambda x: x[0]))
            cur = [w]
    if cur:
        lines.append(sorted(cur, key=lambda x: x[0]))
    return lines


def _split_cells(line, gap=9.0):
    """行内按字间距切格。"""
    out, buf = [], [line[0]]
    for w in line[1:]:
        if w[0] - buf[-1][2] > gap:
            out.append(buf)
            buf = [w]
        else:
            buf.append(w)
    out.append(buf)
    return [" ".join(w[4] for w in cell).strip() for cell in out]


def _pdf_head_cells(path, sec, im):
    """表头单元格文本：先信矢量线切出的表头块，可疑则改用“抬头扫描”。"""
    try:
        import fitz as _fz
        pg = _fz.open(path)[0]
        body = set()
        for r in (sec.get("rows") or []):
            for v in r:
                if isinstance(v, str) and v.strip():
                    body.add(v.strip())
        cell0_ok = lambda c: bool(str(c).strip()) and str(c).strip() not in body

        # 证据 0：_header_assembly 暂未启用（见 docs 第十节）
        # 证据 1：矢量线表头块，用标题纵坐标守卫
        hc = pdfgrid.header_cells(path)
        cap = re.sub(r"[^0-9A-Za-z]", "", str(sec.get("caption") or ""))[:14].lower()
        y_cap = None
        if cap:
            for ln in _words_lines(pdfgrid._words(pg)):
                s_ = re.sub(r"[^0-9A-Za-z]", "", " ".join(w[4] for w in ln)).lower()
                if cap[:10] in s_:
                    y_cap = ln[0][1]
                    break
        cand = [tb for tb in hc
                if (y_cap is None or 0 <= tb["y0"] - y_cap <= 0.05 * pg.rect.height)
                and cell0_ok(tb["cells"][0])]
        if cand:
            cand.sort(key=lambda tb: tb["y0"])
            return list(cand[0]["cells"])

        # 证据 2：抬头扫描——第一条数据行上方那行字（纵向合并同一视觉行）按字间距切格
        lines = _words_lines(pdfgrid._words(pg))
        first_y = None
        for ln in lines:
            hit = sum(1 for w in ln if w[4].strip() in body)
            if hit >= 2:
                first_y = ln[0][1]
                break
        if first_y is None:
            return []
        above = [ln for ln in lines if 0 < first_y - ln[0][1] <= 20]
        if not above:
            return []
        y_top = max(ln[0][1] for ln in above)
        merged = [w for ln in above if y_top - ln[0][1] <= 8 for w in ln]
        merged.sort(key=lambda w: w[0])
        gaps = sorted(merged[i + 1][0] - merged[i][2] for i in range(len(merged) - 1))
        med = gaps[len(gaps) // 2] if gaps else 4.0
        cells = [c for c in _split_cells(merged, gap=max(med * 1.8, 5.0)) if c]
        if sum(1 for c in cells if c in body) >= max(1, len(cells) // 2):
            return []
        return cells
    except Exception:
        return []


def _line_cells(ln, min_gap=5.0, k=2.2):
    """一行里的词按字间距切成格，返回 [(x0, x1, y, text)]。"""
    ws = sorted(ln, key=lambda w: w[0])
    if not ws:
        return []
    gaps = sorted(ws[i + 1][0] - ws[i][2] for i in range(len(ws) - 1))
    med = gaps[len(gaps) // 2] if gaps else 4.0
    cut = max(med * k, min_gap)
    out, cur = [], [ws[0]]
    for w in ws[1:]:
        if w[0] - cur[-1][2] >= cut:
            out.append(cur)
            cur = [w]
        else:
            cur.append(w)
    out.append(cur)
    res = []
    for g in out:
        txt = " ".join(x[4] for x in g).strip()
        if txt:
            res.append((g[0][0], max(x[2] for x in g), g[0][1], txt))
    return res


def _header_assembly(path, sec, max_up=44.0, frac=0.62):
    """多行表头纵向拼装成列名：种子列 + 中心点归属。"""
    try:
        import fitz as _fz
        pg = _fz.open(path)[0]
        words = pdfgrid._words(pg)
        body = set()
        for r in (sec.get("rows") or []):
            for v in r:
                if isinstance(v, str) and v.strip():
                    body.add(v.strip())
        lines = _words_lines(words)
        first_y = None
        for ln in lines:
            if sum(1 for w in ln if w[4].strip() in body) >= 2:
                first_y = ln[0][1]
                break
        if first_y is None:
            return []
        up = [ln for ln in lines if 0 < first_y - ln[0][1] <= max_up]
        if not up:
            return []
        per = [_line_cells(ln) for ln in up]
        per = [p for p in per if p]
        if not per:
            return []
        per.sort(key=lambda p: -len(p))
        seed = per[0]
        bands = [{"cx": (c[0] + c[1]) / 2.0, "items": [c]} for c in seed]
        for p in per[1:]:
            for c in p:
                cx = (c[0] + c[1]) / 2.0
                k, best = None, 1e9
                for bi, b in enumerate(bands):
                    dist = abs(cx - b["cx"])
                    if dist < best:
                        best, k = dist, bi
                # 归属容差 = 相邻列间距的一定比例，避免跨列粘连
                nb = min((abs(bands[k]["cx"] - bands[o]["cx"])
                          for o in range(len(bands)) if o != k), default=1e9)
                if k is not None and best <= max(frac * nb, 6.0):
                    bands[k]["items"].append(c)
                else:
                    bands.append({"cx": cx, "items": [c]})
        bands.sort(key=lambda b: b["cx"])
        from collections import Counter as _C
        cnt = _C()
        for b in bands:
            for c in b["items"]:
                cnt[c[3]] += 1
        names = []
        for b in bands:
            keep = [c for c in b["items"]
                    if not (cnt[c[3]] >= 2 and len(b["items"]) > 1 and len(c[3]) <= 8)]
            if not keep:
                keep = b["items"]
            keep.sort(key=lambda c: c[2])
            names.append(" ".join(c[3] for c in keep).strip())
        if sum(1 for n in names if n) < 2:
            return []
        return names
    except Exception:
        return []


def _left_head_text(path, sec, maxw=90.0, maxlines=2):
    """表头区域最左边的文字（用来补首列名）。"""
    try:
        import fitz as _fz
        pg = _fz.open(path)[0]
        words = pdfgrid._words(pg)
        body = set()
        for r in (sec.get("rows") or []):
            for v in r:
                if isinstance(v, str) and v.strip():
                    body.add(v.strip())
        lines = _words_lines(words)
        first_y = None
        for ln in lines:
            if sum(1 for w in ln if w[4].strip() in body) >= 2:
                first_y = ln[0][1]
                break
        if first_y is None:
            return ""
        head = [w for w in words if first_y - 30 <= w[1] < first_y - 1]
        if not head:
            return ""
        x0 = min(w[0] for w in head)
        left = [w for w in head if w[0] <= x0 + maxw]
        left.sort(key=lambda w: (w[1], w[0]))
        txt = " ".join(w[4] for w in left).strip()
        return txt[:40]
    except Exception:
        return ""


def _tidy_columns(sec, path=None):
    """去相邻重名、去多余空名、补首列名。"""
    cols = sec.get("columns") or []
    w = headflow.width_of(sec)
    # 1) 相邻重名去重
    i = 1
    while i < len(cols):
        a = (cols[i - 1].get("path") or [""])[-1]
        b = (cols[i].get("path") or [""])[-1]
        if a and a == b:
            cols.pop(i)
            continue
        i += 1
    # 2) 列数多于行宽：先丢空名，再从左边丢
    while len(cols) > w and cols:
        idx = None
        for k, c in enumerate(cols):
            if not (c.get("path") or [""])[-1]:
                idx = k
                break
        cols.pop(idx if idx is not None else 0)
    # 3) 行宽多于列名：左侧补空槽
    while len(cols) < w:
        cols.insert(0, {"path": [""], "width": 1})
    # 4) 首列空名 → 用 PDF 表头最左文字补
    # (4) 首列补名暂不启用：实测会把整行名字带偏
    sec["columns"] = cols
    return sec


def _strip_marks(sec):
    """去掉文本格开头的项目符号（_ - — · •），数值不动。"""
    n = 0
    for r in (sec.get("rows") or []):
        for k, v in enumerate(r):
            if not isinstance(v, str):
                continue
            s = v.strip()
            if not s or len(s) < 2:
                continue
            if s[0] in "_-—–·•" and not s[1].isdigit() and s[1] not in ".":
                r[k] = s[1:].strip()
                n += 1
    return n


def _header_assembly(path, sec, max_up=44.0):
    """多行表头纵向拼装成列名。"""
    try:
        import fitz as _fz
        pg = _fz.open(path)[0]
        words = pdfgrid._words(pg)
        body = set()
        for r in (sec.get("rows") or []):
            for v in r:
                if isinstance(v, str) and v.strip():
                    body.add(v.strip())
        lines = _words_lines(words)
        first_y = None
        for ln in lines:
            if sum(1 for w in ln if w[4].strip() in body) >= 2:
                first_y = ln[0][1]
                break
        if first_y is None:
            return []
        up = [ln for ln in lines if 0 < first_y - ln[0][1] <= max_up]
        if not up:
            return []
        cells = []
        for ln in up:
            cells.extend(_line_cells(ln))
        if len(cells) < 2:
            return []
        # 2) 按 x 区间重叠纵向拼列
        cells.sort(key=lambda c: c[0])
        bands = [[cells[0]]]
        for c in cells[1:]:
            if c[0] <= max(x[1] for x in bands[-1]) + 1.5:
                bands[-1].append(c)
            else:
                bands.append([c])
        # 3) 跨列重复的短词 = 子表头，丢
        from collections import Counter as _C
        cnt = _C()
        for b in bands:
            for c in b:
                cnt[c[3]] += 1
        names = []
        for b in bands:
            keep = [c for c in b if not (cnt[c[3]] >= 2 and len(b) > 1 and len(c[3]) <= 8)]
            if not keep:
                keep = b
            keep.sort(key=lambda c: c[2])
            names.append(" ".join(c[3] for c in keep).strip())
        if sum(1 for n in names if n) < 2:
            return []
        return names
    except Exception:
        return []


def _header_by_bands(path, sec, pad=26.0):
    """列位由数据行推（数值右缘 + 文字左缘），表头字按列带归位。

    表头常"一格折成两行"（Benchmark / (Metric)），按行切格必然切错；
    按列位归位就没事——只要字落在这一列的范围里，上下几行都算这一列的名字。
    """
    try:
        import fitz as _fz
        from . import wireless as _wl
        pg = _fz.open(path)[0]
        words = pdfgrid._words(pg)
        body = set()
        for r in (sec.get("rows") or []):
            for v in r:
                if isinstance(v, str) and v.strip():
                    body.add(v.strip())
        lines = _words_lines(words)
        first_y = None
        for ln in lines:
            if sum(1 for w in ln if w[4].strip() in body) >= 2:
                first_y = ln[0][1]
                break
        if first_y is None:
            return []
        data = [w for w in words if w[1] >= first_y - 2]
        head = [w for w in words if first_y - pad <= w[1] < first_y - 1]
        if not data or not head:
            return []
        nums = _wl._num_anchors(data)
        texts = _wl._text_anchors(data, right_of=(nums[0] - 4) if nums else 0, min_w=1.0, need=4)
        anchors = [a for a, _ in _wl._merge_anchors(nums, texts, gap=14.0)]
        if len(anchors) < 2:
            return []
        # 列带边界 = 相邻列位的中点
        edges = [0.0]
        for k in range(len(anchors) - 1):
            edges.append((anchors[k] + anchors[k + 1]) / 2.0)
        edges.append(1e9)
        buckets = [[] for _ in anchors]
        for w in head:
            cx = (w[0] + w[2]) / 2.0
            for k in range(len(anchors)):
                if edges[k] <= cx < edges[k + 1]:
                    buckets[k].append(w)
                    break
        cells = []
        for bk in buckets:
            bk.sort(key=lambda w: (w[1], w[0]))
            cells.append(" ".join(w[4] for w in bk).strip())
        if sum(1 for c in cells if c) < 2:
            return []
        return cells
    except Exception:
        return []


def _block_of(sec, blocks, used, w, h):
    """节 ↔ 版面块：先按标题，再按行数接近，最后按顺序。返回原图像素 bbox。"""
    cap = layout._norm(sec.get("caption"))
    nr = len(sec.get("rows") or [])
    cands = [b for i, b in enumerate(blocks) if not used[i]]
    for b in cands:
        if cap and cap in layout._norm(b.get("caption")):
            used[blocks.index(b)] = True
            return layout._abs(b["bbox"], w, h)
    best, gap = None, 10 ** 9
    for b in cands:
        g = abs(int(b.get("rows") or 0) - nr)
        if g < gap:
            best, gap = b, g
    if best is not None:
        used[blocks.index(best)] = True
        return layout._abs(best["bbox"], w, h)
    return [0, 0, w, h]


def _row_boxes(path, bbox, n):
    """把 n 行落到原图 y 区间：优先用线框行带，其次文字行，最后等分。"""
    try:
        g = measure.grid(path, bbox)
        rb = g.get("rows") or []
    except Exception:
        rb = []
    if n <= 0:
        return []
    if len(rb) >= n and len(rb) - n <= 2:
        off = len(rb) - n
        return [[bbox[0], rb[i + off][0], bbox[2], rb[i + off][1]] for i in range(n)]
    try:
        tb = measure.row_bands(path, bbox)
    except Exception:
        tb = []
    if len(tb) == n:
        return [[bbox[0], a, bbox[2], b] for a, b in tb]
    y0, y1 = bbox[1], bbox[3]
    step = max(1, (y1 - y0) / max(1, n))
    return [[bbox[0], int(y0 + i * step), bbox[2], int(y0 + (i + 1) * step)] for i in range(n)]


def _short_rows(sec):
    w = len(sec.get("paths") or []) + 1 if sec.get("paths") else 0
    if not w:
        return []
    return [i for i, r in enumerate(sec.get("rows") or []) if len(r) < w]


def _dup_pairs(sec):
    rows = sec.get("rows") or []
    out = []
    for i in range(1, len(rows)):
        a, b = rows[i - 1], rows[i]
        if len(a) < 3 or len(a) != len(b):
            continue
        vals = [str(x).strip() for x in a[1:]]
        if not any(vals):
            continue
        if [str(x).strip() for x in b[1:]] == vals:
            out.append(i - 1)
    return out


def _form_suspect(sec):
    rows = sec.get("rows") or []
    if str(sec.get("type")) != "matrix" or not rows:
        return False
    if sec.get("paths"):  # 有列头 = 真矩阵，不许当表单
        return False
    width = max(len(r) for r in rows)
    if len(rows) > 5 or len(rows) < 2 or width < 4:
        return False
    cells = [str(x).strip() for r in rows for x in r if str(x).strip()]
    if not cells:
        return False
    short = sum(1 for c in cells if len(c) <= 12 and not re.fullmatch(r"[\d.,%\-]+", c))
    return short / len(cells) >= 0.6


def _pattern_dup(sec):
    """同一行相邻两列值完全相同、且这两列在别的行里是占位符 '-'：多半是把 "-" 抄成了重复值。"""
    rows = sec.get("rows") or []
    if len(rows) < 3:
        return []
    hits = []
    ncol = min(len(r) for r in rows)
    for c in range(1, ncol - 1):
        col = [str(r[c]).strip() for r in rows if c < len(r)]
        dashes = sum(1 for v in col if v in ("-", "—", "/", "N/A"))
        if dashes == 0:
            continue
        for i, r in enumerate(rows):
            if c + 1 < len(r) and str(r[c]).strip() and str(r[c]).strip() == str(r[c + 1]).strip():
                hits.append(i)
    return sorted(set(hits))


def detect(path, tag, data, blocks):
    """代码侧四项检查，返回 [(kind, sec_index, extra)]。"""
    im = Image.open(layout.raster(path))
    w, h = im.size
    used = [False] * len(blocks)
    out = []
    for i, s in enumerate(data.get("sections") or []):
        s["_bbox"] = _block_of(s, blocks, used, w, h)
        rows = s.get("rows") or []
        bx = s["_bbox"]
        try:
            tl = measure.measure(path, bx)["text_lines"]
        except Exception:
            tl = 0
        if tl >= 6 and len(rows) < 0.5 * tl:
            out.append(("R", i, tl))
        if str(s.get("type")) == "matrix":
            if _short_rows(s):
                out.append(("W", i, _short_rows(s)))
            if _dup_pairs(s):
                out.append(("D", i, _dup_pairs(s)))
            if _pattern_dup(s):
                out.append(("P", i, _pattern_dup(s)))
            if _form_suspect(s):
                out.append(("F", i, None))
    return out


def repair(path, tag, data, kind, i, extra, max_tokens=2048):
    s = (data.get("sections") or [])[i]
    bx = s.get("_bbox") or [0, 0, *Image.open(layout.raster(path)).size]
    rows = s.get("rows") or []
    if kind in ("R", "F"):
        img = layout.crop(path, bx, tag + "_p")
        got = _ask(P_FORM if kind == "F" else P_ROWS, img, tag, "%s%d" % (kind, i), max_tokens)
        if not got:
            return False
        got = [r for r in got if isinstance(r, list) and any(str(x).strip() for x in r)]
        if kind == "F":
            if len(got) < 2:
                return False
            s["type"] = "form"
            s["rows"] = [[str(x) for x in r] for r in got]
            s.pop("paths", None)
            read_spec._norm_form(s)
            return True
        if len(got) <= len(rows):
            return False
        s["rows"] = [[str(x) for x in r] for r in got]
        return True
    if kind in ("W", "P"):
        fixed = 0
        boxes = _row_boxes(path, bx, len(rows))
        want = len(s.get("paths") or []) + 1 if s.get("paths") else len(rows[extra[0]])
        for ri in extra:
            if ri >= len(boxes):
                continue
            img = layout.crop(path, boxes[ri], tag + "_r%d" % ri, scale_to=1200)
            got = _ask(P_ROW, img, tag, "%s%d_%d" % (kind, i, ri), 512)
            if not got:
                continue
            cells = [str(x) for x in got if not isinstance(x, list)]
            if len(cells) == want and cells[0].strip():  # 行标签必须在，否则是裁歪了
                rows[ri] = cells
                fixed += 1
        s["rows"] = rows
        return fixed > 0
    if kind == "D":
        fixed = 0
        boxes = _row_boxes(path, bx, len(rows))
        for ri in extra:
            if ri + 1 >= len(boxes):
                continue
            pair, keep = [], True
            for k in (ri, ri + 1):
                img = layout.crop(path, boxes[k], tag + "_d%d_%d" % (ri, k), scale_to=1200)
                got = _ask(P_ROW, img, tag, "D%d_%d" % (i, k), 512)
                pair.append([str(x) for x in got] if got else None)
            # 守卫：重抄回来的行必须还带着原来那行的行标签，否则是裁歪了，宁可不动
            for k, got in ((ri, pair[0]), (ri + 1, pair[1])):
                if not got or not got[0].strip():
                    keep = False
                    break
                a, b = layout._norm(got[0]), layout._norm(rows[k][0] if k < len(rows) else "")
                if a and b and not (a in b or b in a):
                    keep = False
                    break
            if keep and len(pair[0]) == len(rows[ri]) and len(pair[1]) == len(rows[ri + 1]):
                if pair[0] != pair[1]:
                    rows[ri], rows[ri + 1] = pair[0], pair[1]
                    fixed += 1
        s["rows"] = rows
        return fixed > 0
    return False


def run(tag, write=False, verbose=True):
    base = tag.split(".")[0]
    path = os.path.join(FILES, tag + ".jpg")
    if not os.path.exists(path):
        for ext in (".jpg", ".png", ".webp", ".jpeg", ".pdf"):
            p = os.path.join(FILES, base + ext)
            if os.path.exists(p):
                path = p
                break
    fp = os.path.join(CACHE, tag + ".json")
    if not os.path.exists(path) or not os.path.exists(fp):
        return {"tag": tag, "err": "缺少图或读数"}
    # 每次跑流程都从“模型原始读数”起算，否则重跑会把上一轮的补丁叠加到已经改过的文件上
    raw = os.path.join(CACHE, tag + ".raw.json")
    if os.path.exists(raw):
        shutil.copy(raw, fp)
    # PDF 走哪条路：见 solver/pdfgrid.py。`pdfgrid.read()` 现已能把 006 的 8 张表列数
    # 全部切对（竖线 + 外框横线端点），但它还不做表头剥离与一页多表的行切分，
    # 所以暂时不接进主流程，仍从模型读数起算。
    data = json.load(open(fp, encoding="utf-8"))
    blocks = layout.outline(path, tag)
    # G 闸：几何层独立数出来的行/列，只用来“对账”，不自动改字（贴错比不贴更糟）
    gb = geom.brief(layout.raster(path), tag)
    g_rows = sum(b["rows"] for b in gb["blocks"])
    g_cols = max([b["cols"] for b in gb["blocks"]] or [0])
    secs = data.get("sections") or []
    m_rows = sum(len(s2.get("rows") or []) for s2 in secs)
    m_cols = max([max([len(r) for r in (s2.get("rows") or [])] or [0]) for s2 in secs] or [0])
    g_conf = "high" if any(b.get("conf") == "high" for b in gb["blocks"]) else "low"
    if g_conf != "high":
        row_ok, col_ok = None, None       # 弃权：宁可不说，也不拿不可信的尺子判模型
    else:
        row_ok = abs(g_rows - m_rows) <= max(1, 0.2 * m_rows)
        col_ok = (g_cols == 0) or abs(g_cols - m_cols) <= max(1, 0.25 * m_cols)
    try:
        read_spec.log({"tag": tag, "stage": "pipe:G", "geom_rows": g_rows, "geom_cols": g_cols,
                       "model_rows": m_rows, "model_cols": m_cols,
                       "conf": g_conf, "row_ok": row_ok, "col_ok": col_ok})
    except Exception:
        pass
    hist = []
    for rnd in range(MAX_ROUND):
        found = detect(path, tag, data, blocks)
        if not found:
            break
        for kind, i, extra in found:
            ok = repair(path, tag, data, kind, i, extra)
            hist.append({"round": rnd, "kind": kind, "sec": i, "ok": ok})
    # S：合并格展开（纯代码，只有“除驱动列外整行全空”才继承）
    for si, sec in enumerate(data.get("sections") or []):
        ok, ncell = rowflow.rowspan_expand(sec)
        if ok:
            hist.append({"round": "post", "kind": "S", "sec": si, "ok": True, "cells": ncell})
            read_spec.log({"tag": tag, "stage": "pipe:S", "sec": si, "cells": ncell})

    # Y：年份锚点逐行重读。裁的是像素行，不允许模型跨行分配数字。
    for si, sec in enumerate(data.get("sections") or []):
        rows = sec.get("rows") or []
        if not rows or not any(len(r) > 2 and not str(r[-1]).strip() for r in rows):
            continue
        boxes = rowflow.year_anchor_boxes(path, rows)
        if len(boxes) != len(rows):
            continue
        width = max(len(r) for r in rows)
        fixed = 0
        accepted = 0
        numeric_col = []
        for c in range(2, width):
            non = [str(r[c]).strip() for r in rows if c < len(r) and str(r[c]).strip()]
            numeric_col.append(bool(non) and sum(bool(re.fullmatch(r"[-+]?\d[\d,]*(?:\.\d+)?%?", v)) for v in non) / len(non) >= 0.6)
        for ri, (old, box) in enumerate(zip(rows, boxes)):
            if len(old) != width:
                continue
            # 公司和年份由旧表锚定；指标列逐格裁读，空格没有“后面的值”可用。
            vals = list(old)
            row_good = True
            for c in range(2, width):
                x0 = int(box[0] + (box[2] - box[0]) * (0.27 + 0.73 * (c - 2) / max(1, width - 2)))
                x1 = int(box[0] + (box[2] - box[0]) * (0.27 + 0.73 * (c - 1) / max(1, width - 2)))
                cb = [x0, box[1], x1, box[3]]
                img = layout.crop(path, cb, tag + "_y%d_%d" % (ri, c), scale_to=900)
                got = _ask(P_CELL, img, tag, "Y%d_%d_%d" % (si, ri, c), 128)
                if not isinstance(got, list) or len(got) != 1 or isinstance(got[0], (list, dict)):
                    row_good = False
                    continue
                txt = str(got[0]).strip()
                if numeric_col[c - 2] and txt and not re.fullmatch(r"[-+]?\d[\d,]*(?:\.\d+)?%?", txt):
                    row_good = False       # 注释框文字不得进入数值列
                    continue
                # 单格最多接受一个数值；读出两个数说明裁歪或串行，保留旧值。
                if len(re.findall(r"\d+(?:[.,]\d+)?%?", txt)) > 1:
                    row_good = False
                    continue
                vals[c] = txt
                accepted += 1
            rows[ri] = vals
            fixed += int(row_good)
        hist.append({"round": "post", "kind": "Y", "sec": si,
                     "ok": fixed == len(rows), "rows": fixed, "total": len(rows),
                     "cells": accepted})
        read_spec.log({"tag": tag, "stage": "pipe:Y", "sec": si,
                       "rows": fixed, "total": len(rows), "cells": accepted})
    # C：曲面/拍照表的字段列整列重读；用折行对齐，不靠斜行线逐行裁。
    for si, sec in enumerate(data.get("sections") or []):
        rows = sec.get("rows") or []
        if len(rows) < 3 or str(sec.get("type")) != "matrix":
            continue
        if not any(not str(r[0]).strip() for r in rows[1:] if r):
            continue
        try:
            gt = geom.table(path)
            im0 = Image.open(layout.raster(path))
            k = im0.width / gt["size"][0]
            y0, y1 = int(gt["frame"][1] * k), int(gt["frame"][3] * k)
            if y1 - y0 < 0.2 * im0.height:
                continue
            img = layout.crop(path, [0, y0, int(0.47 * im0.width), y1],
                              tag + "_labels", scale_to=1000)
            got = _ask(P_COL, img, tag, "C%d" % si, 768)
            aligned = rowflow.align_folded_labels(got, [r[0] for r in rows])
            if aligned is not None:
                for r, lab in zip(rows, aligned):
                    r[0] = lab
                hist.append({"round": "post", "kind": "C", "sec": si, "ok": True})
                read_spec.log({"tag": tag, "stage": "pipe:C", "sec": si, "rows": len(rows)})
        except Exception as e:
            read_spec.log({"tag": tag, "stage": "pipe:C", "sec": si, "err": str(e)[:160]})
    # A：卡片日程表先读左轴，再把重复节归并成一个“时间 × Day”主表。
    if len(data.get("sections") or []) >= 3:
        try:
            im0 = Image.open(layout.raster(path))
            img = layout.crop(path, [0, 0, int(0.09 * im0.width), im0.height],
                              tag + "_axis", scale_to=900)
            got = _ask(P_COL, img, tag, "A", 512)
            axis = axisflow.parse_time_axis(got)
            if axisflow.rebuild_schedule(data, axis):
                hist.append({"round": "post", "kind": "A", "ok": True, "axis": len(axis)})
                read_spec.log({"tag": tag, "stage": "pipe:A", "axis": len(axis)})
        except Exception as e:
            read_spec.log({"tag": tag, "stage": "pipe:A", "err": str(e)[:160]})
    # 走 pdftab 的读数已经自带正确列名与数据行（表头已剥、空格列已去、续行已并），
    # 再套 H/MH/HR 那套“修模型误读”的段只会把它改坏（实测会把 3 节变 3 节且摊平串行）。
    PT = data.get("src") == "pdftab"
    # H：表头与列对齐。论文表三件套——幽灵列、少最左标签列、小计行。纯代码判定。
    try:
        if PT:
            raise StopIteration
        im = Image.open(layout.raster(path))
        blocks_h = layout.outline(path, tag)
        used_h = [False] * len(blocks_h)
        is_pdf = str(path).lower().endswith(".pdf")
        for si, sec in enumerate(data.get("sections") or []):
            if not (sec.get("rows") or []):
                continue
            # H0：先把“只在部分行出现的分组名”抽成独立一列并向下填充
            _w0g = headflow.width_of(sec)
            _ng = len(sec.get('columns') or [])
            if (_w0g - _ng) <= 1 and headflow.group_prefix(sec):
                hist.append({"round": "post", "kind": "H0", "sec": si, "ok": True})
            # 列数的权威来源是 PDF 文字层的表头锚点，而不是模型给的行宽
            cells = _pdf_head_cells(path, sec, im) if is_pdf else []
            w0 = headflow.width_of(sec)
            # 表头证据必须和模型给的列数对得上（允许差 2 以内），否则不采信，免得把整表裁窄
            if not cells or abs(len(cells) - w0) > 2:
                cells = []
            want = (len(cells) + (1 if headflow.has_group(sec) else 0)) if cells else w0
            headflow.ensure_columns(sec, want)
            info = headflow.audit(sec)
            if info["empty_cols"]:
                if headflow.drop_columns(sec, info["empty_cols"]):
                    hist.append({"round": "post", "kind": "H", "sec": si,
                                 "ok": True, "drop": info["empty_cols"]})
            miss = headflow.empty_names(sec)
            pairs = []
            if miss > 0 and cells:
                # 锚点靠右对齐：左边多出来的列（分组列 / 序号列）不占表头锚点的名额
                off = want - len(cells)
                pairs = [(off + k, nm) for k, nm in enumerate(cells)]
            if len(pairs) < miss and is_pdf is False:
                bx = _block_of(sec, blocks_h, used_h, im.width, im.height)
                wpx = bx[2] - bx[0]
                hpx = bx[3] - bx[1]
                box = [bx[0], bx[1], int(bx[0] + 0.34 * wpx), int(bx[1] + 0.16 * hpx)]
                img = layout.crop(path, box, tag + "_h%d" % si, scale_to=700)
                got = _ask(P_CELL, img, tag, "H%d" % si, 128)
                one = str(got[0]).strip() if isinstance(got, list) and len(got) == 1 else ""
                if len(one) <= 24 and one and not re.fullmatch(r"[\d.,%\-]+", one):
                    pairs = [(i, one) for i in range(want - miss, want)]
            cols_now = list(sec.get("columns") or [])
            filled = 0
            for i, nm in pairs:
                if 0 <= i < len(cols_now) and not (cols_now[i].get("path") or []):
                    cols_now[i] = {"path": [nm] if isinstance(nm, str) else list(nm), "width": 1}
                    filled += 1
            if filled:
                sec["columns"] = cols_now
                sec["columns"] = cols_now
                hist.append({"round": "post", "kind": "H", "sec": si, "ok": True,
                             "head": [nm for _, nm in pairs], "n": filled})
                read_spec.log({"tag": tag, "stage": "pipe:H", "sec": si,
                               "head": [nm for _, nm in pairs], "n": filled})
            # 去相邻重名列、去多余空列、首列空名用 PDF 表头文字补
            before = len(sec.get("columns") or [])
            _tidy_columns(sec, path if is_pdf else None)
            if len(sec.get("columns") or []) != before:
                hist.append({"round": "post", "kind": "H1", "sec": si, "ok": True,
                             "cols": [before, len(sec.get("columns") or [])]})
            if _strip_marks(sec):
                hist.append({"round": "post", "kind": "H2", "sec": si, "ok": True})
            headflow.mark_roles(sec)
            if headflow.missing_left(sec) != 0:
                read_spec.log({"tag": tag, "stage": "pipe:H", "sec": si,
                               "warn": "表头列数仍对不上", "width": headflow.width_of(sec),
                               "cols": len(sec.get("columns") or [])})
    except Exception as e:
        read_spec.log({"tag": tag, "stage": "pipe:H", "err": str(e)[:160]})
    # OS：整页 OCR 旁路。qwen-vl-ocr 比通用 VL 更不容易漏表头行右侧的列
    # （014 的 Qty 200/150/50/100、015 整张漏掉的第二张表）。只补 head_row / qty，
    # 不动 rows / columns，避免改坏已对的结构。
    if OS_ON:
        try:
            from . import ocrside
            n_os = ocrside.apply(path, tag, data)
            if n_os:
                hist.append({"round": "post", "kind": "OS", "ok": True, "secs": n_os})
                read_spec.log({"tag": tag, "stage": "pipe:OS", "secs": n_os})
        except Exception as e:
            read_spec.log({"tag": tag, "stage": "pipe:OS", "err": str(e)[:160]})
    # MH：多级表头折叠。必须放在 H 之后第一位 —— 此时 rows 还是模型原始摊平的样子，
    # 才能和 geom 的逐行格线一一对上；被后面的段动过就再也对不齐。
    # 门限：行数与 geom 完全一致、至少 1 行表头、且折出来的路径真有 2 层（单层表头不碰）。
    try:
        if PT:
            raise StopIteration           # pdftab 已折好表头，再折会二次剥行
        from . import multihdr
        gt_mh = geom.table(path)
        for si, sec in enumerate(data.get("sections") or []):
            res = multihdr.fold(sec, gt_mh)
            if not res:
                continue
            paths, nh = res
            if max(len(p) for p in paths) < 2:
                continue                       # 单层表头：没有可折叠的层级
            sec["columns"] = [{"path": p, "width": 1} for p in paths]
            sec["rows"] = sec["rows"][nh:]
            hist.append({"round": "post", "kind": "MH", "sec": si, "ok": True,
                         "rows": nh, "depth": max(len(p) for p in paths)})
            read_spec.log({"tag": tag, "stage": "pipe:MH", "sec": si, "rows": nh,
                           "paths": paths})
    except Exception as e:
        read_spec.log({"tag": tag, "stage": "pipe:MH", "err": str(e)[:160]})
    # HR：表头行识别。只在列名本身不可信（有空名 / 冒号块标签）时启用，
    # 免得把 049 的尺码行、085 的组名行这类真数据行当成表头删掉。
    try:
        if PT:
            raise StopIteration           # pdftab 的表头行已剥离，再剥就吃掉真数据行
        from . import headrow
        for si, sec in enumerate(data.get("sections") or []):
            if not (sec.get("rows") or []):
                continue
            r = headrow.fix(sec)
            if not r:
                continue
            rows = sec["rows"]
            widths = [len(x) for x in rows]
            w = max(widths)
            if len(r["names"]) != w:
                continue
            sec["columns"] = [{"path": [nm], "width": 1} for nm in r["names"]]
            sec["rows"] = rows[:r["row"]] + rows[r["row"] + 1:]
            hist.append({"round": "post", "kind": "HR", "sec": si, "ok": True,
                         "row": r["row"], "names": r["names"]})
            read_spec.log({"tag": tag, "stage": "pipe:HR", "sec": si,
                           "row": r["row"], "names": r["names"]})
    except Exception as e:
        read_spec.log({"tag": tag, "stage": "pipe:HR", "err": str(e)[:160]})
    # CN：把"其实是数据"的列名降级成空（077.p1 的首列被填成 1,326,462）
    try:
        from . import colname
        for si, sec in enumerate(data.get("sections") or []):
            if colname.demote_numeric_first(sec):
                hist.append({"round": "post", "kind": "CN", "sec": si, "ok": True})
                read_spec.log({"tag": tag, "stage": "pipe:CN", "sec": si})
    except Exception as e:
        read_spec.log({"tag": tag, "stage": "pipe:CN", "err": str(e)[:160]})
    # NE：格内竖排子表（081）。切成独立节，主表只留外层行。
    try:
        from . import nested
        new_secs = []
        for si, sec in enumerate(data.get("sections") or []):
            sub, f = nested.split(sec)
            if not sub:
                continue
            rows = sec["rows"]
            keep = [r for i, r in enumerate(rows) if not (f["start"] <= i <= f["end"])]
            # 外层那一格用子表的 caption 占位，表示"这里有一张子表"
            cap = sub.get("caption") or ""
            if cap:
                for r in keep:
                    if f["col"] < len(r) and not str(r[f["col"]]).strip():
                        r[f["col"]] = cap
                        break
            sec["rows"] = keep
            new_secs.append(sub)
            hist.append({"round": "post", "kind": "NE", "sec": si, "ok": True,
                         "sub": len(sub["rows"]), "cols": len(sub["columns"])})
            read_spec.log({"tag": tag, "stage": "pipe:NE", "sec": si,
                           "sub_rows": len(sub["rows"]), "col": f["col"]})
        data.setdefault("sections", []).extend(new_secs)
    except Exception as e:
        read_spec.log({"tag": tag, "stage": "pipe:NE", "err": str(e)[:160]})
    # SP：格内换行被并成一格时切开（086 的 shipping_address_ 把它的值并进来了）。
    # 判据全用本表统计：该列本来不带空格 → 突然带空格 + 右边空列 → 按第一个空格切。
    try:
        from . import splitcell
        for si, sec in enumerate(data.get("sections") or []):
            k = splitcell.fix(sec)
            if k:
                hist.append({"round": "post", "kind": "SP", "sec": si, "ok": True, "split": k})
                read_spec.log({"tag": tag, "stage": "pipe:SP", "sec": si, "split": k})
    except Exception as e:
        read_spec.log({"tag": tag, "stage": "pipe:SP", "err": str(e)[:160]})
    # HL：首列名空着但那一列明明是文字标签 → 裁表头最左格问一次（084 的 Chemical name）。
    # 答案要过 ok_name（短、非纯数字、非冒号块标签），不过就不补：补错比空着更糟。
    try:
        from . import headfill
        blocks_hl = layout.outline(path, tag)
        _im_hl = Image.open(layout.raster(path))
        try:
            _gtab = geom.table(path)          # 有行带就用行带定表头那一行，裁得准
        except Exception:
            _gtab = None
        for si, sec in enumerate(data.get("sections") or []):
            cols = sec.get("columns") or []
            rows = sec.get("rows") or []
            if not cols or len(rows) < 2:
                continue
            if (cols[0].get("path") or []) and str((cols[0].get("path") or [""])[-1]).strip():
                continue
            body = [str(r[0]).strip() for r in rows if r and str(r[0]).strip()]
            if len(body) < 2:
                continue
            text_like = sum(1 for x in body if headfill.ok_name(x))
            if text_like < 0.6 * len(body):
                # 首列不是文字列（086 的 id 是纯数字）。以前这里直接 continue，
                # 于是 id 这种列名漏读永远补不上。现在放行，靠 ok_name（纯数字返回空）
                # 和下面三道拒绝兜住"首列本来就无表头"的表。
                read_spec.log({"tag": tag, "stage": "pipe:HL", "sec": si,
                               "note": "首列为数字列，仍试裁"})
            boxes = headfill.first_name_boxes(blocks_hl, _im_hl.width, _im_hl.height,
                                              max((len(r) for r in rows), default=1), _gtab)
            if not boxes:
                continue
            first_cell = str(rows[0][0]).strip() if rows[0] else ""
            cap = str(sec.get("caption") or "").strip().lower()
            others = [str((c.get("path") or [""])[-1]).strip().lower() for c in cols[1:]]
            # 只拿 ≥3 字符的列名做串列判定：083 有个列名叫 `A`，而 'a' in 'form name' 恒真，
            # 会把正确的 `Form name` 判成串列。
            others = [o for o in others if len(o) >= 3]
            nm = ""
            for bi, box in enumerate(boxes):
                img = layout.crop(path, box, tag + "_hl%d_%d" % (si, bi), scale_to=700)
                got = _ask(P_CELL, img, tag, "HL%d.%d" % (si, bi), 64)
                one = str(got[0]).strip() if isinstance(got, list) and len(got) == 1 else ""
                cand = headfill.ok_name(one)
                if not cand:
                    continue
                # 补出来的名字如果就是第一行的内容，说明这条行带是数据，换下一条带
                if first_cell and (cand.lower() in first_cell.lower()
                                   or first_cell.lower() in cand.lower()):
                    read_spec.log({"tag": tag, "stage": "pipe:HL", "sec": si, "band": bi,
                                   "reject": cand, "why": "与首行数据相同"})
                    continue
                if cap and (cand.lower() in cap or cap in cand.lower()):
                    read_spec.log({"tag": tag, "stage": "pipe:HL", "sec": si, "band": bi,
                                   "reject": cand, "why": "与表标题相同"})
                    continue
                # 裁区串到隔壁列了：080 首列本来无表头，框压宽会把 `2012` 带进来读成 `S 2012`
                if any(o in cand.lower() for o in others):
                    read_spec.log({"tag": tag, "stage": "pipe:HL", "sec": si, "band": bi,
                                   "reject": cand, "why": "串到相邻列名"})
                    continue
                # 若是某行首格的截断版（085 把 Ammonium Persulfate 读成 Ammonium Persulfat），也是数据
                cl = cand.lower()
                if any(str(r0[0]).strip().lower() and
                       (str(r0[0]).strip().lower().startswith(cl)
                        or cl.startswith(str(r0[0]).strip().lower()))
                       for r0 in rows[:6] if r0):
                    read_spec.log({"tag": tag, "stage": "pipe:HL", "sec": si, "band": bi,
                                   "reject": cand, "why": "与某行首格是同词截断"})
                    continue
                nm = cand
                break
            if not nm:
                continue
            cols[0] = {"path": [nm], "width": 1}
            sec["columns"] = cols
            hist.append({"round": "post", "kind": "HL", "sec": si, "ok": True, "name": nm})
            read_spec.log({"tag": tag, "stage": "pipe:HL", "sec": si, "name": nm})
    except Exception as e:
        read_spec.log({"tag": tag, "stage": "pipe:HL", "err": str(e)[:160]})
    # HM：无框线色块矩阵（热力图）。geom 在这类图上整条失效（087 frame 只抓到 12px 高），
    # 靠色块突变量行列；模型给的列名会把斜排的 `Data1-` / `Data2-Orig-` 前缀吃掉
    # （087 只回 Precision/Recall/F1×4），所以逐列旋转重读一遍列名。
    try:
        from . import heatmap
        g_hm = heatmap.grid(path)
        if g_hm:
            out_hm = os.path.join(layout.CACHE if hasattr(layout, "CACHE") else "cache/read",
                                  "_blocks", tag + "_hm")
            for si, sec in enumerate(data.get("sections") or []):
                rows = sec.get("rows") or []
                cols = sec.get("columns") or []
                if not rows or not cols:
                    continue
                # 门限：行列数必须与色块完全对上（模型列数比色块多 1，多的那列是行标签）
                if len(rows) != len(g_hm["rows"]) or len(cols) != len(g_hm["cols"]) + 1:
                    continue
                names = heatmap.col_names(path, g_hm,
                                          lambda q, _si=si: _ask(P_CELL, q, tag, "HM%d" % _si, 64),
                                          out_hm)
                if len(names) != len(g_hm["cols"]) or not all(names):
                    continue
                for j, nm in enumerate(names):
                    cols[j + 1] = {"path": [nm], "width": 1}
                sec["columns"] = cols
                hist.append({"round": "post", "kind": "HM", "sec": si, "ok": True,
                             "names": names})
                read_spec.log({"tag": tag, "stage": "pipe:HM", "sec": si, "names": names})
    except Exception as e:
        read_spec.log({"tag": tag, "stage": "pipe:HM", "err": str(e)[:160]})
    # R：文字层定列名。只在 H 之后仍然"自相矛盾或缺名"时启用（rolefit 三条闸），
    # 数值和行标签一律不动，所以不会破坏已经对齐好的格子。
    if str(path).lower().endswith(".pdf"):
        try:
            import fitz
            from . import colrole
            from . import rolefit
            crole = colrole.read_page(fitz.open(path)[0])
            used_r = set()
            for si, sec in enumerate(data.get("sections") or []):
                if not (sec.get("rows") or []):
                    continue
                res = rolefit.fit(sec, crole, used_r)
                if res:
                    sec["columns"] = res["columns"]
                    hist.append({"round": "post", "kind": "RN", "sec": si,
                                 "ok": True, "why": res["why"]})
                    read_spec.log({"tag": tag, "stage": "pipe:RN", "sec": si,
                                   "why": res["why"]})
        except Exception as e:
            read_spec.log({"tag": tag, "stage": "pipe:R", "err": str(e)[:160]})
    # PD：行宽收尾补齐。read_spec 那层的守卫是按 `len(paths)+1` 补的，可它跑在定列名之前，
    # 088 的 paths 只有 `Place/Dates` 两个，于是分组行只补到 3 格，而真表宽是 9。
    # 这里等所有段（HR/CN/NE/HL/HM/RN）把列名定稿之后再补一次，按"列名数与本表最大行宽取大"。
    # 分组行（大洲名那种只有首格有字的行）也必须补齐，否则它在结构上就不是一张表的一行。
    for si, sec in enumerate(data.get("sections") or []):
        rows = sec.get("rows") or []
        if not rows:
            continue
        cols = sec.get("columns") or []
        W = max([len(cols)] + [len(r) for r in rows])
        n = 0
        for r in rows:
            if len(r) < W:
                r.extend([""] * (W - len(r)))
                n += 1
        if n:
            hist.append({"round": "post", "kind": "PD", "sec": si, "ok": True,
                         "padded": n, "width": W})
            read_spec.log({"tag": tag, "stage": "pipe:PD", "sec": si,
                           "padded": n, "width": W})
    # AB：字符框（终端输出 / ASCII art 风格）整表重建。
    # 放在最后做**覆盖式**重建 —— 前面那些段（HR/CN/NE/HL/MH）都是给印刷表格用的，
    # 对字符框表只会越改越乱，所以这里完全不理它们的结果。
    # 门限：这张图的框线确实是"断续的"（字符线），且能数出干净网格。
    try:
        from . import asciibox
        if asciibox.is_charframe(path):
            g_ab = asciibox.grid(path)
            if g_ab and 2 <= g_ab["ncol"] <= 10 and 2 <= g_ab["nrow"] <= 24:
                m_ab = asciibox.merges(g_ab, path=path)
                texts = {}
                for sp in m_ab["spans"]:
                    box = list(asciibox.span_box(g_ab, sp))
                    # pad=0：span_box 已经内缩过，crop 默认还会再外扩 8px，
                    # 会把 `|` 和 `+` 这些框线切进图里，模型就照着抄进格子了
                    img = layout.crop(path, box, tag + "_ab%d%d" % (sp[0], sp[1]),
                                      scale_to=max(320, int((box[2] - box[0]) * 1.8)),
                                      pad=0)
                    got = _ask(P_CELL, img, tag, "AB", 200)
                    texts[sp] = (str(got[0]).strip()
                                 if isinstance(got, list) and got else "") or ""
                rb = asciibox.rebuild(g_ab, m_ab, texts)
                if rb["rows"] and rb["columns"]:
                    secs = data.get("sections") or []
                    if secs:
                        sec = secs[0]
                    else:
                        sec = {}
                        data["sections"] = [sec]
                    sec["columns"] = [{"path": p, "width": 1} for p in rb["columns"]]
                    sec["rows"] = rb["rows"]
                    sec["row_roles"] = ["data"] * len(rb["rows"])
                    if rb["caption"]:
                        sec["caption"] = rb["caption"]
                    if rb["notes"]:
                        sec["notes"] = rb["notes"]
                    if rb["label"]:
                        sec["label"] = rb["label"]
                    hist.append({"round": "post", "kind": "AB", "ok": True,
                                 "grid": [g_ab["ncol"], g_ab["nrow"]],
                                 "spans": len(m_ab["spans"])})
                    read_spec.log({"tag": tag, "stage": "pipe:AB",
                                   "grid": [g_ab["ncol"], g_ab["nrow"]],
                                   "cols": rb["columns"], "rows": rb["rows"]})
    except Exception as e:
        read_spec.log({"tag": tag, "stage": "pipe:AB", "err": str(e)[:160]})
    # 只有一行、列数又不足 2 的“节”不是表（标题/注释被误当表），丢掉，否则节序整体错位。
    # pdftab 的节是按框线切出来的真表，跨页续表可能只剩合计 1 行，不能照这条丢。
    if not PT:
        data["sections"] = [s for s in (data.get("sections") or [])
                            if len(s.get("rows") or []) >= 2
                            and len((s.get("rows") or [[]])[0]) >= 2]
    for s in data.get("sections") or []:
        s.pop("_bbox", None)
    out = {"tag": tag, "hist": hist,
           "geom": {"rows": g_rows, "cols": g_cols, "blocks": gb.get("regions")},
           "model": {"rows": m_rows, "cols": m_cols},
           "geom_ok": {"rows": row_ok, "cols": col_ok},
           "sections": len(data.get("sections") or []),
           "rows": [len(s.get("rows") or []) for s in data.get("sections") or []]}
    json.dump({k: v for k, v in data.items() if k != "_bbox"},
              open(os.path.join(CACHE, tag + ".pipe.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    if write:
        shutil.copy(fp, os.path.join(CACHE, tag + ".pre.pipe.json"))
        json.dump(data, open(fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if verbose:
        print("%-5s G闸 行 %s/%s 列 %s/%s %s" % (tag, g_rows, m_rows, g_cols, m_cols,
              "弃权" if row_ok is None else ("一致" if (row_ok and col_ok) else "不一致")))
        print("%-5s 修复 %d 次 %s  节=%s 行=%s" % (tag, len(hist),
              [(h["kind"], h["ok"]) for h in hist], out["sections"], out["rows"]))
    return out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    write = "--write" in sys.argv
    for tag in args:
        run(tag, write=write)
    if "--audit" in sys.argv:
        from ...tools import gold_check as gold
        for tag in args:
            gold.audit(tag)


if __name__ == "__main__":
    main()
