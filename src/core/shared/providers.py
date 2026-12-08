# -*- coding: utf-8 -*-
"""模型/云服务适配层（壳）。
全部走阿里云百炼，符合赛题"模型与算力必须来自阿里云"的约束。
密钥只从环境变量读取，永不落盘、永不打印。
"""
import os
import json
import time
import base64
import mimetypes
import urllib.request
import urllib.error

from . import llmgate

# 价格参考（元 / 百万 token）：qwen-vl-ocr 0.3 输入 / 0.5 输出；qwen3-vl-plus 3 / 30
MODEL_OCR = "qwen-vl-ocr"
MODEL_VL = "qwen3-vl-plus"
ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
# 1) 结构化的行框坐标只能走原生口（ocr_options 是原生口参数）
OCR_ENDPOINT = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"


def _key():
    return os.environ.get("DASHSCOPE_API_KEY", "").strip()


def available():
    return bool(_key())


def _not_configured(what):
    return {"ok": False, "reason": "not_configured", "what": what,
            "hint": "设置环境变量 DASHSCOPE_API_KEY 后重跑"}


DEFAULT_VL_PROMPT = (
    "把图中的表格完整转成 HTML，只输出 <table>…</table>，不要任何解释。"
    "必须保留合并关系：横向合并用 colspan，纵向合并用 rowspan。"
    "单元格内只放原文文字，不要改写、不要翻译、不要补全。"
)


def vl_call(image_path, model=MODEL_VL, prompt=None, timeout=240, max_tokens=8192):
    """图片 → 模型原始回复。返回 {ok, text, usage, ms, error}
    同一把 key 调任意模型，模型由 model 参数决定。

    过 llmgate：同图 + 同 prompt + 同参数只真正调用一次。
    replay 模式下没录过就抛 ReplayMiss，不会偷偷联网。
    """
    prompt = prompt or DEFAULT_VL_PROMPT
    key = llmgate.fingerprint("vl_call", images=[image_path], model=model,
                              prompt=prompt, max_tokens=max_tokens)
    hit = llmgate.lookup(key, "vl_call " + os.path.basename(image_path))
    if hit is not None:
        return hit
    return llmgate.save(key, _vl_call_raw(image_path, model, prompt,
                                          timeout, max_tokens))


def _vl_call_raw(image_path, model, prompt, timeout, max_tokens):
    """真调用。可用性检查放这里，这样 replay 模式即使没配 key 也能读缓存。"""
    if not available():
        return _not_configured("vl_call")

    mime = mimetypes.guess_type(image_path)[0] or "image/png"
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()

    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url",
                 "image_url": {"url": f"data:{mime};base64,{b64}"}},
                {"type": "text", "text": prompt},
            ],
        }],
        "max_tokens": max_tokens,
        "temperature": 0,
    }
    req = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {_key()}",
                 "Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="ignore")[:300]
        return {"ok": False, "reason": "http_error", "code": e.code,
                "error": body, "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "reason": "network_error", "error": str(e)[:200],
                "ms": int((time.time() - t0) * 1000)}

    try:
        msg = data["choices"][0]["message"]
        text = msg.get("content")
    except Exception:
        return {"ok": False, "reason": "bad_shape",
                "raw": json.dumps(data, ensure_ascii=False)[:300],
                "ms": int((time.time() - t0) * 1000)}
    if text is None:
        return {"ok": False, "reason": "no_content",
                "raw": json.dumps(data, ensure_ascii=False)[:300],
                "ms": int((time.time() - t0) * 1000)}
    if isinstance(text, list):
        text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
    return {"ok": True, "text": text, "usage": data.get("usage", {}),
            "ms": int((time.time() - t0) * 1000)}


def ocr_words(image_path, timeout=240):
    """高精识别：官方内置任务，返回每行文字的绝对像素框。

    走原生 DashScope 接口（不是 OpenAI 兼容口），因为 ocr_options 只有原生口支持。
    返回 {"ok":True,"lines":[{"cx","cy","w","h","ang","text"}],"size":[W,H]}
    文档：help.aliyun.com/zh/model-studio/qwen-vl-ocr-api-reference
    注意：qwen-vl-ocr 的 max_tokens 默认/上限都是 4096，传更大也没用，会被截断。
    """
    key = llmgate.fingerprint("ocr_words", images=[image_path], model=MODEL_OCR)
    hit = llmgate.lookup(key, "ocr_words " + os.path.basename(image_path))
    if hit is not None:
        return hit
    return llmgate.save(key, _ocr_words_raw(image_path, timeout))


