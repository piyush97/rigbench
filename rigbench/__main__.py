"""rigbench command line: `python -m rigbench run ...`, `python -m rigbench report RUN [RUN ...]`, `python -m rigbench gallery RUN ...`, `python -m rigbench list`, `python -m rigbench dashboard`."""
from __future__ import annotations

import argparse
import glob
import html
import json
import os
import sys
import time

from .client import Client
from .registry import load_suites
from .report import report
from .runner import run

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def profile(name: str) -> dict:
    path = name if os.path.exists(name) else os.path.join(HERE, "profiles", name + ".json")
    return json.load(open(path))


def shot_for(run_dir: str, task_id: str, seed: int):
    """The screenshot of one task/seed: shot-*.png with the highest ms in its filename.

    Falls back to seed 1, or the lowest seed present, when the requested seed has no artifact.
    """
    by_seed = {}
    for p in glob.glob(os.path.join(run_dir, "artifacts", f"{task_id}-s*", "shot-*.png")):
        d = os.path.basename(os.path.dirname(p))
        ms = os.path.basename(p)[5:-4]
        if d.rsplit("-s", 1)[-1].isdigit() and ms.isdigit():
            by_seed.setdefault(int(d.rsplit("-s", 1)[1]), []).append((int(ms), p))
    if not by_seed:
        return None
    seeds = sorted(by_seed)
    use = seed if seed in by_seed else 1 if 1 in by_seed else seeds[0]
    return max(by_seed[use])[1]


def gallery(run_dirs: list[str], out_path: str):
    """One static dark-mode HTML page with a row per task and the runs side by side."""
    runs = []
    for d in run_dirs:
        meta = json.load(open(os.path.join(d, "meta.json")))
        rows = [json.loads(l) for l in open(os.path.join(d, "results.jsonl"))]
        by_task = {}
        for r in rows:
            by_task.setdefault(r["task"], []).append(r)
        runs.append((d, meta, by_task))

    tasks = sorted({t for _, _, by_task in runs for t in by_task})
    base = os.path.dirname(os.path.abspath(out_path))
    css = ("body{background:#111318;color:#e6e6e6;font:14px/1.4 system-ui,sans-serif;margin:16px}"
           "table{border-collapse:collapse;width:100%}th,td{border:1px solid #2b2f3a;padding:6px 8px;vertical-align:top;text-align:left}"
           "th{background:#1c1f26}td.low{color:#ff8f8f}"
           "img{max-width:240px;display:block;margin-top:4px}details{margin-top:4px}summary{cursor:pointer;color:#8ab4f8}"
           ".muted{color:#9aa0a6}")
    head = ["<!doctype html><html><head><meta charset=\"utf-8\"><title>rigbench gallery</title>",
            f"<style>{css}</style></head><body><h1>rigbench gallery</h1>",
            "<table><tr><th>task</th>" + "".join(
                f"<th>{html.escape(str(m.get('label') or os.path.basename(d)))}"
                f"<br><span class=\"muted\">{html.escape(str(m.get('model', '')))}</span>"
                f"<br><span class=\"muted\">{html.escape(str(m.get('machine', {}).get('gpu', '')))}</span>"
                f"<br><span class=\"muted\">started {html.escape(str(m.get('started', '')))}</span></th>"
                for d, m, _ in runs) + "</tr>"]
    rows_html = []
    for t in tasks:
        cells = []
        for d, m, by_task in runs:
            rs = sorted(by_task.get(t, []), key=lambda r: r["seed"])
            if not rs:
                cells.append("<td>–</td>")
                continue
            score = sum(r["score"] for r in rs) / len(rs)
            seed = rs[0]["seed"]
            cell = f"<td class=\"{'low' if score < 1.0 else ''}\">{score:.2f}"
            if t.startswith("creative."):
                shot = shot_for(d, t, seed)
                if shot:
                    cell += f"<br><img src=\"{html.escape(os.path.relpath(shot, base))}\" alt=\"{html.escape(t)}\">"
            cell += (f"<br><details><summary>seed {seed}</summary>"
                     f"<div>{html.escape(rs[0].get('detail', ''))}</div>"
                     f"<div class=\"muted\">{html.escape((rs[0].get('answer') or '')[:300])}</div></details></td>")
            cells.append(cell)
        rows_html.append(f"<tr><td>{html.escape(t)}</td>" + "".join(cells) + "</tr>")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    open(out_path, "w").write("\n".join(head + rows_html + ["</table></body></html>"]) + "\n")


