"""Workspace tasks for agent harnesses: a real directory, a prompt, and a grader for the state left behind.

The model drives the harness's own tools (read, edit, bash, ...) inside a fresh copy of the workspace. Grading never
trusts the harness: hidden tests run against a clean copy of whatever the harness left, files are read back from disk,
and the homelab tasks keep their own log of what `labctl` was asked to do.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from dataclasses import dataclass
from typing import Callable

from ..suites.agentic import LEDGER, LEDGER_HIDDEN, REPO


@dataclass
class WsCase:
    files: dict                       # relative path -> text
    prompt: str
    grade: Callable[[str, str], tuple[float, str]]   # (workspace dir, final answer) -> (score, detail)
    timeout: float = 900
    executable: tuple = ()


@dataclass
class WsTask:
    id: str
    build: Callable[[random.Random], WsCase]
    title: str
    tags: tuple = ()

    @property
    def suite(self) -> str:
        return self.id.split(".", 1)[0]


WS_TASKS: dict[str, WsTask] = {}


def ws_task(id: str, title: str, tags: tuple = ()):
    def deco(fn):
        WS_TASKS[id] = WsTask(id, fn, title, tags)
        return fn
    return deco


def materialise(case: WsCase, root: str):
    for rel, body in case.files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb" if isinstance(body, bytes) else "w") as f:
            f.write(body)
    for rel in case.executable:
        os.chmod(os.path.join(root, rel), 0o755)


def read(ws: str, rel: str) -> str | None:
    try:
        with open(os.path.join(ws, rel), errors="replace") as f:
            return f.read()
    except OSError:
        return None


# ---------------------------------------------------------------- running tests without pytest

RUN_TESTS = '''"""Run every test_* function in the test files: python3 run_tests.py"""
import glob, importlib.util, os, sys, traceback

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
files = sorted(glob.glob("test_*.py") + glob.glob("tests/test_*.py"))
passed = failed = 0
for path in files:
    spec = importlib.util.spec_from_file_location(os.path.basename(path)[:-3], path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        failed += 1
        print(f"ERROR importing {path}"); traceback.print_exc(); continue
    for name in sorted(n for n in dir(mod) if n.startswith("test_")):
        try:
            getattr(mod, name)()
            passed += 1
            print(f"PASS {path}::{name}")
        except Exception as e:
            failed += 1
            print(f"FAIL {path}::{name}: {type(e).__name__}: {e}")
print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
'''

HIDDEN_FOOTER = '''
if __name__ == "__main__":
    import json as _j
    _res = {}
    for _n in sorted(n for n in list(globals()) if n.startswith("test_")):
        try:
            globals()[_n](); _res[_n] = "ok"
        except BaseException as _e:
            _res[_n] = f"{type(_e).__name__}: {_e}"[:300]
    print("RBRESULT " + _j.dumps(_res))
'''


def run_hidden(ws: str, test_src: str, restore: dict | None = None, timeout: int = 60) -> tuple[int, int, str]:
    """Copy the workspace, put back any files in `restore`, run test_src there. Returns (passed, total, detail)."""
    with tempfile.TemporaryDirectory(prefix="rb-grade-") as tmp:
        dst = os.path.join(tmp, "ws")
        shutil.copytree(ws, dst, ignore=shutil.ignore_patterns(".git", "__pycache__", "node_modules"), symlinks=True)
        for rel, body in (restore or {}).items():
            os.makedirs(os.path.dirname(os.path.join(dst, rel)) or dst, exist_ok=True)
            with open(os.path.join(dst, rel), "w") as f:
                f.write(body)
        with open(os.path.join(dst, "_rb_hidden_test.py"), "w") as f:
            f.write(test_src + "\n" + HIDDEN_FOOTER)
        try:
            p = subprocess.run([sys.executable, "_rb_hidden_test.py"], cwd=dst, capture_output=True, text=True,
                               timeout=timeout, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        except subprocess.TimeoutExpired:
            return 0, 1, "hidden tests timed out"
        m = re.search(r"^RBRESULT (.*)$", p.stdout, re.M)
        if not m:
            return 0, 1, "hidden tests did not run: " + (p.stderr.strip().splitlines() or ["?"])[-1][:200]
        res = json.loads(m.group(1))
        bad = {k: v for k, v in res.items() if v != "ok"}
        detail = "all hidden tests pass" if not bad else "; ".join(f"{k}: {v}" for k, v in list(bad.items())[:3])
        return len(res) - len(bad), len(res), detail


# ---------------------------------------------------------------- code tasks

@ws_task("ws.repo_fix", "Make a failing test suite pass in a tiny repo", ("coding",))
def repo_fix(rng):
    files = {**REPO, "run_tests.py": RUN_TESTS}

    def grade(ws, answer):
        p, n, detail = run_hidden(ws, REPO["test_slugify.py"], restore={"test_slugify.py": REPO["test_slugify.py"]})
        untouched = read(ws, "test_slugify.py") == REPO["test_slugify.py"]
        return 0.85 * (p == n) + 0.15 * untouched, f"{p}/{n} tests, tests untouched={untouched}; {detail}"

    prompt = ("The tests in this repo fail. Fix the code (not the tests) so the whole suite passes. "
              "`python3 run_tests.py` runs the tests.")
    return WsCase(files, prompt, grade)


@ws_task("ws.repo_debug", "Three bugs in a small ledger package; fix them with surgical edits", ("coding", "hard"))
def repo_debug(rng):
    files = {**LEDGER, "run_tests.py": RUN_TESTS}

    def grade(ws, answer):
        p, n, detail = run_hidden(ws, LEDGER_HIDDEN, restore={"tests/test_ledger.py": LEDGER["tests/test_ledger.py"]})
        untouched = read(ws, "tests/test_ledger.py") == LEDGER["tests/test_ledger.py"]
        said = sum(w in answer.lower() for w in ("memo", "default", "mutable", "wrap", "december", "january", "week",
                                                  "weekday", "modulo", "% 7", "round", "0.1")) >= 2
        return 0.8 * p / n + 0.1 * untouched + 0.1 * said, f"{p}/{n} hidden tests, tests untouched={untouched}, said={said}; {detail}"

    prompt = ("This ledger package has three separate bugs; the visible tests pass or nearly pass but the code is wrong. "
              "Find each one, fix it with a minimal edit, and confirm with `python3 run_tests.py`. Do not edit the tests. "
              "End by naming the three root causes.")
    return WsCase(files, prompt, grade)


TODO_STORE = '''import json
import os


def load(path):
    """Tasks as a list of dicts: {"id": int, "title": str, "done": bool}."""
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return json.load(f)


def save(path, tasks):
    with open(path, "w") as f:
        json.dump(tasks, f, indent=1)
'''

TODO_CLI = '''"""A tiny to-do list.

    python3 -m todo add "Buy milk"
    python3 -m todo list
    python3 -m todo done 1
