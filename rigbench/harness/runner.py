"""Run workspace tasks through agent harnesses: one results directory per harness, same layout as `rigbench run`.

Per attempt: build the task's files in a fresh git repo, start a metering proxy, launch the harness headless with a
private HOME, wait (with a timeout that kills the whole process group), then grade the directory it left behind.
stdout, stderr, the workspace diff and every model request are kept under artifacts/<task>-s<seed>/.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import traceback

from ..registry import rng_for
from ..runner import machine_info
from .adapters import HARNESSES, Ctx, Harness
from .proxy import MeterProxy, first_agent_prompt
from .tasks import WS_TASKS, WsTask, materialise

KEEP_OUT = 2 * 2**20  # bytes of harness stdout/stderr kept per attempt
GIT = ["git", "-c", "user.name=rigbench", "-c", "user.email=rigbench@localhost", "-c", "commit.gpgsign=false"]


def git(ws: str, *args) -> str:
    return subprocess.run([*GIT, *args], cwd=ws, capture_output=True, text=True, timeout=60).stdout


def run_attempt(h: Harness, t: WsTask, seed: int, upstream: str, key: str, model: str, out_dir: str, opts: dict) -> dict:
    case = t.build(rng_for(seed, t.id))
    base = tempfile.mkdtemp(prefix=f"rb-{h.name}-{t.id.split('.')[-1]}-s{seed}-")
    ws, home = os.path.join(base, "ws"), os.path.join(base, "home")
    os.makedirs(home)
    materialise(case, ws)
    git(ws, "init", "-q", "-b", "main")
    git(ws, "add", "-A")
    git(ws, "commit", "-q", "-m", "initial")
    cache = os.path.join(opts["cache_root"], h.name)
    os.makedirs(cache, exist_ok=True)

    proxy = MeterProxy(upstream, key, model).start()
    ctx = Ctx(proxy=proxy.url, model=model, ws=ws, home=home, cache=cache, prompt=case.prompt,
              context=opts["context"], max_output=opts["max_output"], effort=opts.get("effort"))
    launch = h.launch(ctx)
    launch.argv[0] = h.path() or launch.argv[0]
    timeout = opts.get("timeout") or case.timeout
    t0 = time.monotonic()
    finish, rc, out, err = "ok", None, "", ""
    try:
        p = subprocess.Popen(launch.argv, cwd=ws, env=launch.env, stdin=subprocess.PIPE if launch.stdin else subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            out, err = p.communicate(launch.stdin, timeout=timeout)
            rc = p.returncode
            finish = "ok" if rc == 0 else f"exit {rc}"
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGTERM)
            try:
                out, err = p.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                out, err = p.communicate()
            finish = "timeout"
    except OSError as e:
        finish, err = "launch failed", f"{type(e).__name__}: {e}"
    wall = time.monotonic() - t0
    time.sleep(0.2)
    proxy.stop()
    try:  # anything a harness left running in its group (dev servers, watchers)
        os.killpg(p.pid, signal.SIGKILL)
    except Exception:
        pass

    answer = h.final_text(out or "", err or "")
    try:
        score, detail = case.grade(ws, answer)
    except Exception:
        score, detail = 0.0, "grader error: " + traceback.format_exc(limit=1).strip().splitlines()[-1]
    m = proxy.summary()
    if not m["requests"]:
        tail = (err or out or "").strip().splitlines()[-3:]
        detail = f"no model requests ({finish}): {' | '.join(tail)[:300]} || {detail}"
    elif finish != "ok":
        detail = f"[{finish}] {detail}"

    git(ws, "add", "-A")
    diff = git(ws, "diff", "--cached", "--stat") + "\n" + git(ws, "diff", "--cached", "--binary")
    art = os.path.join(out_dir, "artifacts", f"{t.id}-s{seed}")
    os.makedirs(art, exist_ok=True)
    for name, body in (("stdout.txt", out), ("stderr.txt", err), ("workspace.diff", diff)):
        with open(os.path.join(art, name), "w") as f:
            f.write((body or "")[-KEEP_OUT:])
    with open(os.path.join(art, "requests.json"), "w") as f:
        json.dump(proxy.calls, f, indent=1)
    if not opts.get("keep"):
        shutil.rmtree(base, ignore_errors=True)

    trace = [{"turn": i, "tool": f"model request {c.get('path')}",
              "args": {"asked_for": c.get("model_asked"), "status": c.get("status")},
              "result": (f"prompt {c.get('prompt_tokens', 0):,} (cached {c.get('cached_tokens', 0):,}) · "
                         f"output {c.get('completion_tokens', 0):,} (thinking {c.get('reasoning_tokens', 0):,}) · "
                         f"tool calls {c.get('tool_calls', 0)} · {c.get('elapsed')}s · stop {c.get('stop')}"
                         + (f" · error {c['error'][:200]}" if c.get("error") else ""))}
             for i, c in enumerate(proxy.calls)]
    return {
        "task": t.id, "suite": t.suite, "seed": seed, "score": round(float(score), 4), "detail": detail,
        "turns": m["requests"], "tool_calls": m["tool_calls"], "finish": finish,
        "completion_tokens": m["completion_tokens"], "reasoning_tokens": m["reasoning_tokens"],
        "prompt_tokens": m["prompt_tokens"], "cached_tokens": m["cached_tokens"],
        "first_prompt_tokens": m["first_prompt_tokens"], "max_prompt_tokens": m["max_prompt_tokens"],
        "request_errors": m["request_errors"], "model_time": m["model_time"],
        "ttft": m["ttft"], "elapsed": round(wall, 2), "decode_tps": m["decode_tps"], "ttfat": None,
        "answer": answer, "reasoning": "", "tool_call_errors": m["request_errors"], "exit_code": rc,
        "models_asked": m["models_asked"], "trace": trace,
    }


def regrade(run_dir: str) -> int:
    """Re-run the current graders without the model: rebuild each workspace from the task and the saved diff."""
    path = os.path.join(run_dir, "results.jsonl")
    rows = [json.loads(l) for l in open(path)]
    changed = 0
    for row in rows:
        t = WS_TASKS.get(row["task"])
        art = os.path.join(run_dir, "artifacts", f"{row['task']}-s{row['seed']}")
        req_p = os.path.join(art, "requests.json")
        if os.path.exists(req_p):  # metrics derived from the wire log follow the current definitions too
            calls = [c for c in json.load(open(req_p)) if c.get("status") and c["status"] < 400]
            row["first_prompt_tokens"] = first_agent_prompt(calls)
        diff_p = os.path.join(art, "workspace.diff")
        if not t or not os.path.exists(diff_p):
            continue
        case = t.build(rng_for(row["seed"], t.id))
        with tempfile.TemporaryDirectory(prefix="rb-regrade-") as ws:
            materialise(case, ws)
            git(ws, "init", "-q", "-b", "main")
            git(ws, "add", "-A")
            git(ws, "commit", "-q", "-m", "initial")
            body = open(diff_p).read()
            patch = body[body.find("diff --git"):] if "diff --git" in body else ""
            if patch:
                p = subprocess.run([*GIT, "apply", "--binary", "--whitespace=nowarn", "-"], cwd=ws, input=patch,
                                   capture_output=True, text=True)
                if p.returncode:
                    print(f"  {row['task']} s{row['seed']}: diff did not apply ({p.stderr.strip()[:120]}); kept old score")
                    continue
            score, detail = case.grade(ws, row.get("answer") or "")
        old = row.get("detail", "")
        prefix = (old.split("|| ", 1)[0] + "|| " if "|| " in old
                  else old.split("] ", 1)[0] + "] " if old.startswith("[") and "] " in old else "")
        if round(float(score), 4) != row["score"]:
            print(f"  {row['task']} s{row['seed']}: {row['score']} -> {score:.2f} ({detail[:80]})")
            changed += 1
        row["score"], row["detail"] = round(float(score), 4), prefix + detail
    with open(path + ".tmp", "w") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    os.replace(path + ".tmp", path)
    return changed


def run_harness(h: Harness, tasks: list[WsTask], seeds: list[int], out_dir: str, upstream: str, key: str, model: str,
                opts: dict, meta: dict, concurrency: int = 1) -> str:
    os.makedirs(out_dir, exist_ok=True)
    meta = {**meta, "kind": "harness", "harness": h.name, "harness_title": h.title, "harness_version": h.version(),
            "wire": h.wire, "machine": machine_info(), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "tasks": [t.id for t in tasks], "seeds": seeds}
    old_p = os.path.join(out_dir, "meta.json")
    if os.path.exists(old_p):  # resuming or adding seeds: keep the first start time, widen the task and seed lists
        old = json.load(open(old_p))
        meta["started"] = old.get("started", meta["started"])
        meta["seeds"] = sorted(set(old.get("seeds", [])) | set(seeds))
        meta["tasks"] = sorted(set(old.get("tasks", [])) | set(meta["tasks"]))
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    path = os.path.join(out_dir, "results.jsonl")
    done = set()
    if os.path.exists(path):
        done = {(d["task"], d["seed"]) for d in map(json.loads, open(path))}
    jobs = [(t, s) for s in seeds for t in tasks if (t.id, s) not in done]
    lock, n, t0 = threading.Lock(), 0, time.monotonic()
    print(f"== {h.title} ({meta['harness_version']}): {len(jobs)} attempts -> {out_dir}", flush=True)
    with cf.ThreadPoolExecutor(max_workers=concurrency) as ex, open(path, "a") as fout:
        futs = {ex.submit(run_attempt, h, t, s, upstream, key, model, out_dir, opts): (t, s) for t, s in jobs}
        for fut in cf.as_completed(futs):
            t, s = futs[fut]
            try:
                res = fut.result()
            except Exception as e:
                res = {"task": t.id, "suite": t.suite, "seed": s, "score": 0.0, "detail": f"rigbench error: {e}"}
            with lock:
                n += 1
                fout.write(json.dumps(res) + "\n")
                fout.flush()
                print(f"[{h.name} {n}/{len(jobs)} {time.monotonic() - t0:6.0f}s] {res['score']:.2f} {t.id} s{s} "
                      f"{res.get('elapsed', 0):.0f}s req={res.get('turns')} tools={res.get('tool_calls')} "
                      f"{res.get('detail', '')[:90]}", flush=True)
    meta["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    return out_dir
