"""A small OpenAI-compatible streaming client (stdlib only) that also measures time to first token and decode speed.

Transient failures (429, 5xx, timeouts, connection resets, a stream that dies
before any token) are retried with exponential backoff: a dropped connection
should not be scored as a wrong answer. Once any token has arrived the reply
is final — a mid-stream failure is kept as-is, so retries never duplicate
partial answers. `Reply.attempts` records how many tries it took, and
`finish_reason` stays `http_<code>` / `error` when every attempt failed.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from .registry import Reply

RETRYABLE_HTTP = (408, 429, 500, 502, 503, 504)


class Client:
    def __init__(self, base_url: str, api_key: str | None, model: str, extra: dict | None = None,
                 temperature: float | None = None, top_p: float | None = None, seed: int | None = None,
                 retries: int = 3, backoff: float = 1.0):
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.key = api_key
        self.model = model
        self.extra = extra or {}
        self.temperature = temperature
        self.top_p = top_p
        self.seed = seed
        self.retries = max(1, retries)  # total attempts, not extra tries
        self.backoff = backoff          # seconds, doubled per retry, capped at 30
        self._sleep = time.sleep        # patchable in tests

    def _body(self, messages: list, max_tokens: int, tools: list | None) -> dict:
        body = {"model": self.model, "messages": messages, "max_tokens": max_tokens, "stream": True,
                "stream_options": {"include_usage": True}, **self.extra}
        for k, v in (("temperature", self.temperature), ("top_p", self.top_p), ("seed", self.seed)):
            if v is not None:  # only sent when set; some servers reject unknown fields
                body[k] = v
        if tools:
            body["tools"] = tools
        return body

    @staticmethod
    def _retryable(r: Reply) -> bool:
        """Retry only before the first token: ttft set (or a tool call seen) means a real reply started."""
        if r.ttft is not None or r.tool_calls:
            return False
        if r.finish_reason and r.finish_reason.startswith("http_"):
            try:
                return int(r.finish_reason[5:]) in RETRYABLE_HTTP
            except ValueError:
                return False
        return r.finish_reason == "error"

    def _attempt(self, messages: list, max_tokens: int, tools: list | None, timeout: float) -> Reply:
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        req = urllib.request.Request(self.url, json.dumps(self._body(messages, max_tokens, tools)).encode(), headers)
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
            try:
                r.content = e.read().decode("utf-8", "replace")[:500]
            except Exception:
                r.content = ""
        except Exception as e:  # timeouts, resets, bad JSON: the task scores 0 and the error is kept
            r.finish_reason = "error"
            r.content = f"{type(e).__name__}: {e}"
        r.elapsed = time.monotonic() - t0
        if r.ttft is not None and last is not None:
            r.gen_time = last - (t0 + r.ttft)
        r.tool_calls = [calls[i] for i in sorted(calls)]
        return r

    def chat(self, messages: list, max_tokens: int, tools: list | None = None, timeout: float = 1800) -> Reply:
        r = self._attempt(messages, max_tokens, tools, timeout)
        total_elapsed = r.elapsed
        attempt = 1
        while attempt < self.retries and self._retryable(r):
            attempt += 1
            self._sleep(min(30.0, self.backoff * 2 ** (attempt - 2)))
            nxt = self._attempt(messages, max_tokens, tools, timeout)
            total_elapsed += nxt.elapsed
            r = nxt
        r.attempts = attempt
        r.elapsed = total_elapsed
        return r
