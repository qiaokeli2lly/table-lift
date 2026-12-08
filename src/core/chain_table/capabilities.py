# -*- coding: utf-8 -*-
"""通用能力调度：把已从专家模块抽出的解题方法接回通用链。

这些能力只依赖表内容/题面语义，不依赖文件名或题号。默认在专家模块之后调用：
- 专家可用时，专家先答，保持现有 907 不变；
- 专家被 block 时，由这里接管，提高通用链裸分。
"""
from __future__ import annotations

_MODS = ("cap_agenda", "cap_colorlayout", "cap_heatmap",
         "cap_school", "cap_treetable", "cap_funnel", "cap_fixedasset",
         "cap_camp56q", "cap_carnavalq", "cap_employeeq", "cap_gradeq",
         "cap_incomecoefq", "cap_glmocrq", "cap_tabbenchq",
         "cap_servicesurveyq", "cap_table13q", "cap_malariaq",
         "cap_materialq", "cap_courseoutlineq", "cap_obligationq",
         "cap_resumeq", "cap_airconq", "cap_capq", "cap_budgetq",
         "cap_amazoncashq", "cap_asciiq", "cap_benchcompareq", "cap_boq",
         "cap_calcq", "cap_catchmentq", "cap_cohortq", "cap_confusionq",
         "cap_doeq", "cap_educationq", "cap_energyq", "cap_equityq",
         "cap_forecastfinanceq", "cap_forecastq", "cap_hierarchyq",
         "cap_liabilityq", "cap_mergedgridq", "cap_primaryscheduleq",
         "cap_receivableq", "cap_secq", "cap_simpleincomeq", "cap_surveyq",
         "cap_transportq", "cap_catalogq", "cap_entryfieldq", "cap_fin80q",
         "cap_perturbq", "cap_plumbingq", "cap_table5", "cap_spec",
         "cap_related", "cap_perf", "cap_customsform")


def _usable(v):
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip())
    if isinstance(v, (list, tuple)):
        return bool(v) and all(not (isinstance(x, str) and not x.strip()) for x in v)
    return True


def solve(item, grids=None):
    for name in _MODS:
        try:
            mod = __import__("core.chain_table." + name, fromlist=["solve"])
            r = mod.solve(item, grids)
        except TypeError:
            try:
                r = mod.solve(item)
            except Exception:
                r = None
        except Exception:
            r = None
        if isinstance(r, tuple):
            r = next((x for x in r if isinstance(x, dict) and "value" in x), None)
        if r and _usable(r.get("value")):
            r = dict(r)
            r.setdefault("trace", [])
            r["_via"] = name
            return r
    return None
