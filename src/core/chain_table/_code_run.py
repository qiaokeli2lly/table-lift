# -*- coding: utf-8 -*-
"""执行代码路径生成的函数：独立进程 + 隔离模式 + stdin 传参 + stdout 回 JSON。

不导入项目内任何模块，避免生成代码碰到文件系统与网络。
"""
import json
import sys


def _plain(v):
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


def main():
    try:
        payload = json.loads(sys.stdin.read())
        code = payload.get("code") or ""
        rows = payload.get("rows") or []
        ns = {"__name__": "table_code"}
        exec(compile(code, "<generated>", "exec"), ns)
        fn = ns.get("answer")
        if not callable(fn):
            print(json.dumps({"ok": False, "error": "no_answer"}))
            return
        print(json.dumps({"ok": True, "value": _plain(fn(rows))}, ensure_ascii=False))
    except Exception as e:
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}:{e}"[:200]},
                         ensure_ascii=False))


if __name__ == "__main__":
    main()
