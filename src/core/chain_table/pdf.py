# -*- coding: utf-8 -*-
"""PDF 解析：本地文本层 + 表格线 → Grid（含真实 rowspan/colspan）。
不消耗任何 API；扫描件（无文本层）返回 empty=True，交给云端 OCR。
合并单元格通过 bbox 相同来判断，不接受 extract() 的 None 猜测。
"""
import re
import pymupdf
from .grid import Grid, Cell, expand_rows, trim_rows, grid_from_matrix


def _bbox_key(b):
    return (round(b[0], 1), round(b[1], 1), round(b[2], 1), round(b[3], 1))


def _grid_from_table(t, page_no, source):
    """用 extract() 的 None 语义还原合并：
    None = 被左侧/上方的合并格覆盖；'' = 真实空格。
    bbox 只能判断"哪些位置属于同一格"，但横向跨列时 bbox 不会重复出现，
    所以横向跨度必须靠 None 连续段来数。
    """
    mat = t.extract()
    n_rows = len(mat)
    n_cols = max((len(r) for r in mat), default=0)
    if not n_rows or not n_cols:
        return Grid(cells=[], page=page_no, source=source)

    occ = set()
    cells = []
    for r in range(n_rows):
        for c in range(n_cols):
            if (r, c) in occ:
                continue
            val = mat[r][c] if c < len(mat[r]) else None
            if val is None:
                continue                      # 被合并覆盖，不是锚点

            cs = 1
            while c + cs < len(mat[r]) and mat[r][c + cs] is None:
                cs += 1

            rs = 1
            while r + rs < n_rows:
                nxt = mat[r + rs]
                if all(c + k < len(nxt) and nxt[c + k] is None for k in range(cs)):
                    rs += 1
                else:
                    break

            text = (val or "").strip()
            cells.append(Cell(text, r, c, rs, cs))
            for i in range(rs):
                for j in range(cs):
                    occ.add((r + i, c + j))

    g = Grid(cells=cells, page=page_no, source=source,
             rows_hint=n_rows, cols_hint=n_cols)
    return expand_rows(trim_rows(g))


def _caption_above(page, bbox):
    """表格上方 90pt 内的文字块，取最靠近表格的一段"""
    try:
        blocks = page.get_text("blocks")
    except Exception:
        return ""
    best = ""
    best_y = -1e9
    for b in blocks:
        x0, y0, x1, y1, text = b[0], b[1], b[2], b[3], b[4]
        if y1 <= bbox[1] + 1 and y1 >= bbox[1] - 90 and y0 > best_y:
            t = re.sub(r"\s+", " ", text).strip()
            if t and len(t) < 120:
                best, best_y = t, y0
    return best


def _symbol_ratio(grids):
    """文本层乱码检测：字体缺 ToUnicode 时，中文会被解成 '()*"+,*-#$! 这类符号。
    实测正常 PDF 符号占比 0.2%~25.7%，乱码件 68%~74%，取 0.40 为界。
    """
    tot = bad = 0
    for g in grids:
        for c in g.cells:
            t = (c.text or "").strip()
            if not t:
                continue
            tot += len(t)
            bad += sum(1 for ch in t if ch in _SYM)
    return bad / tot if tot else 0.0


_SYM = set('!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~')


