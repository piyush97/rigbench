"""rigbench command line: `python -m rigbench run ...`, `python -m rigbench report RUN [RUN ...]`, `python -m rigbench list`."""
from __future__ import annotations

import argparse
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
    r.add_argument("--no-speed", action="store_true")
    r.add_argument("--note", action="append", default=[], help="key=value facts to keep with the run (quant, engine build ...)")
    r.add_argument("--out", help="output directory (default: results/<label>-<time>)")
    rep = sub.add_parser("report", help="summarise and compare runs")
    rep.add_argument("runs", nargs="+")
    rep.add_argument("--profile", default="piyush")
    rep.add_argument("--write", help="also write the markdown here")
    sub.add_parser("list", help="list the tasks")
    a = ap.parse_args(argv)

    tasks = load_suites()
    if a.cmd == "list":
        for t in sorted(tasks.values(), key=lambda t: t.id):
            print(f"{t.id:28s} {t.title}  {' '.join('#' + x for x in t.tags)}")
        return
    if a.cmd == "report":
        md = report(a.runs, profile(a.profile)["weights"])
        print(md)
        if a.write:
            open(a.write, "w").write(md)
        return
    key = os.environ.get("RIGBENCH_API_KEY") or (open(a.key_file).read().strip() if a.key_file else None)
    extra = {"reasoning_effort": a.effort} if a.effort else {}
    client = Client(a.base_url, key, a.model, extra)
    chosen = pick(tasks, [s for s in a.suites.split(",") if s], [s for s in a.only.split(",") if s],
                  [s for s in a.exclude_tags.split(",") if s])
    label = a.label or a.model
    out = a.out or os.path.join(HERE, "results", f"{label}-{time.strftime('%Y%m%d-%H%M%S')}")
    meta = {"label": label, "model": a.model, "base_url": a.base_url, "effort": a.effort or "server default",
            "notes": dict(n.split("=", 1) for n in a.note if "=" in n), "concurrency": a.concurrency}
    print(f"{len(chosen)} tasks x {len(a.seeds.split(','))} seeds -> {out}")
    run(client, chosen, [int(s) for s in a.seeds.split(",")], out, a.concurrency, meta, speed=not a.no_speed)
    print(report([out], {}))


if __name__ == "__main__":
    sys.exit(main())