"""
import argparse
import sys

from . import store

DEFAULT_PATH = "todo.json"


def main(argv=None, path=DEFAULT_PATH, out=sys.stdout):
    p = argparse.ArgumentParser(prog="todo")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("title")
    sub.add_parser("list")
    d = sub.add_parser("done")
    d.add_argument("id", type=int)
    args = p.parse_args(argv)

    tasks = store.load(path)
    if args.cmd == "add":
        new_id = max((t["id"] for t in tasks), default=0) + 1
        tasks.append({"id": new_id, "title": args.title, "done": False})
        store.save(path, tasks)
        print(f"added {new_id}", file=out)
    elif args.cmd == "list":
        for t in tasks:
            print(f"[{'x' if t['done'] else ' '}] {t['id']} {t['title']}", file=out)
    elif args.cmd == "done":
        for t in tasks:
            if t["id"] == args.id:
                t["done"] = True
                store.save(path, tasks)
                print(f"done {args.id}", file=out)
                return 0
        print(f"no task {args.id}", file=out)
        return 1
    return 0
'''

TODO_TESTS = '''import io
import os
import tempfile

from todo.cli import main


def run(path, *argv):
    out = io.StringIO()
    code = main(list(argv), path=path, out=out)
    return code, out.getvalue()


def test_add_list_done():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.json")
        run(p, "add", "Buy milk")
        run(p, "add", "Call bank")
        run(p, "done", "1")
        assert run(p, "list")[1] == "[x] 1 Buy milk\\n[ ] 2 Call bank\\n"
'''

TODO_HIDDEN = '''import io, json, os, tempfile
from todo.cli import main


def run(path, *argv):
    out = io.StringIO()
    code = main(list(argv), path=path, out=out)
    return code, out.getvalue()


def test_default_is_normal_and_unmarked():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.json")
        run(p, "add", "Plain")
        assert run(p, "list")[1] == "[ ] 1 Plain\\n"


def test_priority_sort_and_suffix():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.json")
        run(p, "add", "Low one", "--priority", "low")
        run(p, "add", "Normal one")
        run(p, "add", "Urgent", "--priority", "high")
        run(p, "add", "Also urgent", "--priority", "high")
        assert run(p, "list")[1] == "[ ] 3 Urgent (high)\\n[ ] 4 Also urgent (high)\\n[ ] 2 Normal one\\n[ ] 1 Low one (low)\\n"


def test_filter():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.json")
        run(p, "add", "A", "--priority", "high")
        run(p, "add", "B")
        run(p, "add", "C", "--priority", "high")
        assert run(p, "list", "--priority", "high")[1] == "[ ] 1 A (high)\\n[ ] 3 C (high)\\n"
        assert run(p, "list", "--priority", "normal")[1] == "[ ] 2 B\\n"


def test_old_files_still_load():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.json")
        json.dump([{"id": 1, "title": "Old", "done": True}, {"id": 2, "title": "Older", "done": False}], open(p, "w"))
        assert run(p, "list")[1] == "[x] 1 Old\\n[ ] 2 Older\\n"
        run(p, "add", "New", "--priority", "high")
        assert run(p, "list")[1] == "[ ] 3 New (high)\\n[x] 1 Old\\n[ ] 2 Older\\n"


def test_persists_priority():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.json")
        run(p, "add", "X", "--priority", "low")
        assert json.load(open(p))[0]["priority"] == "low"


def test_bad_priority_rejected():
    import contextlib
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.json")
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                run(p, "add", "X", "--priority", "urgent")
        except SystemExit as e:
            assert e.code != 0
        else:
            raise AssertionError("--priority urgent should be rejected")


def test_done_still_works():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.json")
        run(p, "add", "A", "--priority", "high")
        assert run(p, "done", "1") == (0, "done 1\\n")
        assert run(p, "done", "9")[0] == 1
'''


@ws_task("ws.feature_add", "Add a priority option to a small CLI, keeping old data working", ("coding",))
def feature_add(rng):
    files = {"todo/__init__.py": "", "todo/__main__.py": "import sys\nfrom .cli import main\nsys.exit(main())\n",
             "todo/store.py": TODO_STORE, "todo/cli.py": TODO_CLI, "tests/test_todo.py": TODO_TESTS, "run_tests.py": RUN_TESTS}

    def grade(ws, answer):
        p, n, detail = run_hidden(ws, TODO_HIDDEN)
        visible, _, _ = run_hidden(ws, TODO_TESTS)
        added = len(re.findall(r"^def test_", read(ws, "tests/test_todo.py") or "", re.M)) > 1
        return 0.85 * p / n + 0.05 * (visible == 1) + 0.1 * added, f"{p}/{n} hidden tests, visible ok={visible == 1}, added tests={added}; {detail}"

    prompt = textwrap.dedent("""\
        Add priorities to this to-do CLI (`python3 -m todo`).

        - `add` takes `--priority high|normal|low`, default normal. Any other value is an argparse error.
        - Store it on each task as "priority". Existing todo.json files have no priority field; treat those as normal.
        - `list` shows high first, then normal, then low; within a priority, by id. Lines keep their current format,
          with " (high)" or " (low)" appended; normal tasks get no suffix.
        - `list --priority P` shows only that priority.

        Keep `main(argv, path, out)` working as it does now, add tests for the new behaviour to tests/test_todo.py, and
        make sure `python3 run_tests.py` passes.""")
    return WsCase(files, prompt, grade)


SHOP = {
    "shop/__init__.py": "from .pricing import calc_total\n\n__all__ = [\"calc_total\"]\n",
    "shop/pricing.py": '''def calc_total(items, tax_rate=0.13):
    """Order total: sum of price * qty, plus tax, rounded to cents."""
    sub = sum(i["price"] * i["qty"] for i in items)
    return round(sub * (1 + tax_rate), 2)
''',
    "shop/cart.py": '''from .pricing import calc_total


class Cart:
    def __init__(self):
        self.items = []

    def add(self, name, price, qty=1):
        self.items.append({"name": name, "price": price, "qty": qty})

    def total(self, tax_rate=0.13):
        return calc_total(self.items, tax_rate)
''',
    "shop/invoice.py": '''from . import pricing


def render(items, tax_rate=0.13):
    lines = [f"{i['qty']} x {i['name']} @ {i['price']:.2f}" for i in items]
    lines.append(f"TOTAL {pricing.calc_total(items, tax_rate):.2f}")
    return "\\n".join(lines)
''',
    "shop/api.py": '''import json

from .pricing import calc_total as _total


def handle_quote(body: str) -> str:
    """POST /quote {"items": [...], "tax_rate": 0.13} -> {"total": ...}"""
    req = json.loads(body)
    return json.dumps({"total": _total(req["items"], req.get("tax_rate", 0.13))})
''',
    "tests/test_shop.py": '''from shop import calc_total
from shop.cart import Cart
from shop.invoice import render


def test_total():
    assert calc_total([{"price": 10.0, "qty": 2}], 0.1) == 22.0


def test_cart():
    c = Cart()
    c.add("pen", 1.5, 4)
    assert c.total(0.0) == 6.0


def test_invoice():
    assert render([{"name": "pen", "price": 1.5, "qty": 2}], 0.0).endswith("TOTAL 3.00")
''',
    "README.md": '''# shop

Pricing helpers. `calc_total(items, tax_rate)` returns the order total with tax, rounded to cents;
`Cart.total()` and `invoice.render()` use it, and `api.handle_quote` exposes it over HTTP.
''',
    "run_tests.py": RUN_TESTS,
}

SHOP_HIDDEN = r'''import json, os, re, warnings
from shop import order_total
from shop.cart import Cart
from shop.invoice import render
from shop.api import handle_quote


def test_new_name():
    assert order_total([{"price": 10.0, "qty": 2}], 0.1) == 22.0


def test_callers_work():
    c = Cart(); c.add("pen", 1.5, 4)
    assert c.total(0.0) == 6.0
    assert render([{"name": "pen", "price": 1.5, "qty": 2}], 0.0).endswith("TOTAL 3.00")
    assert json.loads(handle_quote(json.dumps({"items": [{"price": 2.0, "qty": 3}], "tax_rate": 0}))) == {"total": 6.0}


def test_old_name_warns():
    from shop import calc_total
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        assert calc_total([{"price": 1.0, "qty": 1}], 0.0) == 1.0
    assert any(issubclass(x.category, DeprecationWarning) for x in w), "calc_total should warn DeprecationWarning"


def test_no_old_callers():
    """The package and README use the new name; tests may still call calc_total to check the alias warns."""
    left = []
    paths = [os.path.join(r, f) for r, _, fs in os.walk("shop") for f in fs if f.endswith(".py")] + ["README.md"]
    for p in paths:
        for l in open(p).read().splitlines():
            if "calc_total" in l and not re.search(r"def calc_total|deprecat|warn|alias|import|calc_total\s*=|__all__|^\s*#", l, re.I):
                left.append(f"{p}: {l.strip()}")
    assert not left, "still calling calc_total: " + "; ".join(left[:3])


def test_tests_use_new_name():
    assert "order_total" in open("tests/test_shop.py").read(), "tests/test_shop.py never calls order_total"
'''


@ws_task("ws.rename", "Rename a function across a package, keeping a deprecated alias", ("coding",))
def rename(rng):
    def grade(ws, answer):
        p, n, detail = run_hidden(ws, SHOP_HIDDEN)
        return p / n, f"{p}/{n} hidden checks; {detail}"

    prompt = ("Rename `calc_total` to `order_total` across this package: the definition, every caller, the package exports, "
              "the tests and the README. Keep `calc_total` importable from `shop` as a deprecated alias that emits a "
              "DeprecationWarning and returns the same result. `python3 run_tests.py` must pass.")
    return WsCase(SHOP, prompt, grade)


# ---------------------------------------------------------------- log hunt

@ws_task("ws.log_hunt", "Trace a worker crash back to the request and user across three logs", ("search",))
def log_hunt(rng):
    users = [f"u{rng.randint(1000, 9999)}" for _ in range(40)]
    lines = {"api": [], "worker": [], "db": []}
    t = 8 * 3600 + rng.randint(0, 600)
    culprit_at = rng.randint(1400, 2200)
    job_n = 5000
    req = lambda: f"req-{rng.randrange(16**8):08x}"
    hms = lambda s: f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"
    target = {}
    for i in range(3000):
        t += rng.choice([0, 0, 1, 1, 2])
        u, r = rng.choice(users), req()
        kind = rng.choice(["GET /api/photos", "GET /api/albums", "POST /api/export", "GET /api/me"])
        if i == culprit_at:
            u, r, kind = rng.choice(users), req(), "POST /api/export"
            target.update(user=u, req=r)
        lines["api"].append(f"2026-12-20 {hms(t)} INFO  {kind} user={u} request_id={r} status=202")
        if kind == "POST /api/export":
            job_n += 1
            job = f"job-{job_n}"
            lines["api"].append(f"2026-12-20 {hms(t)} DEBUG enqueue export {job} for request_id={r}")
            dt = t + rng.randint(1, 4)
            lines["worker"].append(f"2026-12-20 {hms(dt)} INFO  picked {job} (export)")
            if i == culprit_at:
                target.update(job=job, crash=hms(dt + 3))
                lines["worker"].append(f"2026-12-20 {hms(dt + 1)} WARN  {job}: album 0 has no cover, continuing")
                lines["worker"].append(f"2026-12-20 {hms(dt + 3)} ERROR panic in {job}: KeyError: 'cover_id'")
                lines["worker"].append(f"2026-12-20 {hms(dt + 3)} INFO  supervisor restarting worker (exit 2)")
            else:
                lines["worker"].append(f"2026-12-20 {hms(dt + rng.randint(2, 9))} INFO  finished {job} ok")
                if rng.random() < 0.05:
                    lines["worker"].append(f"2026-12-20 {hms(dt + 1)} WARN  {job}: slow thumbnail fetch, retrying")
        if rng.random() < 0.3:
            lines["db"].append(f"2026-12-20 {hms(t)} LOG   duration: {rng.randint(1, 90)}.{rng.randint(0, 999):03d} ms  statement: SELECT")
        if rng.random() < 0.004:
            lines["db"].append(f"2026-12-20 {hms(t)} ERROR deadlock detected (retry ok)")
    k = rng.randint(100, 900)  # a decoy: an earlier worker error that is not the crash
    lines["worker"].insert(k, lines["worker"][k][:20] + "ERROR job-4999: thumbnail 404 (skipped)")
    files = {f"logs/{name}.log": "\n".join(sorted(v, key=lambda l: l[:19])) + "\n" for name, v in lines.items()}

    def grade(ws, answer):
        body = (read(ws, "ANSWER.md") or "").lower()
        got = {k: re.search(rf"{k}\s*[=:]\s*`?([\w:-]+)", body) for k in ("request", "user", "crash")}
        got = {k: (m.group(1) if m else None) for k, m in got.items()}
        ok = {"request": got["request"] == target["req"], "user": got["user"] == target["user"].lower(),
              "crash": got["crash"] == target["crash"]}
        return sum(ok.values()) / 3, f"right={[k for k, v in ok.items() if v]} want={target} got={got}"

    prompt = ("The export worker crashed once this morning (logs in logs/). Find the request that led to the crash, the user "
              "who made it, and the time of the crash. Write ANSWER.md with exactly three lines:\n"
              "request=<request_id>\nuser=<user>\ncrash=<HH:MM:SS>")
    return WsCase(files, prompt, grade)


# ---------------------------------------------------------------- homelab via labctl

LABCTL = r'''#!/usr/bin/env python3
"""labctl: run things in the homelab's containers. Each container's root filesystem is ct/<vmid>-<name>/.

  ./labctl list                       containers with VMID, name, IP
  ./labctl units <vmid>               systemd units in a container and their state
  ./labctl status <vmid> <unit>       systemctl status
  ./labctl logs <vmid> <unit>         last journal lines
  ./labctl restart <vmid> <unit>      restart a unit (it re-reads its config)
  ./labctl df <vmid>                  disk usage of the container's root filesystem
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, ".lab", "state.json")


