"""中英表头词表 + 英文同义替换。

表的列名常是英文、问句是中文（或反之）。纯字符匹配下「住宅客户」只能落到
fingerprint 兜底（按值形状猜列），两个 Total 列形状一样就必然打平。
这里只做**词级对齐**，不做语义猜测：中文词给出等价英文词，供 find_columns
做 token 级打分；英文同义（twice/two）供 find_rows 落到同一行。

依据：TAPAS 的列优先选择（先选列再选格）——列名对齐必须先于取值。
"""

ZH2EN = {
    # 客户类型
    "住宅": ["residential", "household"],
    "居民": ["residential"],
    "家庭": ["household", "residential"],
    "小型商业": ["small commercial"],
    "商业": ["commercial", "business"],
    "企业": ["commercial", "business"],
    # 列/行组
    "内陆": ["inland"],
    "内陆地区": ["inland"],
    "温和": ["mild"],
    "总计": ["total"],
    "合计": ["total"],
    "总数": ["total"],
    "样本量": ["sample size"],
    "样本": ["sample"],
    "总样本量": ["total sample size"],
    "样本总量": ["total sample size"],
    "样本数": ["sample size"],
    # 常见维度
    "城市": ["urban"],
    "农村": ["rural"],
    "乡村": ["rural"],
    "男性": ["male"],
    "女性": ["female"],
    "男": ["male"],
    "女": ["female"],
    "年份": ["year"],
    "年度": ["year"],
    "季度": ["quarter"],
    "月份": ["month"],
    "地区": ["region", "district"],
    "区域": ["region", "area"],
    "类别": ["category", "type"],
    "类型": ["type"],
    "数量": ["quantity", "count"],
    "金额": ["amount", "value"],
    "比例": ["percent", "share", "ratio"],
    "百分比": ["percent"],
    "占比": ["share", "percent"],
}

# 英文同义：问句写法与表里写法不一致时（Twice times a year / Two times a year）
EN_SYN = {
    "twice": "two",
    "thrice": "three",
    "annually": "yearly",
    "yearly": "year",
}

_CJK = None


def _has_cjk(s):
    global _CJK
    if _CJK is None:
        import re
        _CJK = re.compile(r"[\u4e00-\u9fff]")
    return bool(_CJK.search(str(s or "")))


def terms(text):
    """问句里出现的中文词 → 等价英文词列表（按词长降序，先匹配长的）。"""
    q = str(text or "")
    out = []
    for zh in sorted(ZH2EN, key=len, reverse=True):
        if zh in q:
            for en in ZH2EN[zh]:
                if en not in out:
                    out.append(en)
    return out


def expand(text):
    """原文 + 等价英文词，用空格拼接；没有中文就原样返回。"""
    q = str(text or "")
    if not _has_cjk(q):
        return q
    ts = terms(q)
    return (q + " " + " ".join(ts)).strip() if ts else q


def rewrite(text):
    """英文同义替换：用于行标签匹配（Twice → Two）。"""
    q = str(text or "")
    low = q.lower()
    for a, b in EN_SYN.items():
        if a in low:
            q = q + " " + low.replace(a, b)
    return q


def is_ratio(text):
    """问句要的是比例类量（百分比），样本量行不属于它的取值域。"""
    q = str(text or "")
    return any(w in q for w in ("比例", "占比", "百分比", "百分率", "％", "%"))
