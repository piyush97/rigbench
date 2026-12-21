"""A metering reverse proxy between an agent harness and the model gateway.

Every harness talks to its own proxy on 127.0.0.1, so each attempt gets the same measurements no matter what the
harness reports itself: how many model requests it made, prompt / output / thinking tokens, cached prompt tokens, tool
calls the model asked for, time to first byte and wall time per request.

The proxy also
- swaps in the real API key, so harness configs only ever hold a dummy one;
- pins the model, so a harness's side calls (titles, summaries, a "small model") hit the model under test too;
- asks OpenAI-style chat streams to include usage (stream_options.include_usage).

It speaks whatever the gateway speaks; usage is parsed from OpenAI chat completions, OpenAI responses and Anthropic
messages, streamed or not.
"""
from __future__ import annotations

import http.client
import http.server
import json
import threading
import time
import urllib.parse

HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding",
       "upgrade", "content-length", "host", "accept-encoding"}
MAX_KEEP = 8 * 2**20  # bytes of response kept per request for parsing


def _events(raw: bytes, ctype: str):
    """Yield the JSON objects in a response body: SSE data lines, or the one JSON document."""
    text = raw.decode("utf-8", "replace")
    if "event-stream" in ctype or text.lstrip().startswith(("data:", "event:")):
        for line in text.splitlines():
            if line.startswith("data:"):
                d = line[5:].strip()
                if d and d != "[DONE]":
                    try:
                        yield json.loads(d)
                    except json.JSONDecodeError:
                        pass
    else:
        try:
            yield json.loads(text)
        except json.JSONDecodeError:
            pass