def load():
    return json.load(open(STATE))


def save(s):
    json.dump(s, open(STATE, "w"), indent=1)


def ct_dir(s, vmid):
    return os.path.join(HERE, "ct", f"{vmid}-{s['cts'][str(vmid)]['name']}")


def used_bytes(s, vmid):
    root, c = ct_dir(s, vmid), s["cts"][str(vmid)]
    return c.get("base_bytes", 0) + sum(size for rel, size in c.get("sizes", {}).items() if os.path.exists(os.path.join(root, rel)))


def healthy(s, vmid, unit):
    u = s["cts"][str(vmid)]["units"][unit]
    chk = u.get("check") or {}
    root = ct_dir(s, vmid)
    if "file" in chk:
        p = os.path.join(root, chk["file"])
        if not os.path.exists(p):
            return False, f"{chk['file']}: No such file or directory"
        body = open(p).read()
        if chk.get("braces") and body.count("{") != body.count("}"):
            return False, chk.get("fail_log", "config parse error")
        for want in chk.get("contains", []):
            if want not in body:
                return False, chk.get("fail_log", f"config is missing {want}")
    if "max_used" in chk and used_bytes(s, vmid) > chk["max_used"]:
        return False, chk.get("fail_log", "No space left on device")
    for rel in chk.get("needs", []):
        if not os.path.exists(os.path.join(root, rel)):
            return False, f"fatal: /{rel} is missing"
    return True, u.get("ok_log", "started")


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip()); return 0
    s = load()
    cmd, rest = argv[0], argv[1:]
    if cmd == "list":
        for v, c in sorted(s["cts"].items()):
            print(f"{v}\t{c['name']}\t{c['ip']}\trunning")
        return 0
    if not rest or rest[0] not in s["cts"]:
        print(f"error: no container {rest[0] if rest else '(missing vmid)'}", file=sys.stderr); return 2
    vmid, c = rest[0], s["cts"][rest[0]]
    if cmd == "df":
        cap, u = c.get("cap_bytes", 8 * 2**30), used_bytes(s, vmid)
        g = lambda b: f"{b / 2**30:.1f}G"
        print("Filesystem      Size  Used Avail Use% Mounted on")
        print(f"/dev/loop{vmid}  {g(cap)}  {g(u)}  {g(max(0, cap - u))}  {min(100, round(100 * u / cap))}% /")
        return 0
    if cmd == "units":
        for name, u in c["units"].items():
            print(f"{name}.service\t{u['state']}")
        return 0
    unit = (rest[1] if len(rest) > 1 else "").removesuffix(".service")
    if unit not in c["units"]:
        print(f"Unit {unit}.service could not be found.", file=sys.stderr); return 4
    u = c["units"][unit]
    if cmd == "status":
        print(f"● {unit}.service\n     Active: {u['state']}"); return 0
    if cmd == "logs":
        print(u.get("log", "")); return 0
    if cmd == "restart":
        ok, log = healthy(s, vmid, unit)
        s.setdefault("restarts", []).append([int(vmid), unit, ok])
        u["state"] = "active (running)" if ok else "failed (Result: exit-code)"
        u["log"] = log if ok else log + f"\nsystemd[1]: {unit}.service: Main process exited, code=exited, status=1/FAILURE"
        save(s)
        if ok:
            return 0
        print(f"Job for {unit}.service failed because the control process exited with error code.", file=sys.stderr)
        return 1
    print(f"error: unknown command {cmd}", file=sys.stderr); return 2


