# -*- coding: utf-8 -*-
"""取表入口：静态分类 + 路由。

全项目只有这里决定「一个文件该走哪条读法」，reader 自己不做路由决策。

分类只做静态判定（后缀 / 磁盘 / 缓存 / 文字层），不解析、不调模型，
所以 classify(fname) 可以被任何调试脚本安全地反复调用。

路由顺序：
  1. PDF 且有文字层       → readers/pdf_text（load_pdf）
  2. 有 HTML 缓存且质量过关 → readers/html_vl（读缓存）
  3. 重新识别              → readers/html_vl（reocr）
择优（r2）与后处理（挂语义/表头树）留在这里和 resolve，reader 不参与。
"""
import os
import functools

from . import pipe_cache, rank, resolve
from .filemap import build_map
from .pdf import load_pdf
from .readers.html_vl import (CACHE, CACHE_MODEL, grids_from_html, quality, reocr,
                              tables_of)
from .pipe_cache import pipe_paths

__all__ = ["classify", "ensure_grids", "FILES_PATH", "tables_of", "grids_from_html", "quality"]


def FILES_PATH():
    from .runner import FILES
    return FILES


def classify(fname):
    """静态分类：只看文件与缓存，不解析、不调模型。

    返回的字段都能被打印和断言，这是路由透明的唯一依据。
    """
    low = str(fname or "").lower()
    mp, _, _ = build_map({fname}, FILES_PATH())
    disk = os.path.join(FILES_PATH(), mp[fname]) if mp.get(fname) else ""
    if disk and not os.path.exists(disk):
        disk = ""
    d = {
        "file": fname,
        "kind": "pdf" if low.endswith(".pdf") else "image",
        "disk": disk,
        "html_cache": os.path.exists(os.path.join(CACHE, f"{fname}.{CACHE_MODEL}.html")),
        "r2_cache": os.path.exists(os.path.join(CACHE, f"{fname}.{CACHE_MODEL}.r2.html")),
        "pipe_cache": bool(pipe_paths(fname)),
        "text_layer": None,
        "pages": 0,
    }
    if d["kind"] == "pdf" and disk:
        try:
            import pymupdf
            doc = pymupdf.open(disk)
            d["pages"] = doc.page_count
            n = min(3, doc.page_count)
            txt = "".join((doc[i].get_text() or "") for i in range(n))
            d["text_layer"] = len(txt.strip()) > 40
            doc.close()
        except Exception:
            d["text_layer"] = None
    return d


def _content(gs):
    """一版读数的内容量：列数、非空格数、字符数。用于“重识别不得丢内容”的否决。"""
    cols = max((g.col_count for g in gs), default=0)
    filled = sum(1 for g in gs for c in g.cells if (c.text or "").strip())
    chars = sum(len((c.text or "").strip()) for g in gs for c in g.cells)
    return {"cols": cols, "filled": filled, "chars": chars}


def _prefer_r2(fname, gs, info):
    """有重识别缓存（r2）且结构明显更好时改用 r2，否则保持原识别。

    否决门（依据 EDITVETO 的“逐块否决”：重写会把本来正确的内容改掉，
    必须有门把丢内容的版本挡回去；OCR-EDR 把 completeness 单列一类错误）：
    新版本列数变少、或非空格数掉 5%、或字符数掉 10%，一律不换——
    017 之外最先撞上的是 075.jpg：r2 把整个 Round 2 列组读丢（13 列→8 列），
    但列名覆盖率更高，只比 rank 就会选它。
    """
    fp = os.path.join(CACHE, f"{fname}.{CACHE_MODEL}.r2.html")
    if not os.path.exists(fp) or not gs:
        return gs
    try:
        gs2 = grids_from_html(open(fp, encoding="utf-8").read(), fname)
    except Exception:
        return gs
    if not gs2:
        return gs
    a, b = rank.score(gs), rank.score(gs2)
    ca, cb = _content(gs), _content(gs2)
    veto = None
    if cb["cols"] < ca["cols"]:
        veto = "丢列:%d→%d" % (ca["cols"], cb["cols"])
    elif cb["filled"] < ca["filled"] * 0.95:
        veto = "丢格:%d→%d" % (ca["filled"], cb["filled"])
    elif cb["chars"] < ca["chars"] * 0.90:
        veto = "丢字:%d→%d" % (ca["chars"], cb["chars"])
    info["r2"] = {"old": round(a, 2), "new": round(b, 2),
                  "cols": [ca["cols"], cb["cols"]], "filled": [ca["filled"], cb["filled"]]}
    if veto:
        info["r2"]["veto"] = veto
        return gs
    if b > a + 0.2:
        info["route"] = "ocr_r2"
        return resolve._merge(gs2)
    return gs


