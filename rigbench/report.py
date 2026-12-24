"""Summarise runs and compare them with paired bootstrap intervals."""
from __future__ import annotations

import json
import os
import random
import statistics as stx


def load(run_dir: str):
    meta = json.load(open(os.path.join(run_dir, "meta.json")))
    rows = [json.loads(l) for l in open(os.path.join(run_dir, "results.jsonl"))]
    return meta, rows


def weighted(rows, weights: dict) -> tuple[float, dict]:
    by = {}
    for r in rows:
        by.setdefault(r["suite"], []).append(r["score"])
    suite = {k: sum(v) / len(v) for k, v in by.items()}
    w = {k: weights.get(k, 1.0) for k in suite}
    total = sum(suite[k] * w[k] for k in suite) / sum(w.values())
    return total, suite


def med(xs):
    xs = [x for x in xs if x is not None]
    return stx.median(xs) if xs else None


def fmt(x, nd=1, pct=False):
    if x is None:
        return "–"
    return f"{100 * x:.{nd}f}%" if pct else f"{x:,.{nd}f}"


def paired(a_rows, b_rows, weights, n=4000, seed=0):
    """Bootstrap the weighted-score difference B - A over the tasks both runs share.
    Resampling is stratified by suite (same task count within each observed suite) so a
    tiny suite can never drop out of a draw and make weighted() renormalise."""
    ka = {(r["task"], r["seed"]): r for r in a_rows}
    kb = {(r["task"], r["seed"]): r for r in b_rows}
    keys = sorted(set(ka) & set(kb))
    if not keys:
        return None
    by_suite = {}
    for k in keys:
        by_suite.setdefault(ka[k]["suite"], []).append(k)
    rng = random.Random(seed)
    diffs = []
    for _ in range(n):
        A, B = [], []
        for suite in sorted(by_suite):
            ks = by_suite[suite]
            for _ in range(len(ks)):
                k = rng.choice(ks)
                A.append(ka[k])
                B.append(kb[k])
        diffs.append(weighted(B, weights)[0] - weighted(A, weights)[0])
    diffs.sort()
    point = weighted([kb[k] for k in keys], weights)[0] - weighted([ka[k] for k in keys], weights)[0]
    return point, diffs[int(0.025 * n)], diffs[int(0.975 * n)], len(keys)


def disagreements(runs) -> list[str]:
    """Tasks where some run scored below 1.0, or the runs disagree by more than 0.05.

    For a single run this is just the failures; the detail column names the lowest-scoring run.
    """
    per_run = []
    for d, m, rows in runs:
        by_task = {}
        for r in rows:
            by_task.setdefault(r["task"], []).append(r)
        per_run.append((m.get("label", os.path.basename(d)), by_task))
    tasks = sorted({t for _, by_task in per_run for t in by_task})
    table = []
    for t in tasks:
        scores = []
        for _, by_task in per_run:
            rs = by_task.get(t)
            scores.append(sum(r["score"] for r in rs) / len(rs) if rs else None)
        present = [s for s in scores if s is not None]
        if not present or (min(present) >= 1.0 and (len(present) < 2 or max(present) - min(present) <= 0.05)):
            continue
        # detail comes from the lowest-scoring seed of that task in the lowest-scoring run
        low = min(present)
        detail = next((r["detail"] for _, by_task in per_run
                       for r in sorted(by_task.get(t, []), key=lambda r: r["score"])
                       if abs(r["score"] - low) < 1e-9), "")
        table.append(f"| {t} | " + " | ".join(fmt(s, 0, pct=True) for s in scores)
                     + f" | {detail[:90]} |")
    if not table:
        return []
    return ["", "## Disagreements & failures", "",
            "| task | " + " | ".join(label for label, _ in per_run) + " | detail of the lowest run |",
            "|---" * (len(runs) + 2) + "|"] + table