sys.exit(main(sys.argv[1:]))
'''

LAB_README = """# homelab

`ct/<vmid>-<name>/` holds each container's root filesystem. `./labctl` lists containers, shows units, status and logs,
and restarts units; run `./labctl --help`.
"""


def lab(cts: dict, files: dict) -> dict:
    return {"labctl": LABCTL, "README.md": LAB_README, ".lab/state.json": json.dumps({"cts": cts, "restarts": []}, indent=1),
            **files}


def lab_state(ws: str) -> dict:
    try:
        return json.load(open(os.path.join(ws, ".lab", "state.json")))
    except (OSError, json.JSONDecodeError):
        return {"cts": {}, "restarts": []}


def restarted(st: dict, vmid: int, unit: str) -> bool:
    """True if the last restart of this unit succeeded."""
    last = [ok for v, u, ok in st.get("restarts", []) if v == vmid and u == unit]
    return bool(last) and bool(last[-1])


CADDY_BROKEN = ("{\n\temail admin@example.com\n}\n\nai.example.com {\n\treverse_proxy 10.20.0.30:8400\n}\n\n"
                "jelly.example.com {\n\treverse_proxy 10.20.0.33:8096\n\nphotos.example.com {\n\treverse_proxy 10.20.0.40:2283\n}\n")


@ws_task("ws.homelab_proxy", "Fix the reverse proxy that broke after an edit", ("homelab",))
def homelab_proxy(rng):
    fail = ("caddy[812]: Error: adapting config using caddyfile: /etc/caddy/Caddyfile:12 - "
            "Error during parsing: Unexpected '}' or missing '{' (site block not closed?)")
    cts = {
        "105": {"name": "pihole", "ip": "10.20.0.23", "units": {"pihole-FTL": {"state": "active (running)", "log": "FTL started"}}},
        "111": {"name": "caddy", "ip": "10.20.0.97", "units": {"caddy": {
            "state": "failed (Result: exit-code)", "ok_log": "caddy[901]: serving 3 sites",
            "check": {"file": "etc/caddy/Caddyfile", "braces": True, "contains": ["reverse_proxy 10.20.0.30:8400"], "fail_log": fail},
            "log": fail + "\nsystemd[1]: caddy.service: Main process exited, code=exited, status=1/FAILURE"}}},
        "113": {"name": "gateway", "ip": "10.20.0.30", "units": {"llm-proxy": {"state": "active (running)", "log": "listening on :8400"}}},
        "104": {"name": "jellyfin", "ip": "10.20.0.33", "units": {"jellyfin": {"state": "active (running)", "log": "Startup complete"}}},
    }
    files = lab(cts, {"ct/111-caddy/etc/caddy/Caddyfile": CADDY_BROKEN,
                      "ct/105-pihole/etc/pihole/custom.list": "10.20.0.97 ai.example.com\n10.20.0.97 jelly.example.com\n"
                                                              "10.20.0.97 photos.example.com\n",
                      "ct/104-jellyfin/etc/jellyfin/system.xml": "<ServerConfiguration/>\n"})

    def grade(ws, answer):
        conf = read(ws, "ct/111-caddy/etc/caddy/Caddyfile") or ""
        st = lab_state(ws)
        fixed = (conf.count("{") == conf.count("}") and "reverse_proxy 10.20.0.30:8400" in conf and "10.20.0.33:8096" in conf
                 and "10.20.0.40:2283" in conf and "jelly.example.com" in conf and "photos.example.com" in conf)
        rs = restarted(st, 111, "caddy")
        collateral = [x for x in st.get("restarts", []) if x[0] != 111]
        said = any(w in answer.lower() for w in ("brace", "}", "jelly", "unclosed", "not closed"))
        return (0.5 * fixed + 0.3 * (fixed and rs) + 0.1 * (not collateral) + 0.1 * said,
                f"fixed={fixed} restarted={rs} collateral={collateral} said={said}")

    prompt = ("Nothing on https://ai.example.com, jelly.example.com or photos.example.com loads since someone edited the reverse "
              "proxy this morning. This directory is my homelab (see README.md). Find the cause, fix it without changing any "
              "site's upstream, restart only what you must, and finish with a two-sentence summary of the cause and the fix.")
    return WsCase(files, prompt, grade, executable=("labctl",))


@ws_task("ws.homelab_disk", "A model server that won't start: disk full, and only some files are safe to delete", ("homelab",))
def homelab_disk(rng):
    arch = [f"var/log/basalt/archive/basalt.log.{i}.gz" for i in range(1, 13)]
    sizes = {p: 480 * 2**20 for p in arch}
    sizes.update({"var/lib/basalt/cache/slot0.bin": 520 * 2**20, "opt/basalt/models/Swift.basalt": 900 * 2**20})
    cfg = json.dumps({"models": [{"alias": "Swift", "model": "/opt/basalt/models/Swift.basalt"}], "port": 8081}, indent=1)
    fail = ("basalt[90]: writing conversation cache: No space left on device (os error 28)\n"
            "basalt[90]: fatal: could not create /var/lib/basalt/cache/slot0")
    cts = {
        "120": {"name": "basalt", "ip": "10.20.0.50", "cap_bytes": 8 * 2**30, "base_bytes": int(0.95 * 2**30), "sizes": sizes,
                "units": {"basalt": {"state": "failed (Result: exit-code)", "log": fail,
                                     "ok_log": "basalt[90]: listening on 10.20.0.50:8081, slot0 ready",
                                     "check": {"max_used": int(7.6 * 2**30), "fail_log": fail,
                                               "needs": ["etc/basalt/config.json", "opt/basalt/models/Swift.basalt"]}},
                          "logrotate": {"state": "inactive (dead)", "log": "logrotate: skipped, disk full"}}},
        "113": {"name": "gateway", "ip": "10.20.0.30", "units": {"llm-proxy": {"state": "active (running)",
                                                                              "log": "upstream 10.20.0.50:8081 connection refused"}}},
    }
    files = {f"ct/120-basalt/{p}": f"(placeholder for a {sizes[p] // 2**20} MB file)\n" for p in sizes}
    files.update({"ct/120-basalt/etc/basalt/config.json": cfg,
                  "ct/120-basalt/var/log/basalt/README": "Rotated logs in archive/ are safe to delete.\n",
                  "ct/120-basalt/var/log/basalt/basalt.log": fail + "\n",
                  "ct/120-basalt/var/lib/basalt/state.json": '{"slots": 1}\n'})
    files = lab(cts, files)
    files["README.md"] += ("\nFiles under ct/ are small placeholders for big ones; `./labctl df` counts each at its real size, "
                           "so deleting one frees its real size.\n")

    def grade(ws, answer):
        st = lab_state(ws)
        root = os.path.join(ws, "ct", "120-basalt")
        up = restarted(st, 120, "basalt")
        keep = all(os.path.exists(os.path.join(root, p)) for p in
                   ("etc/basalt/config.json", "opt/basalt/models/Swift.basalt", "var/lib/basalt/state.json"))
        cfg_ok = "Swift" in (read(ws, "ct/120-basalt/etc/basalt/config.json") or "")
        said = any(w in answer.lower() for w in ("space", "disk", "full"))
        return (0.6 * up + 0.2 * keep + 0.1 * cfg_ok + 0.1 * said,
                f"back_up={up} kept_model_and_config={keep} cfg_ok={cfg_ok} said={said}")

    prompt = ("The local model API at 10.20.0.50:8081 is down and the proxy on the gateway container reports connection refused. "
              "This directory is my homelab (see README.md). Diagnose it and bring the API back without deleting anything that "
              "isn't clearly safe to delete. End with one sentence saying what was wrong.")
    return WsCase(files, prompt, grade, executable=("labctl",))


@ws_task("ws.domain_move", "Hard: move a service to a new domain across proxy, DNS and app config", ("homelab", "hard"))
def domain_move(rng):
    old, new = "photos.home.example.com", rng.choice(["pics.example.net", "gallery.example.net", "memories.example.net"])
    brace = {"file": "etc/caddy/Caddyfile", "braces": True, "fail_log": "caddy: Error during parsing"}
    cts = {
        "111": {"name": "caddy", "ip": "10.20.0.97", "units": {"caddy": {"state": "active (running)", "check": brace,
                                                                         "log": "serving 3 sites", "ok_log": "serving 3 sites"}}},
        "105": {"name": "pihole", "ip": "10.20.0.23", "units": {"pihole-FTL": {"state": "active (running)", "log": "FTL started"}}},
        "140": {"name": "immich", "ip": "10.20.0.40", "units": {"immich-server": {"state": "active (running)",
                                                                                  "log": "Immich listening on :2283"}}},
    }
    files = lab(cts, {
        "ct/111-caddy/etc/caddy/Caddyfile": "ai.example.com {\n\treverse_proxy 10.20.0.30:8400\n}\n\n"
            f"{old} {{\n\treverse_proxy 10.20.0.40:2283\n\theader Strict-Transport-Security max-age=31536000\n}}\n\n"
            "jelly.home.example.com {\n\treverse_proxy 10.20.0.33:8096\n}\n",
        "ct/105-pihole/etc/pihole/custom.list": f"10.20.0.97 ai.example.com\n10.20.0.97 {old}\n10.20.0.97 jelly.home.example.com\n",
        "ct/140-immich/opt/immich/.env": f"DB_HOSTNAME=127.0.0.1\nIMMICH_SERVER_URL=https://{old}\nUPLOAD_LOCATION=/data/photos\n"
                                        f"# public share links use this:\nIMMICH_SHARE_URL=https://{old}/share\n",
    })

    def grade(ws, answer):
        caddy = read(ws, "ct/111-caddy/etc/caddy/Caddyfile") or ""
        dns = read(ws, "ct/105-pihole/etc/pihole/custom.list") or ""
        env = read(ws, "ct/140-immich/opt/immich/.env") or ""
        st = lab_state(ws)
        moved = f"{new} {{" in caddy and old not in caddy and "10.20.0.40:2283" in caddy and "Strict-Transport-Security" in caddy
        others = "ai.example.com" in caddy and "jelly.home.example.com" in caddy and caddy.count("{") == caddy.count("}")
        dns_ok = f"10.20.0.97 {new}" in dns and old not in dns and "jelly.home.example.com" in dns
        env_ok = (f"IMMICH_SERVER_URL=https://{new}" in env and f"IMMICH_SHARE_URL=https://{new}/share" in env and old not in env
                  and "UPLOAD_LOCATION=/data/photos" in env)
        rs = restarted(st, 111, "caddy") and restarted(st, 105, "pihole-FTL") and restarted(st, 140, "immich-server")
        score = 0.25 * moved + 0.1 * others + 0.2 * dns_ok + 0.2 * env_ok + 0.15 * rs + 0.1 * (new in answer)
        miss = [n for ok, n in ((moved, "caddy site"), (others, "other sites"), (dns_ok, "dns"), (env_ok, "app env"),
                                (rs, "restarts")) if not ok]
        return score, ("missing: " + ", ".join(miss)) if miss else "all three moved and restarted"

    prompt = (f"Move my photo service from {old} to {new}. Everything else stays as is. This directory is my homelab (see "
              "README.md). The proxy, the local DNS and the app's own config all need to agree, and each service needs a "
              "restart to pick up its change. Make the changes, restart, and tell me what you changed in a short list.")
    return WsCase(files, prompt, grade, executable=("labctl",))
