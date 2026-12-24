"""Run tasks against a model and write one JSON line per attempt."""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import platform
import subprocess
import threading
import time
import traceback
from dataclasses import asdict

from .client import Client
from .registry import Reply, Task, rng_for


def run_case(client: Client, t: Task, seed: int, out_dir: str | None = None) -> dict:
    case = t.build(rng_for(seed, t.id))
    if out_dir:
        case.state["_artifacts"] = os.path.join(out_dir, "artifacts", f"{t.id}-s{seed}")
    msgs = [dict(m) for m in case.messages]
    trace, replies = [], []
    final = Reply()
    for turn in range(case.max_turns):
        r = client.chat(msgs, case.max_tokens, case.tools, case.timeout)
        replies.append(r)
        final = r
        if not (case.tools and r.tool_calls and case.handler):
            break
        msgs.append({"role": "assistant", "content": r.content or "", "tool_calls": r.tool_calls})
        for tc in r.tool_calls:
            name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"]["arguments"] or "{}")
                out = case.handler(name, args, case.state)
            except json.JSONDecodeError:
                args, out = {}, "error: arguments were not valid JSON"
            except Exception as e:  # a tool crash is the model's problem to recover from, not the harness's
                args, out = {}, f"error: {type(e).__name__}: {e}"
            res = str(out)
            trace.append({"turn": turn, "tool": name, "args": args,
                          "result": res if len(res) <= 200_000 else f"[tool result truncated: {len(res)} chars]"})
            msgs.append({"role": "tool", "tool_call_id": tc.get("id") or name, "content": res})
    try:
        score, detail = case.grade(final, trace, case.state)
    except Exception:
        score, detail = 0.0, "grader error: " + traceback.format_exc(limit=1).strip().splitlines()[-1]
    comp = sum((x.usage or {}).get("completion_tokens", 0) for x in replies)
    think = sum(((x.usage or {}).get("completion_tokens_details") or {}).get("reasoning_tokens", 0) for x in replies)
    gen = sum(x.gen_time for x in replies)
    tool_errs = sum(str(e["result"]).startswith("error: arguments were not valid JSON") for e in trace)
    infra = bool(replies) and (final.finish_reason == "error" or (final.finish_reason or "").startswith("http_"))
    return {
        "task": t.id, "suite": t.suite, "seed": seed, "score": round(float(score), 4), "detail": detail,
        "turns": len(replies), "tool_calls": len(trace), "finish": final.finish_reason,
        "attempts": sum(x.attempts for x in replies), "infra_error": infra,
        "completion_tokens": comp, "reasoning_tokens": think,
        "prompt_tokens": sum((x.usage or {}).get("prompt_tokens", 0) for x in replies),
        "ttft": replies[0].ttft if replies else None, "elapsed": round(sum(x.elapsed for x in replies), 2),
        "decode_tps": round(comp / gen, 1) if gen > 0.5 else None,
        "ttfat": getattr(replies[0], "ttfat", None) if replies else None,
        "answer": final.content, "reasoning": final.reasoning,
        "tool_call_errors": tool_errs,
        "trace": trace,
    }


SPEED_PROMPTS = [
    ("short_answer", "In about 150 words, explain what a homelab is. No headings.", 600),
    ("long_code", "Write a complete, well-commented Python implementation of a token-bucket rate limiter class with a thread-safe "
                  "acquire(tokens, timeout) method and a small usage example. Aim for about 120 lines.", 4000),
]


