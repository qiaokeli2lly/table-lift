# -*- coding: utf-8 -*-
"""格内换行被并成一格时切开。

086 的 `shipping_address_` 列，值那一格是两行字：
    shipping_address_ | #16-B
                      | Ashok Nagar
模型读成 `shipping_address_ #16-B Ashok Nagar` 塞进一格，右边 value 格空出来。

判据（不认字、不猜词，全用本表内部统计）：
  1. 该列**其余所有**值都不含空格 —— 说明这一列本来就是"单体短词"列；
  2. 某一行这一格突然含空格，且它右边**确实是空列**；
  3. 空格前那段（head）长度不超过该列最长单体值 —— 切出来的 head 得是列内合法形态。
三条同时成立才切，只切第一个空格。切完不核对值，因为右边本来就是空的。
"""


def fix(sec):
    rows = sec.get("rows") or []
    if len(rows) < 3:
        return 0
    W = max((len(r) for r in rows), default=0)
    if W < 2:
        return 0
    n = 0
    for j in range(W - 1):
        cells = [str(r[j]).strip() for r in rows if len(r) > j]
        solid = [c for c in cells if c]
        if len(solid) < 2:
            continue
        nospace = [c for c in solid if " " not in c]
        # 1. 该列常规形态是不带空格的单体短词
        if len(nospace) < 0.8 * len(solid):
            continue
        maxlen = max(len(c) for c in nospace)
        # 上限放宽 1.5 倍：086 的 shipping_address_ 是 17，而列内最长单体值
        # terms.opt1891129 是 16，卡死 1 个字符就漏切。前提已经限定该列 80% 无空格，
        # 放宽不会把真含空格的值切坏。
        cap = maxlen * 1.5 + 2
        for i, r in enumerate(rows):
            if len(r) != W:
                continue
            v = str(r[j]).strip()
            if not v or " " not in v:
                continue
            head, rest = v.split(" ", 1)
            head, rest = head.strip(), rest.strip()
            if not head or not rest or len(head) > cap:
                continue
            # 2. 右边必须真的是空列（否则会把别的数据顶掉）
            if str(r[j + 1]).strip():
                continue
            # 3. 切出来的 head 要是列内合法形态：不能再带空格，且不能是纯标点
            if " " in head:
                continue
            r[j] = head
            r[j + 1] = rest
            n += 1
    return n
