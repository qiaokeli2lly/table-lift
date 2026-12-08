# -*- coding: utf-8 -*-
"""segcol → gcells.skeleton 适配层的单测。

断言三件事：
1. 044 的 segcol 输出是 7 列 4 行（与金标 batch32.json 一致）；
2. to_skel 的字段能喂给 ocrcells / headflow（键齐全、edges 长度 = n_cols+1）；
3. gcells.skeleton 在断线表上确实走了 segcol 回退（src == "segcol"），
   在正常表 / 多表页上不走（src 缺省）。

跑法：python tests\test_segcol_skel.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FILES = os.path.join(os.environ.get("TABLE_DATA_ROOT", "data"), "files")


def main():
    from solver import gcells, segcol

    ok = True

    # --- 1. 044 断线表 ---
    fp = os.path.join(FILES, "044.jpg")
    ts = segcol.tables(fp)
    print(f"044 segcol 表数={len(ts)}")
    assert len(ts) == 1, f"044 应只判出 1 张表，实际 {len(ts)}"
    t = ts[0]
    print(f"   ncol={t['ncol']} rows={t['rows']}")
    assert t["ncol"] == 7, f"044 列数应为 7，实际 {t['ncol']}"
    assert t["rows"] == 4, f"044 行数应为 4，实际 {t['rows']}"

    sk = segcol.to_skel(t, hsl=segcol.hsegs(fp))
    assert sk is not None
    assert len(sk["edges"]) == sk["n_cols"] + 1, "edges 长度必须 = n_cols+1"
    assert len(sk["rows"]) == sk["n_rows"]
    assert all(len(r["cells"]) >= 1 for r in sk["rows"]), "每行至少一格"
    for r in sk["rows"]:
        assert r["cells"][0][0] >= sk["edges"][0] and r["cells"][-1][1] <= sk["edges"][-1]
    print(f"   to_skel: n_cols={sk['n_cols']} n_rows={sk['n_rows']} "
          f"spans={len(sk['spans'])} vspans={sk['vspans']}")

    # vspans 必须只合该合的 5 列：0 标段编号 / 1 标段名称 / 4 中标价 / 5 工期 / 6 签约时间。
    # 2 中标单位、3 项目经理是真三行数据，合了就是错。
    cols_span = {v[1] for v in sk["vspans"] if v[2] == 3}
    assert cols_span == {0, 1, 4, 5, 6}, f"跨 3 行的列应是 0/1/4/5/6，实际 {sorted(cols_span)}"
    print(f"   跨 3 行列号={sorted(cols_span)} ✓")

    # --- 2. skeleton 真的走了回退 ---
    blocks = gcells.blocks(fp)
    print(f"044 gcells.blocks={len(blocks)}")
    assert blocks, "044 应至少有一个块"
    s2 = gcells.skeleton(fp, blocks[0])
    print(f"   skeleton: n_cols={s2['n_cols']} n_rows={s2['n_rows']} src={s2.get('src', 'geom')}")
    assert s2["n_cols"] == 7 and s2["n_rows"] == 4, "回退没生效"
    assert s2.get("src") == "segcol", "应标记 src=segcol"

    # --- 3. 多表页不回退（014 是 3 张表）---
    fp14 = os.path.join(FILES, "014.jpg")
    ts14 = segcol.tables(fp14)
    b14 = gcells.blocks(fp14)
    print(f"014 segcol 表数={len(ts14)} gcells.blocks={len(b14)}")
    for i, bb in enumerate(b14):
        s = gcells.skeleton(fp14, bb)
        assert s.get("src") != "segcol", f"014 块{i} 不该回退（多表页）"
    print("   014 全部块未回退 ✓")

    print("\n全部断言通过" if ok else "")


if __name__ == "__main__":
    main()