def _need_sections(gs):
    """页面是否“一页多张报表”：出现 ≥2 个自带年份的小段表头。"""
    from .grid import year_header_rows
    n = sum(len(year_header_rows(g)) for g in gs or [])
    return n >= 2


def _try_sections(fname, gs, disk, info):
    """多报表页：整页重读 + 按横幅切段。读得更全才换，否则原样返回。

    080.png 的旧读数把三张报表串成两张、标签整体错行；整页严格重读后
    利润表恢复成 13 行。判据见 docs/批次记录/批次记录_080_五步_20261205.md。
    """
    if not _need_sections(gs) or not disk:
        return gs
    ncols = max((g.col_count for g in gs), default=0) - 1
    if ncols < 2:
        return gs
    from .grid import year_header_rows
    labels = [t for g in gs for _r, t in year_header_rows(g)]
    from .readers.html_vl import reocr_strict
    try:
        gs2 = reocr_strict(fname, disk, ncols, labels)
    except Exception as e:
        info["sections"] = {"error": str(e)[:60]}
        return gs
    if not gs2 or len(gs2) < 2:
        info["sections"] = {"ok": False, "why": "no_sections"}
        return gs
    a, b = _content(gs), _content(gs2)

    ra = sum(g.row_count for g in gs)
    rb = sum(g.row_count for g in gs2)
    # 只认“行补回来了”：列数不能少，实际数据行要明显多。
    # 不比较非空格数：旧读数是 colspan 横幅被铺满整行，格数天然虚高。
    if b["cols"] < a["cols"] or rb < ra + 2:
        info["sections"] = {"ok": False, "why": "没补回行",
                            "cols": [a["cols"], b["cols"]], "rows": [ra, rb]}
        return gs
    info["sections"] = {"ok": True, "n": len(gs2), "rows": [ra, rb]}
    info["route"] = (info.get("route") or "") + "+sections"
    return gs2


def _clean(grids):
    """网格归一：去掉纯符号列（PDF 文本层把 $ 单独成列）后再合并。"""
    from .grid import drop_symbol_cols
    return [drop_symbol_cols(g) for g in grids]


def _prefer_geom(fname, disk, good, info):
    """几何表 vs 文本层表：谁更像表用谁。

    文本层按阅读顺序拼格，财务报表里的“$”列、并排年份会把列挤塌（077）；
    find_tables 按纸面框切列，列数就是视觉列数。只在数值格明显更多时替换，
    替换不了就保持原路（不拿几何表硬顶）。
    """
    try:
        from .readers import pdf_tables
        from .grid import grid_from_matrix
        mats = pdf_tables.tables(disk)
        if not mats:
            return good
        geoms = []
        for page, m in mats:
            g = grid_from_matrix(m, caption=f"p{page}", page=page, source=fname)
            geoms.append(g)
        if not geoms:
            return good
        n_text = sum(pdf_tables.numeric_cells(g) for g in good)
        n_geom = sum(pdf_tables.numeric_cells(g) for g in geoms)
        cols_text = max((g.col_count for g in good), default=0)
        cols_geom = max((g.col_count for g in geoms), default=0)
        if n_geom >= n_text * 1.1 and cols_geom >= cols_text:
            info["geom"] = {"text": n_text, "geom": n_geom, "cols": [cols_text, cols_geom]}
            return geoms
    except Exception as e:
        info["geom_err"] = f"{type(e).__name__}:{e}"
    return good