def speed_probe(client: Client) -> list[dict]:
    """Sequential, single-request numbers: time to first token and decode speed with thinking off."""
    out = []
    c = Client(client.url.rsplit("/chat/completions", 1)[0], client.key, client.model, {**client.extra, "reasoning_effort": "none"})
    c.chat([{"role": "user", "content": "Reply with: ok"}], 16)  # warm-up: servers that swap models load this one first
    nonce = f"[run {time.time_ns()}] "                            # a fresh prefix so no prompt cache can answer for the model
    for name, prompt, mt in SPEED_PROMPTS:
        prompt = nonce + prompt
        r = c.chat([{"role": "user", "content": prompt}], mt)
        toks = (r.usage or {}).get("completion_tokens", 0)
        out.append({"probe": name, "ttft": r.ttft, "completion_tokens": toks,
                    "decode_tps": round(toks / r.gen_time, 1) if r.gen_time > 0.2 else None, "finish": r.finish_reason})
    filler = ("The quick brown fox jumps over the lazy dog while the server logs scroll by. " * 1100)
    r = c.chat([{"role": "user", "content": nonce + filler + "\n\nHow many times does the word 'fox' appear above? Just guess a number."}], 20)
    pt = (r.usage or {}).get("prompt_tokens", 0)
    out.append({"probe": "prefill_16k", "prompt_tokens": pt, "ttft": r.ttft,
                "prefill_tps": round(pt / r.ttft, 0) if r.ttft else None, "finish": r.finish_reason})
    # prefill_64k: ~4x the filler of prefill_16k (>= 60K prompt tokens); reports the actual prompt_tokens.
    r = c.chat([{"role": "user", "content": nonce + filler * 4 +
                 "\n\nHow many times does the word 'fox' appear above? Just guess a number."}], 20)
    pt = (r.usage or {}).get("prompt_tokens", 0)
    out.append({"probe": "prefill_64k", "prompt_tokens": pt, "ttft": r.ttft,
                "prefill_tps": round(pt / r.ttft, 0) if r.ttft else None, "finish": r.finish_reason})
    # prefix_cache: an identical ~16K-token prefix, two different short questions; request 2 hits any prompt cache.
    prefix = nonce + ("The quick brown fox jumps over the lazy dog while the server logs scroll by. " * 1100)
    r1 = c.chat([{"role": "user", "content": prefix + "\n\nIn one sentence, what is a homelab?"}], 64)
    r2 = c.chat([{"role": "user", "content": prefix + "\n\nIn one sentence, what is a reverse proxy?"}], 64)
    toks = (r2.usage or {}).get("completion_tokens", 0)
    out.append({"probe": "prefix_cache", "ttft_cold": r1.ttft, "ttft_warm": r2.ttft,
                "prompt_tokens": (r2.usage or {}).get("prompt_tokens", 0),
                "speedup": round(r1.ttft / r2.ttft, 2) if r1.ttft and r2.ttft else None,
                "decode_tps": round(toks / r2.gen_time, 1) if r2.gen_time > 0.2 else None,
                "finish": r2.finish_reason})
    return out


def machine_info() -> dict:
    info = {"host": platform.node(), "os": platform.platform()}
    try:
        info["gpu"] = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                                     capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        pass
    try:
        with open("/proc/meminfo") as f:
            info["ram_gib"] = round(int(f.readline().split()[1]) / 2**20, 1)
    except Exception:
        pass
    return info


def run(client: Client, tasks: list[Task], seeds: list[int], out_dir: str, concurrency: int, meta: dict, speed: bool = True):
    os.makedirs(out_dir, exist_ok=True)
    meta = {**meta, "machine": machine_info(), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "tasks": [t.id for t in tasks],
            "seeds": seeds}
    old = os.path.join(out_dir, "meta.json")
    if not speed and os.path.exists(old):  # resuming: keep the speed numbers measured the first time
        meta["speed"] = json.load(open(old)).get("speed", [])
    if speed:
        print("speed probe ...", flush=True)
        meta["speed"] = speed_probe(client)
        for s in meta["speed"]:
            print("  ", s, flush=True)
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    path = os.path.join(out_dir, "results.jsonl")
    done = set()
    if os.path.exists(path):  # resume an interrupted run
        for line in open(path):
            d = json.loads(line)
            done.add((d["task"], d["seed"]))
    jobs = [(t, s) for s in seeds for t in tasks if (t.id, s) not in done]
    lock = threading.Lock()
    total, n = len(jobs), 0
    t0 = time.monotonic()
    with cf.ThreadPoolExecutor(max_workers=concurrency) as ex, open(path, "a") as out:
        futs = {ex.submit(run_case, client, t, s, out_dir): (t, s) for t, s in jobs}
        for fut in cf.as_completed(futs):
            t, s = futs[fut]
            try:
                res = fut.result()
            except Exception as e:
                res = {"task": t.id, "suite": t.suite, "seed": s, "score": 0.0, "detail": f"harness error: {e}",
                       "attempts": 1, "infra_error": True}
            with lock:
                n += 1
                out.write(json.dumps(res) + "\n"); out.flush()
                print(f"[{n}/{total} {time.monotonic() - t0:6.0f}s] {res['score']:.2f} {t.id} s{s} "
                      f"think={res.get('reasoning_tokens')} {res.get('detail', '')[:90]}", flush=True)
    meta["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    return path
