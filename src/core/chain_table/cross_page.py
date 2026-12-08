# -*- coding: utf-8 -*-
"""跨页/跨栏续表拼接。

只做结构层能验证的事，不按文件名或题号分支：

- 章节标签（一、账面原值 / 二、累计折旧 ...）是续表最稳定的锚点；
- 下一续表可以没有章节标签，但子行顺序仍与上一页的章节骨架对齐；
- 若上一页某章节的子行在下一页全部出现，就用上一页的子行骨架；
  若上一页有下一页没有的子行（例如上一页是另一张表），则保留下一步
  更完整的子行，避免把不同表的行标签混进来。

这里不猜列数、不按表型写死行列，只返回合并后的首列标签。
"""
import re

_SECTION = re.compile(r"^\s*([一二三四五六七八九十]+)\s*[、.．]\s*(.+?)\s*$")
_NUM_MARK = re.compile(r"^\s*\d+\s*[、.．]\s*")


def norm_label(text):
    """行标签的通用排版归一，不改数据。"""
    s = str(text or "").strip()
    s = re.sub(r"\s+", " ", s)
    # PDF 常把中文词拆成多个 word：1．期初余 + 额
    s = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", s)
    s = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=（)", "", s)
    s = s.replace("．", ". ").replace("。", ". ")
    # 章节序号：一. / 一． -> 一、
    s = re.sub(r"^([一二三四五六七八九十]+)\s*[.．]\s*", r"\1、", s)
    # 章节括号限定语（累计折旧（摊销）-> 累计折旧）只去掉短限定语
    s = re.sub(r"^([一二三四五六七八九十]+、[^（]{2,10})（[^）]{1,8}）\s*$", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _is_section(text):
    return bool(_SECTION.match(norm_label(text)))


def split_sections(labels):
    """把首列标签切成 [{title, subs}]；第一个节标题之前的标签归 preamble。"""
    out = []
    cur = {"title": "", "subs": []}
    for raw in labels or []:
        t = norm_label(raw)
        if not t:
            continue
        if _is_section(t):
            if cur["title"] or cur["subs"]:
                out.append(cur)
            cur = {"title": t, "subs": []}
        else:
            cur["subs"].append(t)
    if cur["title"] or cur["subs"]:
        out.append(cur)
    return out


def _strip_num(text):
    return _NUM_MARK.sub("", norm_label(text))


def _match_positions(needle, haystack):
    """needle 的子序列在 haystack 中按顺序出现的最大匹配位置列表。"""
    pos, start = [], 0
    for x in needle:
        hit = None
        for i in range(start, len(haystack)):
            if haystack[i] == x:
                hit = i
                break
        if hit is None:
            continue
        pos.append(hit)
        start = hit + 1
    return pos


def merge_section_headings(prev_labels, next_labels):
    """用上一页的章节骨架给下一页首列补章节标题。

    返回合并后的首列标签；无法可靠对齐时原样返回 next_labels。
    """
    prev = [norm_label(x) for x in (prev_labels or []) if norm_label(x)]
    nxt = [norm_label(x) for x in (next_labels or []) if norm_label(x)]
    if not prev or not nxt:
        return nxt
    ps = [s for s in split_sections(prev) if s["title"]]
    if not ps:
        return nxt

    # 给每个上一页章节在下一页找起点：用该章节的完整子行序列做子序列匹配。
    starts = []
    cursor = 0
    for sec in ps:
        subs = sec["subs"]
        if not subs:
            starts.append(None)
            continue
        best = None
        for i in range(cursor, len(nxt)):
            if nxt[i] != subs[0]:
                continue
            tail = nxt[i:]
            pos = _match_positions(subs, tail)
            score = len(pos)
            if best is None or score > best[0]:
                best = (score, i)
        if best is not None and best[0] >= max(1, len(subs) // 2):
            starts.append(best[1])
            cursor = best[1] + 1
        else:
            starts.append(None)
    if not any(x is not None for x in starts):
        return nxt

    # 按起点切出下一页各章节的子行；没有起点的章节跳过。
    bounds = []
    for i, s in enumerate(starts):
        if s is None:
            bounds.append(None)
            continue
        end = len(nxt)
        for t in starts[i + 1:]:
            if t is not None and t > s:
                end = t
                break
        bounds.append((s, end))

    out = []
    used = set()
    for sec, b in zip(ps, bounds):
        if b is None:
            continue
        s, e = b
        next_subs = [x for x in nxt[s:e] if not _is_section(x)]
        prev_subs = [x for x in sec["subs"] if x]
        prev_clean = [_strip_num(x) for x in prev_subs]
        next_clean = [_strip_num(x) for x in next_subs]
        # 上一页骨架全部能在下一页找到，且下一页多出 >=2 个细节行时，说明
        # 这些行是续页的临时明细（重分类/本期计提等）；回到上一页骨架。
        # 只多 1 行时保留它（正常明细行，例如处置或报废）。
        if (prev_clean and all(x in next_clean for x in prev_clean)
                and len(next_clean) >= len(prev_clean) + 2):
            chosen = prev_subs
        else:
            chosen = next_subs
        title = norm_label(sec["title"])
        if title and title not in used:
            out.append(title)
            used.add(title)
        out.extend(chosen)
    # 下一页自带、但上一页没有对应章节的标题不能丢：插到它后面的第一个
    # 子行之前（子行已在 out 中时）。
    for h in [x for x in nxt if _is_section(x)]:
        if h in out:
            continue
        i = nxt.index(h)
        anchor = next((x for x in nxt[i + 1:] if not _is_section(x)), None)
        if anchor and anchor in out:
            out.insert(out.index(anchor), h)
        else:
            out.append(h)
    return out or nxt