def _ensure_grids_core(fname, force_ocr=False):
    """取该文件的表；返回 (grids, info)。走哪条 reader 由本函数决定。"""
    info = {"file": fname, "route": None, "retry": False}
    c = classify(fname)
    info["classify"] = {k: c[k] for k in
                        ("kind", "text_layer", "html_cache", "r2_cache", "pipe_cache")}

    disk = c["disk"]
    # 原始 HTML 才走 DOM occupancy；cache 里的 VLM 伪 HTML 会在
    # html_native 内被拒绝，继续走下面的 OCR 缓存/重识别。
    try:
        from . import html_native
        native_html = html_native.load(fname, disk)
    except Exception:
        native_html = None
    if native_html:
        info["route"] = "html_native"
        return resolve._attach_header_trees(fname, resolve._merge(_clean(native_html))), info

    disk_pdf = None
    if c["kind"] == "pdf" and disk:
        doc = load_pdf(disk, source=fname)
        if not doc.get("garbled") and doc["grids"]:
            good = [g for g in doc["grids"] if quality(g)[0]]
            if good:
                good = _prefer_geom(fname, disk, good, info)
                info["route"] = "pdf_text"
                return resolve._attach_header_trees(fname, resolve._merge(_clean(good))), info
        info["route"] = "pdf_text_bad"
        disk_pdf = disk
    elif c["kind"] == "pdf":
        return [], {**info, "route": "file_missing"}

    if c["html_cache"] and not force_ocr:
        fp = os.path.join(CACHE, f"{fname}.{CACHE_MODEL}.html")
        gs = grids_from_html(open(fp, encoding="utf-8").read(), fname)
        bad = [(g, quality(g)[1]) for g in gs if not quality(g)[0]]
        if gs and not bad:
            gs = _prefer_r2(fname, gs, info)
            info["route"] = info["route"] or "ocr_cache"
            gs = _try_sections(fname, gs, disk, info)
            return resolve._attach_header_trees(fname, resolve._merge(_clean(gs))), info
        info["cached_reason"] = bad[0][1] if bad else "no_table"
        info["retry"] = True

    gs, how = reocr(fname, disk, disk_pdf)
    if how == "failed":
        return [], {**info, "route": "ocr_failed"}
    info["route"] = "ocr_retry" if info.get("retry") else "ocr_fresh"
    info["ok_after"] = any(quality(g)[0] for g in gs)
    gs = _prefer_r2(fname, gs, info)
    return resolve._attach_header_trees(fname, resolve._merge(_clean(gs))), info


def _has_merge(grids):
    """原结果里有没有合并格。有就不许 pipe 那组顶替，structure 题靠合并信息得分。"""
    for g in grids or []:
        for c in getattr(g, "cells", []) or []:
            if (getattr(c, "rowspan", 1) or 1) > 1 or (getattr(c, "colspan", 1) or 1) > 1:
                return True
    return False


@functools.lru_cache(maxsize=256)
def ensure_grids(fname, force_ocr=False):
    """取该文件的表；返回 (grids, info)。全项目唯一取表入口。

    各 reader 出结果后，最后一步做整文件择优：离线读数链（chain_layout.pipe）
    的 sections 若结构明显更好，就用它那组；但原结果带合并格时不换，
    因为 pipe 的 sections 没有 rowspan/colspan，structure 题会因此丢分。
    """
    gs, info = _ensure_grids_core(fname, force_ocr)
    if not gs or not (info.get("classify") or {}).get("pipe_cache"):
        return gs, info
    try:
        pg, _pinfo = pipe_cache.load(fname)
    except Exception as e:
        info["pipe"] = {"error": str(e)[:60]}
        return gs, info
    if not pg:
        return gs, info
    a, b = rank.score(gs), rank.score(pg)
    info["pipe"] = {"base": round(a, 2), "pipe": round(b, 2)}
    if b > a + 0.2 and not _has_merge(gs):
        info["pipe"]["won"] = True
        info["route"] = (info.get("route") or "") + "+pipe"
        return resolve._attach_header_trees(fname, pg), info
    return gs, info
