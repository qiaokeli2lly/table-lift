"""entry field value 表：按 id/entry_id+slug 查 value，并恢复表头结构。"""
from __future__ import annotations

import re

from . import pipe_cache


def _grid(file):
    try:
        gs, _ = pipe_cache.load(file)
    except Exception:
        return None
    need = {"id", "entry_id", "field_id", "slug", "value"}
    for g in gs or []:
        if g.row_count < 3 or g.col_count < len(need):
            continue
        hdr = [(g.text_at(g.occupancy(), 0, c) or "").strip() for c in range(g.col_count)]
        if need <= set(hdr):
            return g
    return None


def _header_map(g):
    occ = g.occupancy()
    return {str(g.text_at(occ, 0, c) or "").strip(): c for c in range(g.col_count)}


def _rows(g):
    hm = _header_map(g)
    out = []
    for r in range(1, g.row_count):
        row = {k: (g.text_at(g.occupancy(), r, c) or "").strip() for k, c in hm.items()}
        if row.get("id") and row.get("entry_id"):
            out.append(row)
    return out


def solve(item):
    q = item.get("question") or ""
    if not any(k in q for k in ("entry field value", "entry_id", "first_name", "last_name", "email_id", "表头行结构")):
        return None
    g = _grid(item.get("file"))
    if g is None:
        return None
    rows = _rows(g)
    if "表头行结构" in q:
        d = g.to_structure_json(header_rows=1)
        return {"value": d, "trace": []}
    m = re.search(r"第\s*(\d+)\s*行.*?([a-z_]+)\s*的\s*value", q)
    if m:
        rid, field = m.group(1), m.group(2)
        for row in rows:
            if row.get("id") == rid and row.get("slug") == field:
                return {"value": row.get("value", ""), "trace": []}
    eid = None
    me = re.search(r"entry_id\s*(?:为|=)\s*(\d+)", q)
    if me:
        eid = me.group(1)
    if eid and "拼成全名" in q:
        vals = {}
        for row in rows:
            if row.get("entry_id") == eid and row.get("slug") in ("first_name", "last_name"):
                vals[row["slug"]] = row.get("value", "")
        if "first_name" in vals and "last_name" in vals:
            return {"value": vals["first_name"] + " " + vals["last_name"], "trace": []}
    if eid and "可见记录行数" in q:
        return {"value": sum(1 for row in rows if row.get("entry_id") == eid), "trace": []}
    if eid:
        mf = re.search(r"的\s*([a-z_]+)", q)
        if mf:
            field = mf.group(1)
            for row in rows:
                if row.get("entry_id") == eid and row.get("slug") == field:
                    return {"value": row.get("value", ""), "trace": []}
    return None