def parse_usage(raw: bytes, ctype: str) -> dict:
    """Normalise usage and tool calls from any of the three wire formats."""
    u = {"prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0, "cached_tokens": 0, "tool_calls": 0,
         "stop": None}
    anth = {}
    for ev in _events(raw, ctype):
        if not isinstance(ev, dict):
            continue
        t = ev.get("type", "")
        # ---- Anthropic messages
        if t == "message_start":
            anth.update({k: v for k, v in (ev.get("message", {}).get("usage") or {}).items() if v})
        elif t == "message_delta":
            anth.update({k: v for k, v in (ev.get("usage") or {}).items() if v})
            u["stop"] = (ev.get("delta") or {}).get("stop_reason") or u["stop"]
        elif t == "content_block_start" and (ev.get("content_block") or {}).get("type") == "tool_use":
            u["tool_calls"] += 1
        elif ev.get("type") == "message" and "content" in ev and "usage" in ev:  # non-streamed Anthropic
            anth.update({k: v for k, v in (ev.get("usage") or {}).items() if v})
            u["tool_calls"] += sum(1 for c in ev.get("content") or [] if c.get("type") == "tool_use")
            u["stop"] = ev.get("stop_reason")
        # ---- OpenAI responses
        elif t in ("response.completed", "response.incomplete", "response.failed") or ev.get("object") == "response":
            r = ev.get("response", ev)
            ru = r.get("usage") or {}
            u["prompt_tokens"] = ru.get("input_tokens", 0) or 0
            u["completion_tokens"] = ru.get("output_tokens", 0) or 0
            u["reasoning_tokens"] = (ru.get("output_tokens_details") or {}).get("reasoning_tokens", 0) or 0
            u["cached_tokens"] = (ru.get("input_tokens_details") or {}).get("cached_tokens", 0) or 0
            u["tool_calls"] = sum(1 for o in r.get("output") or [] if str(o.get("type", "")).endswith("call"))
            u["stop"] = r.get("status")
        # ---- OpenAI chat completions
        elif "choices" in ev or ev.get("object", "").startswith("chat.completion"):
            for ch in ev.get("choices") or []:
                d = ch.get("delta") or ch.get("message") or {}
                u["tool_calls"] += sum(1 for tc in d.get("tool_calls") or [] if tc.get("id") or "message" in ch)
                u["stop"] = ch.get("finish_reason") or u["stop"]
            cu = ev.get("usage") or {}
            if cu:
                u["prompt_tokens"] = cu.get("prompt_tokens", 0) or 0
                u["completion_tokens"] = cu.get("completion_tokens", 0) or 0
                u["reasoning_tokens"] = (cu.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0
                u["cached_tokens"] = (cu.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
    if anth:
        cached = (anth.get("cache_read_input_tokens") or 0)
        u["prompt_tokens"] = (anth.get("input_tokens") or 0) + cached + (anth.get("cache_creation_input_tokens") or 0)
        u["completion_tokens"] = anth.get("output_tokens") or 0
        u["cached_tokens"] = cached
    return u


def first_agent_prompt(calls: list[dict]) -> int | None:
    """Prompt size of the first real agent request: the harness's system prompt, tool definitions and the task.
    Side calls (session titles, summaries) offer no tools and come first in some harnesses, so they're skipped.
    Records saved before `tools_offered` existed fall back to the first request that called a tool."""
    ok = [c for c in calls if c.get("prompt_tokens")]
    for c in ok:
        if c.get("tools_offered") if "tools_offered" in c else c.get("tool_calls"):
            return c["prompt_tokens"]
    return ok[0]["prompt_tokens"] if ok else None


class MeterProxy:
    """Start with .start(); read .calls; .url is the base to give the harness (no trailing slash)."""

    def __init__(self, upstream: str, key: str, model: str | None = None, timeout: float = 1800):
        self.up = urllib.parse.urlsplit(upstream.rstrip("/"))
        self.key, self.model, self.timeout = key, model, timeout
        self.calls: list[dict] = []
        self.lock = threading.Lock()
        proxy = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _forward(self):
                n = int(self.headers.get("content-length") or 0)
                body = self.rfile.read(n) if n else b""
                path = self.path
                if self.up_prefix and not path.startswith(self.up_prefix + "/"):
                    path = self.up_prefix + path
                rec = {"t": time.time(), "method": self.command, "path": self.path.split("?")[0], "status": None,
                       "ttfb": None, "elapsed": None, "model_asked": None}
                if body and "json" in (self.headers.get("content-type") or "json"):
                    try:
                        j = json.loads(body)
                        if isinstance(j, dict):
                            rec["model_asked"] = j.get("model")
                            rec["tools_offered"] = len(j.get("tools") or [])
                            if proxy.model and "model" in j:
                                j["model"] = proxy.model
                            if j.get("stream") and "/chat/completions" in path:
                                j["stream_options"] = {**(j.get("stream_options") or {}), "include_usage": True}
                            body = json.dumps(j).encode()
                    except json.JSONDecodeError:
                        pass
                headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP | {"authorization", "x-api-key"}}
                headers["Authorization"] = f"Bearer {proxy.key}"
                headers["x-api-key"] = proxy.key
                headers["Content-Length"] = str(len(body))
                cls = http.client.HTTPSConnection if proxy.up.scheme == "https" else http.client.HTTPConnection
                conn = cls(proxy.up.netloc, timeout=proxy.timeout)
                t0 = time.monotonic()
                kept = bytearray()
                try:
                    conn.request(self.command, path, body=body or None, headers=headers)
                    resp = conn.getresponse()
                    rec["status"] = resp.status
                    self.send_response(resp.status)
                    for k, v in resp.getheaders():
                        if k.lower() not in HOP:
                            self.send_header(k, v)
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    while True:
                        chunk = resp.read1(65536)
                        if not chunk:
                            break
                        if rec["ttfb"] is None:
                            rec["ttfb"] = round(time.monotonic() - t0, 3)
                        if len(kept) < MAX_KEEP:
                            kept += chunk
                        self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                    ctype = resp.getheader("content-type") or ""
                    if self.command == "POST":
                        rec.update(parse_usage(bytes(kept), ctype))
                        if resp.status >= 400:
                            rec["error"] = bytes(kept[:400]).decode("utf-8", "replace")
                except (BrokenPipeError, ConnectionResetError):
                    rec["error"] = "client went away"
                except Exception as e:  # the harness sees a failed request; the record keeps why
                    rec["error"] = f"{type(e).__name__}: {e}"
                    if rec["status"] is None:
                        try:
                            msg = json.dumps({"error": {"message": f"rigbench proxy: {rec['error']}"}}).encode()
                            self.send_response(502)
                            self.send_header("Content-Type", "application/json")
                            self.send_header("Content-Length", str(len(msg)))
                            self.end_headers()
                            self.wfile.write(msg)
                        except Exception:
                            pass
                finally:
                    conn.close()
                    rec["elapsed"] = round(time.monotonic() - t0, 3)
                    if self.command == "POST":
                        with proxy.lock:
                            proxy.calls.append(rec)

            do_POST = do_GET = do_PUT = do_DELETE = do_PATCH = _forward

        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass  # a harness hanging up mid-request is its business; the record already says so

        Handler.up_prefix = self.up.path.rstrip("/")
        self.server = Server(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> "MeterProxy":
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def summary(self) -> dict:
        """Totals over the model requests this attempt made."""
        with self.lock:
            cs = [c for c in self.calls if c.get("status") and c["status"] < 400]
            errs = [c for c in self.calls if not c.get("status") or c["status"] >= 400]
        tot = lambda k: sum(c.get(k) or 0 for c in cs)
        gen = sum(max(0.0, (c.get("elapsed") or 0) - (c.get("ttfb") or 0)) for c in cs)
        comp = tot("completion_tokens")
        return {
            "requests": len(cs), "request_errors": len(errs),
            "prompt_tokens": tot("prompt_tokens"), "completion_tokens": comp, "reasoning_tokens": tot("reasoning_tokens"),
            "cached_tokens": tot("cached_tokens"), "tool_calls": tot("tool_calls"),
            "first_prompt_tokens": first_agent_prompt(cs),
            "max_prompt_tokens": max((c.get("prompt_tokens") or 0 for c in cs), default=None),
            "ttft": cs[0].get("ttfb") if cs else None,
            "model_time": round(sum(c.get("elapsed") or 0 for c in cs), 2),
            "decode_tps": round(comp / gen, 1) if gen > 0.5 else None,
            "models_asked": sorted({str(c.get("model_asked")) for c in self.calls if c.get("model_asked")}),
            "paths": sorted({c["path"] for c in self.calls}),
        }
