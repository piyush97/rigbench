"""Build the data the dashboard reads, and serve the repo so the page can load it.

The page (dashboard/index.html) is static. It reads two generated files:

- dashboard/data/runs.json: every run's meta and a slim row per attempt (no answers),
  the task list, the profile weights and any committed verdicts (reviews/verdicts.json).
- dashboard/data/prompts.json: each task's prompt per seed, regenerated from the current
  code and cut to PROMPT_CHARS so a 300K-token haystack doesn't ship whole.

Answers, reasoning and tool traces stay in results/<run>/results.jsonl; the page fetches a
run's file the first time you open one of its attempts.
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import webbrowser

from .registry import load_suites, rng_for

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLIM = ("task", "suite", "seed", "score", "detail", "turns", "tool_calls", "finish", "completion_tokens",
        "reasoning_tokens", "prompt_tokens", "ttft", "ttfat", "elapsed", "decode_tps", "attempts", "infra_error",
        # harness runs only
        "cached_tokens", "first_prompt_tokens", "max_prompt_tokens", "request_errors", "model_time")
PROMPT_CHARS = 6000


def _runs(results_dir: str):
    for name in sorted(os.listdir(results_dir)):
        d = os.path.join(results_dir, name)
        meta_p, rows_p = os.path.join(d, "meta.json"), os.path.join(d, "results.jsonl")
        if not (os.path.isfile(meta_p) and os.path.isfile(rows_p)):
            continue
        meta = json.load(open(meta_p))
        rows = [json.loads(l) for l in open(rows_p) if l.strip()]
        if not rows:
            continue
        shots, files = {}, {}
        art = os.path.join(d, "artifacts")
        if os.path.isdir(art):
            for sub in sorted(os.listdir(art)):
                kept = [p for p in ("workspace.diff", "stdout.txt", "stderr.txt", "requests.json")
                        if os.path.isfile(os.path.join(art, sub, p))]
                if kept:  # harness runs: what the harness changed and what it printed
                    files[sub] = {p: f"results/{name}/artifacts/{sub}/{p}" for p in kept}
                pngs = sorted((p for p in os.listdir(os.path.join(art, sub)) if p.startswith("shot-") and p.endswith(".png")),
                              key=lambda p: int(p[5:-4]) if p[5:-4].isdigit() else 0)
                if pngs:
                    shots[sub] = f"results/{name}/artifacts/{sub}/{pngs[-1]}"
        slim = [{k: r.get(k) for k in SLIM if k in r} for r in rows]
        yield {"id": name, "meta": meta, "rows": slim, "shots": shots, "files": files}


def _prompt_text(case) -> str:
    parts = []
    for m in case.messages:
        c = m.get("content")
        if isinstance(c, list):  # multimodal: keep the text parts
            c = "\n".join(p.get("text", "") for p in c if isinstance(p, dict))
        parts.append(f"[{m.get('role', '?')}]\n{c or ''}")
    text = "\n\n".join(parts)
    if len(text) > PROMPT_CHARS:
        cut = len(text) - PROMPT_CHARS
        text = text[:PROMPT_CHARS // 2] + f"\n\n… {cut:,} characters cut …\n\n" + text[-PROMPT_CHARS // 2:]
    return text


def build(out_dir: str | None = None, profile_name: str = "piyush") -> str:
    out_dir = out_dir or os.path.join(HERE, "dashboard", "data")
    os.makedirs(out_dir, exist_ok=True)
    from .harness.tasks import WS_TASKS
    tasks = load_suites()
    runs = list(_runs(os.path.join(HERE, "results")))

    prof_p = os.path.join(HERE, "profiles", profile_name + ".json")
    weights = json.load(open(prof_p))["weights"] if os.path.exists(prof_p) else {}
    rev_p = os.path.join(HERE, "reviews", "verdicts.json")
    verdicts = json.load(open(rev_p)) if os.path.exists(rev_p) else {}

    data = {
        "weights": weights,
        "profile": profile_name,
        "tasks": {t.id: {"title": t.title, "suite": t.suite, "tags": list(t.tags)} for t in [*tasks.values(), *WS_TASKS.values()]},
        "runs": runs,
        "verdicts": verdicts,
    }
    with open(os.path.join(out_dir, "runs.json"), "w") as f:
        json.dump(data, f, separators=(",", ":"))

    prompts = {}
    wanted = {(r["task"], r["seed"]) for run in runs for r in run["rows"]}
    for tid, seed in sorted(wanted):
        if tid in WS_TASKS:
            case = WS_TASKS[tid].build(rng_for(seed, tid))
            listing = "\n".join(f"  {p}" for p in sorted(case.files))
            prompts[f"{tid}|{seed}"] = f"[user]\n{case.prompt}\n\n[workspace files]\n{listing}"
            continue
        if tid not in tasks:
            continue
        try:
            prompts[f"{tid}|{seed}"] = _prompt_text(tasks[tid].build(rng_for(seed, tid)))
        except Exception as e:  # a task that can't rebuild shouldn't stop the dashboard
            prompts[f"{tid}|{seed}"] = f"(could not rebuild this prompt: {e})"
    with open(os.path.join(out_dir, "prompts.json"), "w") as f:
        json.dump(prompts, f, separators=(",", ":"))
    return out_dir


def serve(port: int = 8765, open_browser: bool = True):
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=HERE)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    url = f"http://127.0.0.1:{port}/dashboard/"
    print(f"dashboard: {url}  (Ctrl-C to stop)")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
