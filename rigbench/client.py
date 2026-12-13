"""A small OpenAI-compatible streaming client (stdlib only) that also measures time to first token and decode speed."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from .registry import Reply


class Client:
    def __init__(self, base_url: str, api_key: str | None, model: str, extra: dict | None = None,
                 temperature: float | None = None, top_p: float | None = None, seed: int | None = None):
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.key = api_key
        self.model = model
        self.extra = extra or {}
        self.temperature = temperature
        self.top_p = top_p
        self.seed = seed

    def chat(self, messages: list, max_tokens: int, tools: list | None = None, timeout: float = 1800) -> Reply:
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "stream": True,
                "stream_options": {"include_usage": True}, **self.extra}
        for k, v in (("temperature", self.temperature), ("top_p", self.top_p), ("seed", self.seed)):
            if v is not None:  # only sent when set; some servers reject unknown fields
                body[k] = v
        if tools:
            body["tools"] = tools
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        req = urllib.request.Request(self.url, json.dumps(body).encode(), headers)
        r = Reply()
        calls: dict[int, dict] = {}
        t0 = time.monotonic()
        last = None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    if chunk.get("usage"):
                        r.usage = chunk["usage"]
                    for ch in chunk.get("choices") or []:
                        d = ch.get("delta") or {}
                        got = False
                        if d.get("content"):
                            r.content += d["content"]; got = True
                            if r.ttfat is None:  # time to first ANSWER token (thinking excluded)
                                r.ttfat = time.monotonic() - t0
                        rc = d.get("reasoning_content") or d.get("reasoning")
                        if rc:
                            r.reasoning += rc; got = True
                        for tc in d.get("tool_calls") or []:
                            got = True
                            c = calls.setdefault(tc.get("index", 0), {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                            if tc.get("id"):
                                c["id"] = tc["id"]
                            f = tc.get("function") or {}
                            if f.get("name"):
                                c["function"]["name"] += f["name"]
                            if f.get("arguments"):
                                c["function"]["arguments"] += f["arguments"]
                        if got:
                            now = time.monotonic()
                            if r.ttft is None:
                                r.ttft = now - t0
                            last = now
                        if ch.get("finish_reason"):
                            r.finish_reason = ch["finish_reason"]
        except urllib.error.HTTPError as e:
            r.finish_reason = f"http_{e.code}"
            r.content = e.read().decode("utf-8", "replace")[:500]
        except Exception as e:  # timeouts, resets: the task scores 0 and the error is kept
            r.finish_reason = "error"
            r.content = f"{type(e).__name__}: {e}"
        r.elapsed = time.monotonic() - t0
        if r.ttft is not None and last is not None:
            r.gen_time = last - (t0 + r.ttft)
        r.tool_calls = [calls[i] for i in sorted(calls)]
        return r
