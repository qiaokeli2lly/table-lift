# -*- coding: utf-8 -*-
"""cjktext.tidy 的单测：只删中文/数字之间的单个空格。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CASES = [
    # (输入, 期望, 说明)
    ("中标 单位", "中标单位", "汉字之间删"),
    ("合同签订之 日起至2024 年12月31 日", "合同签订之日起至2024年12月31日", "汉字↔数字都删（金标记法）"),
    ("标段（包）编号", "标段（包）编号", "全角括号本来就是中文标点，无空格可删"),
    ("≤(24000) BTU", "≤(24000) BTU", "英中之间保留"),
    ("very happy", "very happy", "英文单词之间保留"),
    ("中  文", "中  文", "两个以上空格保留（排版对齐用）"),
    ("10.41%", "10.41%", "纯数字无空格"),
    ("2024 年 12 月", "2024年12月", "数字与中文之间删"),
    ("BTU/h 制冷", "BTU/h 制冷", "拉丁字母与汉字之间保留"),
    ("", "", "空串"),
    ("A330481062000048800 1001", "A3304810620000488001001", "编号折行产生的空格要删（金标是连着的）"),
]


def main():
    from solver.cjktext import tidy

    bad = 0
    for src, want, why in CASES:
        got = tidy(src)
        ok = got == want
        if not ok:
            bad += 1
        print(f"{'OK ' if ok else 'FAIL'} {why:22s} {src!r} -> {got!r}")
        if not ok:
            print(f"     期望 {want!r}")
    print()
    if bad:
        raise SystemExit(f"{bad} 条不符合预期")
    print(f"全部 {len(CASES)} 条通过")


if __name__ == "__main__":
    main()
