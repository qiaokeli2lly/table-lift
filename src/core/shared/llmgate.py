# -*- coding: utf-8 -*-
"""LLM 调用的模式闸门 + 请求指纹缓存。

为什么需要它
------------
LLM 在 temperature=0 下也不保证逐字节复现：GPU 批处理的浮点非结合性、
MoE 路由、后端版本漂移，都会让同一个请求在两次运行里给出不同文本
（有实测：1000 次同一 prompt 可产生 80 种输出）。所以「结果可复现」
这件事不能指望模型，只能指望缓存——把完整请求哈希后存起来，下次原样返回。

这也是回归测试成立的前提：代码逻辑必须可复现，模型输出必须被冻结。

三种模式（环境变量 PIPE_MODE）
------------------------------
  warm    默认。查缓存 → 命中即返；未命中调用真函数并写缓存。
  replay  只读缓存，未命中抛 ReplayMiss。绝不联网。回归测试用这个。
  clean   不读缓存，总是调用真函数；仍然写缓存（供之后 replay 用）。

缓存 key
--------
  sha256(接口名 + 模型 + 生成参数 + 输入内容字节)

输入按「内容哈希」参与，不看路径、不看 mtime——同一份文件换个位置或改个
时间戳不该造成 miss；内容变一个字节必须 miss。这是内容寻址缓存的基本
要求（Nix / Guix / Gradle / OxyMake 同一套做法）。

一条铁律
--------
replay 未命中必须抛异常，不许静默降级去联网。否则你以为在测回放，其实
在测实时调用，回归结论是假的。
"""
import hashlib
import json
import os

from ..paths import PROJ

CACHE_DIR = os.path.join(PROJ, "cache", "llm")
MODES = ("warm", "replay", "clean")

_STAT = {"hit": 0, "miss": 0, "save": 0}


class ReplayMiss(RuntimeError):
    """replay 模式下缓存未命中。这是硬错误：说明本轮回归不可信。"""

    def __init__(self, key, desc=""):
        super().__init__(
            "replay 模式缓存未命中：%s (key=%s)\n"
            "  可能是：① 录制时这条请求没成功过；② 输入内容变了；③ prompt/参数变了。\n"
            "  处理：先用 PIPE_MODE=warm 完整跑一次把缓存录下来，再切 replay。"
            % (desc or "(unknown)", key[:12])
        )
        self.key = key
        self.desc = desc


def mode():
    m = (os.environ.get("PIPE_MODE") or "warm").strip().lower()
    return m if m in MODES else "warm"


def reset_stats():
    for k in _STAT:
        _STAT[k] = 0


def stats():
    return dict(_STAT)


def summary():
    s = stats()
    flag = ""
    if mode() == "replay" and s["miss"]:
        flag = "  ← 有未命中，本轮结果不能作为回归基线"
    return ("[llm] mode=%s 命中=%d 未命中=%d 新写=%d%s"
            % (mode(), s["hit"], s["miss"], s["save"], flag))


def _file_digest(path):
    """文件内容哈希。

    故意不做 mtime 记忆：mtime 精度只到秒，同一秒内改写内容会命中旧摘要，
    这正是 mtime 不能当内容代理的原因。92 个文件全量哈希只要几十毫秒。
    """
    try:
        os.stat(path)
    except OSError:
        return "missing"
    d = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            d.update(chunk)
    return d.hexdigest()


def fingerprint(name, images=(), **params):
    """把一次请求压成内容指纹。字段排序序列化，保证同输入同 key。

    images 里的路径只用于读内容，不参与身份——同内容不同路径应得同一个 key。
    """
    payload = {
        "v": 1,                       # key 格式版本；改结构就 bump，等于全量作废
        "api": name,
        "params": {k: params[k] for k in sorted(params)},
        "images": [{"sha256": _file_digest(p)} for p in images],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _path(key):
    return os.path.join(CACHE_DIR, key[:2], key + ".json")


def lookup(key, desc=""):
    """返回缓存结果或 None。replay 未命中抛 ReplayMiss。

    clean 模式直接跳过读——它要测的是「完全不依赖历史」的结果。
    """
    if mode() != "clean":
        fp = _path(key)
        if os.path.exists(fp):
            try:
                with open(fp, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    _STAT["hit"] += 1
                    return data
            except Exception:
                pass
    _STAT["miss"] += 1
    if mode() == "replay":
        raise ReplayMiss(key, desc)
    return None


def save(key, out):
    """只缓存成功结果；失败不写，免得一次网络抖动被永久固化。

    写盘前把 ms 归零：耗时是诊断信息不是结果，留着会让两次运行天然不同。
    """
    if not (isinstance(out, dict) and out.get("ok")):
        return out
    out = dict(out)
    out["ms"] = 0
    try:
        fp = _path(key)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        tmp = fp + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, sort_keys=True)
        os.replace(tmp, fp)
        _STAT["save"] += 1
    except Exception:
        pass
    return out