def render_pages(path, dpi=200, out_dir=None):
    """把 PDF 每页渲染成 PNG（乱码/扫描件走 OCR 用），返回 [(page_no, png_path)]"""
    import os
    doc = pymupdf.open(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    out_dir = out_dir or os.path.join(os.path.dirname(path), "_render")
    os.makedirs(out_dir, exist_ok=True)
    out = []
    for pno in range(doc.page_count):
        pix = doc[pno].get_pixmap(dpi=dpi)
        fp = os.path.join(out_dir, f"{stem}_p{pno + 1}.png")
        pix.save(fp)
        out.append((pno + 1, fp))
    return out


_PDF_CACHE = {}


def _vertical_ratio(page, bbox):
    """表框内文字方向：竖排表（整页横放）的 line.dir 接近 (0,±1)。"""
    lines = vert = 0
    for bl in page.get_text("dict").get("blocks", []):
        for ln in bl.get("lines", []):
            x0, y0, x1, y1 = ln.get("bbox", (0, 0, 0, 0))
            if x0 >= bbox[0] - 1 and x1 <= bbox[2] + 1 and y0 >= bbox[1] - 1 and y1 <= bbox[3] + 1:
                lines += 1
                d = ln.get("dir", (1, 0))
                if abs(d[1]) > 0.7:
                    vert += 1
    return vert / lines if lines else 0.0


def _matrix_score(mat):
    """旋转后的表：单数字落在独立格里越多、长黏连格越少，得分越高。
    90 与 270 度只差“行列是否对调/行序是否倒置”，用这个分值选正确方向。
    """
    cells = [str(v).strip() for row in mat for v in row if v is not None and str(v).strip()]
    num = sum(1 for v in cells if _NUMTOK.match(v))
    multi = sum(1 for v in cells if len(_NUMTOK.findall(v)) >= 2)
    long = sum(1 for v in cells if len(v) > 80)
    return num * 2 + max((len(r) for r in mat), default=0) * 0.2 - multi * 3 - long * 2


def _reverse_if_header_bottom(mat):
    """横放表转正后常是数据在上、表头在下；首行数字多、末行数字少则整表倒序。"""
    if len(mat) < 3:
        return mat
    def nrow(row):
        return sum(1 for v in row if v is not None and _NUMTOK.match(str(v).strip()))
    if nrow(mat[0]) >= 3 and nrow(mat[-1]) <= 1:
        # 纸张逆时针横放：数据在上、表头在下，且标签列/表头列也在右侧。
        return [list(reversed(row)) for row in reversed(mat)]
    return mat


def _grid_rot_score(g):
    cells = [(c.text or "").strip() for c in g.cells if (c.text or "").strip()]
    num = sum(1 for v in cells if _NUMTOK.match(v))
    multi = sum(1 for v in cells if len(_NUMTOK.findall(v)) >= 2)
    long = sum(1 for v in cells if len(v) > 80)
    return num * 2 + g.col_count * 0.2 - multi * 3 - long * 2


def _rotated_grids(page, source, page_no):
    """页面里出现竖排表时，按 90/270 度重切，返回 (grids, score)。"""
    orig = page.rotation
    best, best_score = [], -1e9
    try:
        for rot in (90, 270):
            page.set_rotation(rot)
            try:
                tabs = page.find_tables(strategy="lines")
            except Exception:
                continue
            if not tabs or not tabs.tables:
                continue
            for t in tabs.tables:
                mat = t.extract()
                if not mat or len(mat) < 2:
                    continue
                mat = _reverse_if_header_bottom(mat)
                sc = _matrix_score(mat)
                if sc > best_score:
                    g = grid_from_matrix(mat, caption=f"p{page_no}", page=page_no, source=source)
                    g._area = (t.bbox[2] - t.bbox[0]) * (t.bbox[3] - t.bbox[1])
                    best, best_score = [g], sc
    finally:
        page.set_rotation(orig)
    return best, best_score


def load_pdf(path, source=""):
    """同一份文件只解析一次：一问一解析是纯浪费。"""
    import os as _os
    try:
        _key = (_os.path.abspath(path), _os.path.getmtime(path), source)
    except OSError:
        _key = None
    if _key is not None and _key in _PDF_CACHE:
        return _PDF_CACHE[_key]
    """返回 {"grids":[...], "empty":bool, "page_count":int, "has_text":bool, "garbled":bool}"""
    doc = pymupdf.open(path)
    grids = []
    has_text = False
    for pno in range(doc.page_count):
        page = doc[pno]
        raw = page.get_text().strip()
        if raw:
            has_text = True
        try:
            tabs = page.find_tables(strategy="lines")
        except Exception:
            tabs = None
        if not tabs or not tabs.tables:
            continue
        page_grids = []
        vertical = False
        for t in tabs.tables:
            if t.row_count < 1 or t.col_count < 1:
                continue
            if _vertical_ratio(page, t.bbox) > 0.6:
                vertical = True
            g = _grid_from_table(t, pno + 1, source or path)
            g.caption = _caption_above(page, t.bbox)
            g._area = (t.bbox[2] - t.bbox[0]) * (t.bbox[3] - t.bbox[1])
            if _compressed(g):
                g2 = _grid_from_words(page, t.bbox, pno + 1, source or path)
                if g2 is not None and g2.col_count > g.col_count:
                    g2.caption = g.caption
                    g2._area = g._area
                    g = g2
            page_grids.append(g)
        if vertical and page_grids:
            rt, rs = _rotated_grids(page, source or path, pno + 1)
            base = max((_grid_rot_score(g) for g in page_grids), default=-1e9)
            # 旋转切分只要明显更好就替换；captions 仍用原表上方的文字。
            if rt and rs > max(0, base) + 8:
                cap = page_grids[0].caption
                for g in rt:
                    g.caption = cap
                page_grids = rt
        grids.extend(page_grids)
    garbled = _symbol_ratio(grids) > 0.40
    _out = {"grids": grids, "empty": not has_text, "page_count": doc.page_count,
            "has_text": has_text, "garbled": garbled}
    if _key is not None:
        _PDF_CACHE[_key] = _out
    return _out


_NUMTOK = re.compile(r"^[-−—(（]?[\d,，]+(\.\d+)?[)）]?%?$")


def _compressed(g):
    """一格塞了 ≥3 个数字：多半是列被压平了。"""
    for c in g.cells:
        toks = (c.text or "").split()
        if len(toks) >= 3 and sum(1 for t in toks if _NUMTOK.match(t)) >= 2:
            return True
    return False


def _grid_from_words(page, bbox, page_no, source, gap=5.0):
    """按词框重建列：同一行内 x 间隔大于 gap 就断开成新列。

    这是 arXiv:2105.11879 的“列空白投影”做法，只依赖本表的词坐标，
    不写死像素、不认文件名，适用于所有被压平的大格版式。
    """
    words = [w for w in page.get_text("words")
             if w[0] >= bbox[0] - 1 and w[2] <= bbox[2] + 1
             and w[1] >= bbox[1] - 1 and w[3] <= bbox[3] + 1]
    if len(words) < 6:
        return None
    # 表头带：bbox 上方 48pt 内的纯文字词（表头常落在表格线框之外）
    band = [w for w in page.get_text("words")
            if w[3] <= bbox[1] + 2 and w[1] >= bbox[1] - 48
            and w[0] >= bbox[0] - 6 and w[2] <= bbox[2] + 6
            and not _NUMTOK.match(w[4])]
    band_rows = []
    for w in sorted(band, key=lambda w: (w[1], w[0])):
        yc, h = (w[1] + w[3]) / 2, max(3.0, (w[3] - w[1]) * 0.6)
        for r in band_rows:
            if abs(r["y"] - yc) <= h:
                r["words"].append(w)
                r["y"] = sum((x[1] + x[3]) / 2 for x in r["words"]) / len(r["words"])
                break
        else:
            band_rows.append({"y": yc, "words": [w]})
    band_rows.sort(key=lambda r: r["y"])
    band_rows = [r for r in band_rows if len(r["words"]) >= 2][-3:]
    rows = []
    for w in sorted(words, key=lambda w: (w[1], w[0])):
        yc, h = (w[1] + w[3]) / 2, max(3.0, (w[3] - w[1]) * 0.6)
        for r in rows:
            if abs(r["y"] - yc) <= h:
                r["words"].append(w)
                r["y"] = sum((x[1] + x[3]) / 2 for x in r["words"]) / len(r["words"])
                break
        else:
            rows.append({"y": yc, "words": [w]})
    rows.sort(key=lambda r: r["y"])

    ref = max(rows, key=lambda r: sum(1 for w in r["words"] if _NUMTOK.match(w[4])))
    if band_rows:
        # 文献做法：列由“最完整的一级表头行”定，数据行只补不挪
        ref = max(band_rows, key=lambda r: len(r["words"]))
    col_gap = gap
    if len(ref["words"]) > 3:
        xs = sorted((w[0], w[2]) for w in ref["words"])
        gs_ = [max(0.0, xs[i + 1][0] - xs[i][1]) for i in range(len(xs) - 1)]
        gs_ = sorted(g for g in gs_ if g > 0.3)
        if gs_:
            col_gap = max(1.5, 0.6 * gs_[len(gs_) // 2])
    cols = []
    for w in sorted(ref["words"], key=lambda w: w[0]):
        if cols and w[0] - cols[-1][1] <= col_gap:
            cols[-1][1] = max(cols[-1][1], w[2])
        else:
            cols.append([w[0], w[2]])
    if len(cols) < 3:
        return None

    cells = []
    all_rows = band_rows + rows
    for ri, r in enumerate(all_rows):
        buckets = {}
        for w in r["words"]:
            xc = (w[0] + w[2]) / 2
            ci = next((i for i, (a, b) in enumerate(cols) if a - 4 <= xc <= b + 4),
                      min(range(len(cols)),
                          key=lambda i: abs((cols[i][0] + cols[i][1]) / 2 - xc)))
            buckets.setdefault(ci, []).append(w)
        for ci in sorted(buckets):
            txt = " ".join(w[4] for w in sorted(buckets[ci], key=lambda w: w[0]))
            cells.append(Cell(txt, ri, ci, 1, 1))
    g = Grid(cells=cells, page=page_no, source=source,
             rows_hint=len(all_rows), cols_hint=len(cols))
    g.header_rows = len(band_rows)
    # 列路径由树生成：叶子=重建出的列，节名只挂在自己覆盖的列上
    g.col_x = [(c[0], c[1]) for c in cols]
    try:
        from . import header_tree
    except ImportError:
        import header_tree
    # 表头区的合并格矩形 = span 的唯一来源（线框上就能看出来）
    hdr = []
    try:
        import pymupdf
        tb = page.find_tables(clip=pymupdf.Rect(bbox[0] - 2, bbox[1] - 52,
                                                bbox[2] + 2, bbox[1] + 2)).tables
        for t in tb:
            hdr += [tuple(c) for c in t.cells if c[3] <= bbox[1] + 2]
    except Exception:
        hdr = []
    g.header_tree = header_tree.build(hdr, band, g.col_x)
    return g


def _drop_fragments(grids):
    """只有表头、没有数据的碎片（≤2 行）不参与选表。

    007.pdf 的表头被切成独立 grid#0（2 行），题按表名匹配就会选到它，
    于是“有表没数据”。只有存在多行候选时才丢，避免把小表也丢掉。
    """
    big = [g for g in grids if g.row_count >= 5]
    if not big:
        return grids
    keep = [g for g in grids if g.row_count >= 3]
    return keep or grids


def _header_top_score(g):
    """表头是否贴着表顶：首行里“短文字且不是数字”的占比。

    只看首行。第二行是数据不代表表头不贴顶——单层表头本来就是这样：
    006.pdf 的账龄表首行三个列名、第二行就是数据，旧算法（扫前两行）
    把它判成 0.667，输给了两层表头的组合计提表，于是“1年以内 期末与期初”
    被派到只有期末的那张表，报 period_col_missing:prior。
    """
    if g.row_count < 1 or g.col_count < 1:
        return 0.0
    from .flat import parse_num
    occ = g.occupancy()
    vals = []
    for c in range(g.col_count):
        t = (g.text_at(occ, 0, c) or "").strip()
        if t:
            vals.append(t)
    if not vals:
        return 0.0
    good = sum(1 for t in vals if len(t) <= 16 and parse_num(t) is None)
    return good / len(vals)


def pick_main(grids):
    """主表 = 面积最大且行数>=2 的表；面积相近时看表头是否贴顶、行数多少。"""
    grids = _drop_fragments(grids)
    cand = [g for g in grids if g.row_count >= 2]
    if not cand:
        cand = grids
    if not cand:
        return None
    area_max = max(getattr(g, "_area", 0) for g in cand)
    if area_max > 0:
        # 只在面积相差 15% 以内的候选之间用表头特征，避免把真正的大表换掉
        near = [g for g in cand if getattr(g, "_area", 0) >= 0.85 * area_max]
        return max(near, key=lambda g: (_header_top_score(g),
                                        getattr(g, "_area", 0), g.row_count))
    return max(cand, key=lambda g: (getattr(g, "_area", 0), g.row_count))


def _bigrams(s):
    s = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", s or "")
    if len(s) < 2:
        return {s} if s else set()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _dice(a, b):
    A, B = _bigrams(a), _bigrams(b)
    if not A or not B:
        return 0.0
    return 2 * len(A & B) / (len(A) + len(B))


def _table_text(g, cap=1200):
    parts = [g.caption or ""]
    for c in g.cells:
        if c.text and len(c.text) <= 40:
            parts.append(c.text)
    return " ".join(parts)[:cap]


def pick_by_hint(grids, hint, field=""):
    """按 table_hint 选表：先把提示词收敛成“核心名”，再要求它在表里**成串出现**。

    之前用二元组覆盖率，'固定资产情况表' 会和'房屋建筑物/土地使用权'那张表
    因为共有'资产'二字而以 0.5 命中，把投资性房地产表当成固定资产表。
    现在改成子串命中 + 面积门槛 + 问句字段二次裁决，命中不了就退回主表。
    """
    if not grids:
        return None
    if len(grids) == 1 or not hint:
        return pick_main(grids)
    grids = _drop_fragments(grids)
    main = pick_main(grids)
    core = re.sub(r"(情况|明细|一览)?表$", "", hint.strip()).strip("：: ")
    if len(core) < 2:
        return main
    area_main = max(1, getattr(main, "_area", 0))
    # 保守闸门：主表本身已经含提示词，就不换表。C 只解决“主表明显不是目标表”。
    if core in _table_text(main):
        return main

    def _is_data(g):
        return g.row_count >= 3 and getattr(g, "_area", 0) >= 0.3 * area_main

    # 第一优先：标题里直接写了提示词。若标题本身是碎片（单行/极小），
    # 它下面紧跟的那张大表才是正文——007.pdf 的“注释12．固定资产”就是这样。
    t1 = []
    for i, g in enumerate(grids):
        if core not in (g.caption or ""):
            continue
        if _is_data(g):
            t1.append(g)
        else:
            for h in grids[i + 1:i + 3]:
                if _is_data(h):
                    t1.append(h)
                    break
    # 第二优先：表体内出现提示词
    t2 = [g for g in grids if _is_data(g) and core in _table_text(g)]
    cand = t1 or t2
    if not cand:
        return main
    cand = list(dict.fromkeys(id(g) for g in cand))
    uniq = {}
    for g in (t1 or t2):
        uniq.setdefault(id(g), g)
    cand = [uniq[i] for i in cand]
    if len(cand) == 1:
        return cand[0]
    from .matching import overlap
    if field:
        cand.sort(key=lambda g: (-overlap(field, _table_text(g)),
                                 -getattr(g, "_area", 0)))
    else:
        cand.sort(key=lambda g: -getattr(g, "_area", 0))
    return cand[0]