def report(run_dirs: list[str], weights: dict) -> str:
    runs = [(d, *load(d)) for d in run_dirs]
    suites = sorted({r["suite"] for _, _, rows in runs for r in rows})
    out = ["# rigbench report", ""]
    head = "| | " + " | ".join(m.get("label", os.path.basename(d)) for d, m, _ in runs) + " |"
    out += [head, "|---" * (len(runs) + 1) + "|"]

    def row(name, vals):
        out.append(f"| {name} | " + " | ".join(vals) + " |")

    from .harness.tasks import WS_TASKS
    from .registry import load_suites
    hard_ids = {tid for tid, t in {**load_suites(), **WS_TASKS}.items() if "hard" in t.tags}
    harness = any(m.get("kind") == "harness" for _, m, _ in runs)
    if harness:
        row("harness", [f"{m.get('harness_title', '–')} {m.get('harness_version', '')}".strip() for _, m, _ in runs])
    row("**Score (weighted)**", [f"**{fmt(weighted(rows, weights)[0], pct=True)}**" for _, _, rows in runs])
    row("**#hard**", [fmt(stx.mean([r["score"] for r in rows if r["task"] in hard_ids]), pct=True)
                      if any(r["task"] in hard_ids for r in rows) else "–" for _, _, rows in runs])
    for s in suites:
        row(f"{s} (×{weights.get(s, 1.0):g})", [fmt(weighted(rows, weights)[1].get(s), pct=True) for _, _, rows in runs])
    row("tasks run", [str(len(rows)) for _, _, rows in runs])
    row("infra errors (http/timeout, after retries)",
        [str(sum(1 for r in rows if r.get("infra_error") or r.get("finish") == "error" or (r.get("finish") or "").startswith("http_"))) for _, _, rows in runs])
    row("thinking tokens / task (median)", [fmt(med([r.get("reasoning_tokens") for r in rows]), 0) for _, _, rows in runs])
    row("wall time / task (median, s)", [fmt(med([r.get("elapsed") for r in rows]), 1) for _, _, rows in runs])
    row("decode tok/s in tasks (median)", [fmt(med([r.get("decode_tps") for r in rows]), 0) for _, _, rows in runs])
    if harness:
        cache = lambda rows: (sum(r.get("cached_tokens") or 0 for r in rows) / max(1, sum(r.get("prompt_tokens") or 0 for r in rows)))
        row("model requests / task (median)", [fmt(med([r.get("turns") for r in rows]), 0) for _, _, rows in runs])
        row("tool calls / task (median)", [fmt(med([r.get("tool_calls") for r in rows]), 0) for _, _, rows in runs])
        row("overhead: first prompt tokens (median)", [fmt(med([r.get("first_prompt_tokens") for r in rows]), 0) for _, _, rows in runs])
        row("prompt tokens / task (median)", [fmt(med([r.get("prompt_tokens") for r in rows]), 0) for _, _, rows in runs])
        row("output tokens / task (median)", [fmt(med([r.get("completion_tokens") for r in rows]), 0) for _, _, rows in runs])
        row("prompt tokens served from cache", [fmt(cache(rows), 0, pct=True) for _, _, rows in runs])
        row("failed model requests", [str(sum(r.get("request_errors") or 0 for r in rows)) for _, _, rows in runs])
        row("timeouts / crashes", [str(sum(1 for r in rows if r.get("finish") not in ("ok", None))) for _, _, rows in runs])
    for probe in (("short_answer", "long_code", "prefill_16k") if any(m.get("speed") for _, m, _ in runs) else ()):
        key = "prefill_tps" if probe == "prefill_16k" else "decode_tps"
        vals = []
        for _, m, _ in runs:
            p = next((x for x in m.get("speed", []) if x["probe"] == probe), {})
            vals.append(f"{fmt(p.get(key), 0)} tok/s, TTFT {fmt(p.get('ttft'), 2)}s" if p else "–")
        row(f"speed: {probe}", vals)
    if len(runs) == 1:
        _, m, rows = runs[0]
        out += ["", f"## Per task ({m.get('label', os.path.basename(runs[0][0]))})", "",
                "| task | suite | score | detail | turns |", "|---|---|---|---|---|"]
        for r in sorted(rows, key=lambda r: (r["suite"], r["task"])):
            out.append(f"| {r['task']} | {r['suite']} | {fmt(r['score'], 0, pct=True)} | {str(r.get('detail', ''))[:70]} | {r.get('turns', '–')} |")
    if len(runs) >= 2:
        out += ["", "## Paired difference against the first run", "",
                "| run | Δ score | 95% CI | pairs |", "|---|---|---|---|"]
        base = runs[0][2]
        for d, m, rows in runs[1:]:
            p = paired(base, rows, weights)
            if p:
                point, lo, hi, k = p
                verdict = "better" if lo > 0 else "worse" if hi < 0 else "no clear difference"
                out.append(f"| {m.get('label', d)} | {100 * point:+.1f} pts | {100 * lo:+.1f} … {100 * hi:+.1f} ({verdict}) | {k} |")
        out += ["", "## Per task", "", "| task | " + " | ".join(m.get("label", d) for d, m, _ in runs) + " |",
                "|---" * (len(runs) + 1) + "|"]
        tasks = sorted({r["task"] for _, _, rows in runs for r in rows})
        for t in tasks:
            vals = []
            for _, _, rows in runs:
                xs = [r["score"] for r in rows if r["task"] == t]
                vals.append(fmt(sum(xs) / len(xs), 0, pct=True) if xs else "–")
            out.append(f"| {t} | " + " | ".join(vals) + " |")

    # Disagreements & failures: tasks below full score, or where the runs disagree.
    out += disagreements(runs)
    return "\n".join(out) + "\n"
