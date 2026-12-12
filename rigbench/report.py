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
    """Bootstrap the weighted-score difference B - A over the tasks both runs share."""
    ka = {(r["task"], r["seed"]): r for r in a_rows}
    kb = {(r["task"], r["seed"]): r for r in b_rows}
    keys = sorted(set(ka) & set(kb))
    tasks = sorted({k[0] for k in keys})
    if not tasks:
        return None
    rng = random.Random(seed)
    diffs = []
    for _ in range(n):
        pick = [rng.choice(tasks) for _ in tasks]
        A = [ka[k] for t in pick for k in keys if k[0] == t]
        B = [kb[k] for t in pick for k in keys if k[0] == t]
        diffs.append(weighted(B, weights)[0] - weighted(A, weights)[0])
    diffs.sort()
    point = weighted([kb[k] for k in keys], weights)[0] - weighted([ka[k] for k in keys], weights)[0]
    return point, diffs[int(0.025 * n)], diffs[int(0.975 * n)], len(keys)


def report(run_dirs: list[str], weights: dict) -> str:
    runs = [(d, *load(d)) for d in run_dirs]
    suites = sorted({r["suite"] for _, _, rows in runs for r in rows})
    out = ["# rigbench report", ""]
    head = "| | " + " | ".join(m.get("label", os.path.basename(d)) for d, m, _ in runs) + " |"
    out += [head, "|---" * (len(runs) + 1) + "|"]

    def row(name, vals):
        out.append(f"| {name} | " + " | ".join(vals) + " |")

    row("**Score (weighted)**", [f"**{fmt(weighted(rows, weights)[0], pct=True)}**" for _, _, rows in runs])
    for s in suites:
        row(f"{s} (×{weights.get(s, 1.0):g})", [fmt(weighted(rows, weights)[1].get(s), pct=True) for _, _, rows in runs])
    row("tasks run", [str(len(rows)) for _, _, rows in runs])
    row("thinking tokens / task (median)", [fmt(med([r.get("reasoning_tokens") for r in rows]), 0) for _, _, rows in runs])
    row("wall time / task (median, s)", [fmt(med([r.get("elapsed") for r in rows]), 1) for _, _, rows in runs])
    row("decode tok/s in tasks (median)", [fmt(med([r.get("decode_tps") for r in rows]), 0) for _, _, rows in runs])
    for probe in ("short_answer", "long_code", "prefill_16k"):
        key = "prefill_tps" if probe == "prefill_16k" else "decode_tps"
        vals = []
        for _, m, _ in runs:
            p = next((x for x in m.get("speed", []) if x["probe"] == probe), {})
            vals.append(f"{fmt(p.get(key), 0)} tok/s, TTFT {fmt(p.get('ttft'), 2)}s" if p else "–")
        row(f"speed: {probe}", vals)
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
    return "\n".join(out) + "\n"