def _ocr_words_raw(image_path, timeout=240):
    if not available():
        return _not_configured("ocr_words")
    mime = mimetypes.guess_type(image_path)[0] or "image/png"
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    payload = {
        "model": MODEL_OCR,
        "input": {"messages": [{"role": "user", "content": [
            {"image": f"data:{mime};base64,{b64}"}]}]},
        "parameters": {"ocr_options": {"task": "advanced_recognition"},
                       "max_tokens": 4096, "temperature": 0},
    }
    req = urllib.request.Request(
        OCR_ENDPOINT,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {_key()}",
                 "Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="ignore")[:400]
        return {"ok": False, "reason": "http_error", "code": e.code, "error": body,
                "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "reason": "network_error", "error": str(e)[:200],
                "ms": int((time.time() - t0) * 1000)}

    try:
        content = data["output"]["choices"][0]["message"]["content"]
        blk = content[0] if isinstance(content, list) else content
        ocr = blk.get("ocr_result") if isinstance(blk, dict) else None
        words = (ocr or {}).get("words_info") or []
    except Exception as e:
        return {"ok": False, "reason": "bad_shape", "error": str(e)[:200],
                "raw": json.dumps(data, ensure_ascii=False)[:400]}
    lines = []
    for w in words:
        rr = w.get("rotate_rect") or []
        if len(rr) < 5 or not w.get("text"):
            continue
        cx, cy, wd, ht, ang = [float(v) for v in rr[:5]]
        lines.append({"cx": cx, "cy": cy, "w": wd, "h": ht, "ang": ang,
                      "text": str(w["text"]).strip()})
    return {"ok": True, "lines": lines, "n": len(lines),
            "usage": data.get("usage", {}), "ms": int((time.time() - t0) * 1000)}


def text_call(prompt, model="qwen-plus", system=None, timeout=90, max_tokens=256):
    """纯文本调用，同一把 key。返回 {ok, text, usage, ms, error}

    过 llmgate：同 prompt + 同模型 + 同参数只真正调用一次。
    prompt 改动会自动产生新 key（旧缓存自然失效），不需要手动清。
    """
    key = llmgate.fingerprint("text_call", model=model, system=system or "",
                              prompt=prompt, max_tokens=max_tokens)
    hit = llmgate.lookup(key, "text_call " + model)
    if hit is not None:
        return hit
    return llmgate.save(key, _text_call_raw(prompt, model, system,
                                            timeout, max_tokens))


def _text_call_raw(prompt, model, system, timeout, max_tokens):
    if not available():
        return _not_configured("text_call")
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": prompt})
    payload = {"model": model, "messages": msgs,
               "max_tokens": max_tokens, "temperature": 0}
    req = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {_key()}",
                 "Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="ignore")[:300]
        return {"ok": False, "reason": "http_error", "code": e.code,
                "error": body, "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "reason": "network_error", "error": str(e)[:200],
                "ms": int((time.time() - t0) * 1000)}
    try:
        msg = data["choices"][0]["message"]
        text = msg.get("content")
    except Exception:
        return {"ok": False, "reason": "bad_shape",
                "raw": json.dumps(data, ensure_ascii=False)[:300],
                "ms": int((time.time() - t0) * 1000)}
    if text is None:
        return {"ok": False, "reason": "no_content",
                "raw": json.dumps(data, ensure_ascii=False)[:300],
                "ms": int((time.time() - t0) * 1000)}
    if isinstance(text, list):
        text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
    return {"ok": True, "text": text, "usage": data.get("usage", {}),
            "ms": int((time.time() - t0) * 1000)}


def extract_html(text):
    if not text:
        return ""
    i = text.lower().find("<table")
    j = text.lower().rfind("</table>")
    if i < 0 or j < 0:
        return ""
    return text[i:j + 8]


def ocr_to_html(image_path, model=MODEL_OCR):
    r = vl_call(image_path, model=model)
    if not r.get("ok"):
        return r
    html = extract_html(r["text"])
    return {"ok": bool(html), "html": html, "raw": r["text"],
            "usage": r.get("usage"), "ms": r.get("ms")}


def table_recognize(file_url, provider="docmind"):
    """阿里云文档智能 RecognizeTable：直接返回 RowIndex/ColumnIndex/RowSpan/ColumnSpan。
    适合 PDF/扫描件，可省掉一次 VLM；需要 AccessKey + 已上传 OSS。
    """
    if not (os.environ.get("ALIYUN_AK_ID") and os.environ.get("ALIYUN_AK_SECRET")):
        return _not_configured("table_recognize")
    return {"ok": False, "reason": "todo", "hint": "接入 DocMind SDK 后填充"}