def pick(tasks, suites, only, exclude_tags):
    out = []
    for t in tasks.values():
        if suites and t.suite not in suites:
            continue
        if only and t.id not in only:
            continue
        if set(t.tags) & set(exclude_tags):
            continue
        out.append(t)
    return sorted(out, key=lambda t: t.id)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="rigbench", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the evals against one model")
    r.add_argument("--base-url", default=os.environ.get("RIGBENCH_BASE_URL", "http://127.0.0.1:8081/v1"))
    r.add_argument("--key-file", help="file holding the API key (or set RIGBENCH_API_KEY)")
    r.add_argument("--model", required=True)
    r.add_argument("--label", help="name for this run in reports (default: the model)")
    r.add_argument("--seeds", default="1", help="comma-separated seeds; each seed is a fresh variant of every generated task")
    r.add_argument("--suites", default="", help="comma-separated suites to run (default: all)")
    r.add_argument("--only", default="", help="comma-separated task ids")
    r.add_argument("--exclude-tags", default="", help="e.g. slow")
    r.add_argument("--concurrency", type=int, default=4)
    r.add_argument("--effort", default="", help="reasoning_effort to send (default: the server's)")
    r.add_argument("--temperature", type=float, default=None)
    r.add_argument("--top-p", dest="top_p", type=float, default=None)
    r.add_argument("--seed", type=int, default=None)
    r.add_argument("--config", help="JSON file whose keys merge into the request body (endpoint preset)")
    r.add_argument("--profile", help="profile whose weights the end-of-run summary uses (default: profiles/<name>.json if it exists)")
    r.add_argument("--no-speed", action="store_true")
    r.add_argument("--speed-only", action="store_true", help="only (re)measure speed and store it in --out's meta.json")
    r.add_argument("--note", action="append", default=[], help="key=value facts to keep with the run (quant, engine build ...)")
    r.add_argument("--out", help="output directory (default: results/<label>-<time>)")
    rep = sub.add_parser("report", help="summarise and compare runs")
    rep.add_argument("runs", nargs="+")
    rep.add_argument("--profile", default="piyush")
    rep.add_argument("--write", help="also write the markdown here")
    rg = sub.add_parser("regrade", help="re-run the graders on saved answers (no model calls) after a grading fix")
    rg.add_argument("runs", nargs="+")
    rg.add_argument("--suites", default="reasoning,longctx",
                    help="suites whose grade depends only on the final text (default: reasoning,longctx)")
    ga = sub.add_parser("gallery", help="write one HTML page comparing runs, with the creative screenshots")
    ga.add_argument("runs", nargs="+")
    ga.add_argument("--write", default=os.path.join(HERE, "results", "gallery.html"))
    sub.add_parser("list", help="list the tasks")
    db = sub.add_parser("dashboard", help="build the dashboard data and serve it on localhost")
    db.add_argument("--port", type=int, default=8765)
    db.add_argument("--profile", default="piyush")
    db.add_argument("--build-only", action="store_true", help="write dashboard/data and exit")
    db.add_argument("--no-open", action="store_true", help="don't open a browser")
    a = ap.parse_args(argv)

    tasks = load_suites()
    if a.cmd == "list":
        for t in sorted(tasks.values(), key=lambda t: t.id):
            print(f"{t.id:28s} {t.title}  {' '.join('#' + x for x in t.tags)}")
        return
    if a.cmd == "dashboard":
        from .dashboard import build, serve
        print(f"wrote {build(profile_name=a.profile)}")
        if not a.build_only:
            serve(a.port, open_browser=not a.no_open)
        return
    if a.cmd == "regrade":
        from .registry import Reply, rng_for
        for d in a.runs:
            path = os.path.join(d, "results.jsonl")
            rows = [json.loads(l) for l in open(path)]
            changed = 0
            for row in rows:
                if row["suite"] not in a.suites.split(",") or row["task"] not in tasks:
                    continue
                case = tasks[row["task"]].build(rng_for(row["seed"], row["task"]))
                score, detail = case.grade(Reply(content=row.get("answer", "")), row.get("trace", []), case.state)
                if round(score, 4) != row["score"]:
                    print(f"{d}: {row['task']} s{row['seed']} {row['score']} -> {score:.2f} ({detail[:70]})")
                    changed += 1
                row["score"], row["detail"] = round(float(score), 4), detail
            with open(path + ".tmp", "w") as f:
                f.writelines(json.dumps(r) + "\n" for r in rows)
            os.replace(path + ".tmp", path)
            print(f"{d}: {changed} scores changed")
        return
    if a.cmd == "report":
        md = report(a.runs, profile(a.profile)["weights"])
        print(md)
        if a.write:
            open(a.write, "w").write(md)
        return
    if a.cmd == "gallery":  # no Client needed: it only reads saved runs
        gallery(a.runs, a.write)
        print(f"wrote {a.write}")
        return
    key = os.environ.get("RIGBENCH_API_KEY") or (open(a.key_file).read().strip() if a.key_file else None)
    extra = {"reasoning_effort": a.effort} if a.effort else {}
    if a.config:
        extra = {**json.load(open(a.config)), **extra}  # CLI flags win over the file
    client = Client(a.base_url, key, a.model, extra, temperature=a.temperature, top_p=a.top_p, seed=a.seed)
    chosen = pick(tasks, [s for s in a.suites.split(",") if s], [s for s in a.only.split(",") if s],
                  [s for s in a.exclude_tags.split(",") if s])
    label = a.label or a.model
    out = a.out or os.path.join(HERE, "results", f"{label}-{time.strftime('%Y%m%d-%H%M%S')}")
    meta = {"label": label, "model": a.model, "base_url": a.base_url, "effort": a.effort or "server default",
            "preset": a.config, "temperature": a.temperature, "top_p": a.top_p, "seed": a.seed,
            "notes": dict(n.split("=", 1) for n in a.note if "=" in n), "concurrency": a.concurrency}
    if a.speed_only:
        from .runner import speed_probe
        mp = os.path.join(out, "meta.json")
        m = json.load(open(mp)) if os.path.exists(mp) else meta
        m["speed"] = speed_probe(client)
        os.makedirs(out, exist_ok=True)
        json.dump(m, open(mp, "w"), indent=2)
        for x in m["speed"]:
            print(x)
        return
    print(f"{len(chosen)} tasks x {len(a.seeds.split(','))} seeds -> {out}")
    run(client, chosen, [int(s) for s in a.seeds.split(",")], out, a.concurrency, meta, speed=not a.no_speed)
    weights = {}
    if a.profile:
        try:
            weights = profile(a.profile)["weights"]
        except Exception as e:
            print(f"note: could not load profile {a.profile!r}: {e}", file=sys.stderr)
    print(report([out], weights))


if __name__ == "__main__":
    sys.exit(main())
