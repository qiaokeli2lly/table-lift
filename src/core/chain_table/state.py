# -*- coding: utf-8 -*-
"""增量状态：已解的不再重跑。

规则（三条同时满足才跳过）：
1) 该题上一轮状态是 ok（出了答案且过自检）；
2) 解题文件没变（mtime + size 指纹一致）；
3) 链路版本号没变（改了算法就整体失效，避免沿用旧答案）。
"""
from ..paths import FILES as _FILES, DATA_ROOT as _DATA_ROOT, OUT_DIR as _OUT_DIR
import hashlib
import json
import os

from ..shared.paths import PROJ as _PROJ

VERSION = "v2.60"
STATE = os.path.join(_PROJ, "out", "state.json")

# 题面只给文件名，指纹要落到真实数据目录上，否则 os.stat 失败 → sig 恒为空 → 增量失效
DATA_DIRS = [_FILES]


def resolve_path(path):
    if not path:
        return ""
    if os.path.isabs(path):
        return path
    for d in DATA_DIRS:
        p = os.path.join(d, path)
        if os.path.exists(p):
            return p
    return path


def file_sig(path):
    try:
        st = os.stat(resolve_path(path))
    except OSError:
        return ""
    return hashlib.md5(f"{st.st_mtime_ns}:{st.st_size}".encode()).hexdigest()[:12]


def load():
    if not os.path.exists(STATE):
        return {}
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {}


def save(state):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def skip(state, qid, path):
    s = state.get(str(qid))
    return bool(s and s.get("status") == "ok" and s.get("sig") == file_sig(path)
                and s.get("ver") == VERSION and s.get("answer") not in (None, ""))


def mark(state, qid, path, answer, status="ok"):
    state[str(qid)] = {"sig": file_sig(path), "ver": VERSION,
                       "status": status, "answer": answer}
    return state


















