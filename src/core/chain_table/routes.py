# -*- coding: utf-8 -*-
"""B2 路由注册表：按题面主题给表型模块排序，不按文件名/题号分支。

当前只作为“影子路由”：
- `order(item)` 默认保持 pipeline 原顺序，答案不受影响；
- `strict_order(item)` 才把命中主题的模块提前，并只保留主题模块 + 通用模块；
- `plan(item)` 输出可审计的路由计划。

模块是否真正接题仍由模块自己的 `solve()` 判断，注册表不产出答案。
"""
from __future__ import annotations

import os
import re

# 57 个单文件专家已归档，通用能力统一由 capabilities._MODS 调度。
# 这里只保留非单文件的通用模块，作为 cap 层之前的轻量前置。
ALL_MODULES = (
    "assortedq", "lateq", "statementq", "scheduleq", "nutritionq", "alloyq",
)

GENERIC_MODULES = ("assortedq", "lateq")

# (组名, 题面主题正则, 模块)。只写主题词，不写文件名/题号。
GROUPS = (
    ("schedule", r"营|Day\s*\d|课程表|周[一二三四五六日]|第[一二三四五六七八九十]节|日程|时间段",
     ("cap_agenda", "cap_camp56q", "cap_primaryscheduleq", "scheduleq")),
    ("course", r"课程|学分|授课|先修|开课|Course\s*(?:Name|Code|Outline)",
     ("cap_courseoutlineq",)),
    ("appliance", r"空调|制冷|室外机|室内机|Air\s*condition",
     ("cap_airconq",)),
    ("services", r"服务|Sample\s*Size|Routine\s*tune|residential",
     ("cap_servicesurveyq",)),
    ("ocrbench", r"OCR|OmniDocBench|OCRBench|UniMERNet|PubTabNet",
     ("cap_glmocrq", "cap_tabbenchq")),
    ("income", r"收入.*系数|coefficient|Age\s*utility|Income\s*\$",
     ("cap_incomecoefq",)),
    ("tablebench", r"FinTabNet|S-TEDS|TEDS|训练数据集|TabStructNet|FLAG-Net",
     ("cap_tabbenchq",)),
    ("finance", r"资产负债|负债|资产|现金流|营业收入|净利润|财务|预算|Balance|Cash\s*Flow|Income\s*Statement|Total\s*Assets",
     ("statementq", "cap_liabilityq", "cap_fin80q", "cap_budgetq", "cap_simpleincomeq",
      "cap_forecastfinanceq", "cap_amazoncashq", "cap_forecastq")),
    ("carnaval", r"桑巴|Carnaval|nota|Agremia|Imp[ée]rio|Grupo\s*Especial",
     ("cap_carnavalq",)),
    ("obligation", r"义务|Povinnosti|predpisy|§|法律依据",
     ("cap_obligationq",)),
    ("spec", r"缝纫|Straight\s*sewing|Zigzag|规格|Qty|Each|设备名称",
     ("cap_spec",)),
    ("doe", r"x3|因子|Factor|Levels|HCMRM",
     ("cap_doeq",)),
    ("nutrition", r"营养|Nutrition|Serving|Calories|%?\s*RI|%?\s*AR",
     ("nutritionq",)),
    ("merged_grid", r"整个表格|merged-cell|Row\s*\d|合并区域|合并块",
     ("cap_mergedgridq",)),
    ("color_layout", r"红色|黄色|绿色|紫色|方块|色块|colored\s*merged-cell",
     ("cap_colorlayout",)),
    ("entryfield", r"entry\s*field|entry_id|first_name|last_name|表头行结构",
     ("cap_entryfieldq",)),
    ("customs", r"报关|关别|征免|许可证|提运单|境外收货人|境内发货人",
     ("cap_customsform",)),
    ("hierarchy", r"一级|二级|分类|产品能力|模型能力|应用能力",
     ("cap_hierarchyq",)),
    ("cohort", r"Control\s*N|Case\s*N|control\s*n|case\s*n|smoker|队列",
     ("cap_cohortq",)),
    ("employee", r"员工|姓名拼音|身份证|国籍|民族|Employee",
     ("cap_employeeq",)),
    ("education", r"体育|Co-Scholastic|TGT|证书要求|课程名称",
     ("cap_educationq",)),
    ("alloy", r"钛合金|工业纯钛|TA\d|化学成分|杂质|名义成分",
     ("alloyq",)),
    ("malaria", r"Malaria|ITN|患病率|就诊次数",
     ("cap_malariaq",)),
    ("grade", r"最高分|最低分|计应|成绩",
     ("cap_gradeq",)),
    ("table13", r"Table\s*13|中文创意写作|Fiction|Lyrics|古诗文",
     ("cap_table13q",)),
    ("table5", r"Table\s*5|Cathedral\s*Peak|low\s*flow",
     ("cap_table5",)),
    ("benchcompare", r"DeepSeek-V4|SimpleQA|Codeforces|Apex|Toolathlon",
     ("cap_benchcompareq",)),
)


def _text(item):
    return str(item.get("question") or "")


def matched_groups(item):
    q = _text(item)
    out = []
    for name, pat, mods in GROUPS:
        if re.search(pat, q, re.I):
            out.append((name, mods))
    return out


def _dedupe(seq):
    seen = set()
    out = []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def strict_order(item):
    """命中主题时只保留主题模块 + 通用模块；未命中时保持原顺序。"""
    hits = matched_groups(item)
    if not hits:
        return list(ALL_MODULES)
    preferred = _dedupe([m for _, mods in hits for m in mods] + list(GENERIC_MODULES))
    return preferred


def order(item):
    """默认影子模式：完全保持 pipeline 原顺序。"""
    if os.environ.get("ROUTE_MODE", "").lower() in ("strict", "on"):
        return strict_order(item)
    return list(ALL_MODULES)


def plan(item):
    hits = matched_groups(item)
    return {
        "groups": [name for name, _ in hits],
        "preferred": _dedupe([m for _, mods in hits for m in mods]),
        "order": order(item),
        "mode": "strict" if os.environ.get("ROUTE_MODE", "").lower() in ("strict", "on") else "shadow",
    }
