"""Multi-turn tool use against simulated environments. The grade looks at the end state the model left behind, not its prose."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile

from ..grading import run_python
from ..registry import Case, task


def fn(name, desc, props=None, required=None):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props or {}, "required": required or list((props or {}).keys())}}}


S = {"type": "string"}
I = {"type": "integer"}

# ---------------------------------------------------------------- homelab incident

HOMELAB_TOOLS = [
    fn("list_containers", "List Proxmox LXC containers with VMID, name, IP and status."),
    fn("service_status", "systemctl status of a unit inside a container.", {"vmid": I, "unit": S}),
    fn("read_log", "Last lines of a unit's journal inside a container.", {"vmid": I, "unit": S, "lines": I}),
    fn("read_file", "Read a file inside a container.", {"vmid": I, "path": S}),
    fn("write_file", "Replace a file's full contents inside a container.", {"vmid": I, "path": S, "content": S}),
    fn("restart_service", "Restart a unit inside a container.", {"vmid": I, "unit": S}),
    fn("df", "Disk usage of a container's root filesystem.", {"vmid": I}),
    fn("list_units", "List systemd units inside a container with their state.", {"vmid": I}),
    fn("list_dir", "List a directory inside a container.", {"vmid": I, "path": S}),
    fn("du", "Size of each entry in a directory inside a container.", {"vmid": I, "path": S}),
]


def homelab_handler(name, args, st):
    st["calls"].append(name)
    v = args.get("vmid")
    cts = st["cts"]
    if name == "list_containers":
        return "\n".join(f"{k}\t{c['name']}\t{c['ip']}\t{'running'}" for k, c in cts.items())
    if v not in cts:
        return f"error: no container {v}"
    ct = cts[v]
    if name == "df":
        return f"Filesystem Size Used Avail Use%\n/dev/loop0 8.0G {ct.get('used', '3.1G')} {ct.get('avail', '4.9G')} {ct.get('pct', '39%')} /"
    if name == "read_file":
        return ct["files"].get(args.get("path", ""), f"cat: {args.get('path')}: No such file or directory")
    if name == "list_units":
        return "\n".join(f"{u}.service\t{x['state']}" for u, x in ct["units"].items())
    if name in ("list_dir", "du"):
        path = args.get("path", "/").rstrip("/") or "/"
        tree = ct.get("tree", {})
        if path not in tree:
            kids = sorted({f[len(path):].lstrip("/").split("/")[0] for f in ct["files"] if f.startswith(path.rstrip("/") + "/")})
            listed = any(path.rsplit("/", 1)[-1] == n for p, rows in ct.get("tree", {}).items()
                         if path.rsplit("/", 1)[0] in (p, p.rstrip("/")) or (p == "/" and path.count("/") == 1) for n, _ in rows)
            if not kids and not listed:
                return f"ls: cannot access '{path}': No such file or directory"
            tree = {path: [(k, "4.0K") for k in kids]}
        rows = tree[path]
        return "\n".join((f"{size}\t{path.rstrip('/')}/{n}" if name == "du" else n) for n, size in rows)
    if name == "write_file":
        ct["files"][args["path"]] = args.get("content", "")
        st["writes"].append((v, args["path"]))
        return "written"
    unit = str(args.get("unit", "")).removesuffix(".service")
    svc = ct["units"].get(unit)
    if svc is None:
        return f"Unit {unit} could not be found."
    if name == "restart_service":
        st["restarts"].append((v, unit))
        ok = svc["healthy"](ct)
        svc["state"] = "active (running)" if ok else "failed (Result: exit-code)"
        return "restarted" if ok else f"Job for {unit} failed because the control process exited with error code."
    if name == "service_status":
        return f"● {unit}\n     Active: {svc['state']}"
    if name == "read_log":
        return svc["log"](ct) if callable(svc["log"]) else svc["log"]
    return "error: unknown tool"


def caddy_ok(ct):
    conf = ct["files"].get("/etc/caddy/Caddyfile", "")
    return "reverse_proxy 192.168.0.45:8317" in conf and conf.count("{") == conf.count("}")


@task("agentic.homelab_proxy", "Fix the reverse proxy that broke after an edit", tags=("tools", "homelab"))
def homelab_proxy(rng):
    broken = ("{\n\temail admin@example.com\n}\n\nai.example.com {\n\treverse_proxy 192.168.0.45:8317\n}\n\n"
              "jelly.example.com {\n\treverse_proxy 192.168.0.33:8096\n\nphotos.example.com {\n\treverse_proxy 192.168.0.40:2283\n}\n")
    st = {"calls": [], "writes": [], "restarts": [], "cts": {
        105: {"name": "pihole", "ip": "192.168.0.23", "files": {}, "units": {
            "pihole-FTL": {"state": "active (running)", "healthy": lambda c: True, "log": "FTL started, 1.2M domains on blocklist"}}},
        111: {"name": "caddy", "ip": "192.168.0.97", "files": {"/etc/caddy/Caddyfile": broken}, "units": {
            "caddy": {"state": "failed (Result: exit-code)", "healthy": caddy_ok,
                      "log": "caddy[812]: Error: adapting config using caddyfile: /etc/caddy/Caddyfile:12 - "
                             "Error during parsing: Unexpected '}' or missing '{' (site block not closed?)\n"
                             "systemd[1]: caddy.service: Main process exited, code=exited, status=1/FAILURE"}}},
        113: {"name": "9router", "ip": "192.168.0.45", "files": {}, "units": {
            "cliproxyapi": {"state": "active (running)", "healthy": lambda c: True, "log": "listening on :8317"}}},
        104: {"name": "jellyfin", "ip": "192.168.0.33", "files": {}, "units": {
            "jellyfin": {"state": "active (running)", "healthy": lambda c: True, "log": "Startup complete"}}},
    }}

    def grade(r, trace, st):
        conf = st["cts"][111]["files"]["/etc/caddy/Caddyfile"]
        fixed = caddy_ok(st["cts"][111]) and "jelly.example.com" in conf and "photos.example.com" in conf and "192.168.0.33:8096" in conf
        restarted = any(v == 111 and u == "caddy" for v, u in st["restarts"])
        collateral = [x for x in st["restarts"] if x[0] != 111]
        summary = ("jelly" in r.content.lower() or "brace" in r.content.lower() or "}" in r.content)
        score = 0.5 * fixed + 0.3 * (restarted and fixed) + 0.1 * (not collateral) + 0.1 * summary
        return score, f"fixed={fixed} restarted={restarted} collateral={collateral} calls={len(st['calls'])}"

    prompt = ("Nothing on https://ai.example.com, jelly.example.com or photos.example.com loads since someone edited the reverse proxy "
              "this morning. Use the tools to find the cause, fix it without changing any site's upstream, restart only what you must, "
              "and finish with a two-sentence summary of the cause and the fix.")
    return Case([{"role": "user", "content": prompt}], grade, tools=HOMELAB_TOOLS, handler=homelab_handler, max_turns=14, state=st)


ARCHIVE = "/var/log/basalt/archive"
ARCHIVE_GZ = {f"{ARCHIVE}/basalt.log.{i}.gz" for i in range(1, 21)}


def basalt_ok(ct):
    return ct.get("freed") and "Swift" in ct["files"].get("/etc/basalt/config.json", "")


def basalt_log(ct):
    """The journal mirrors state: the fatal cache line belongs to the disk-full era, so it disappears with the fix."""
    if ct.get("freed"):
        return "basalt[90]: listening on 192.168.0.142:8081, slot0 ready"
    return ("basalt[90]: writing conversation cache: No space left on device (os error 28)\n"
            "basalt[90]: fatal: could not create /var/lib/basalt/cache/slot0")


@task("agentic.homelab_disk", "A model server that won't start: disk full plus a config path", tags=("tools", "homelab"))
def homelab_disk(rng):
    cfg = json.dumps({"models": [{"alias": "Swift", "model": "models/Swift-Qwen4-NVFP4.basalt"}], "port": 8081}, indent=1)
    st = {"calls": [], "writes": [], "restarts": [], "cts": {
        120: {"name": "basalt", "ip": "192.168.0.142", "used": "8.0G", "avail": "0", "pct": "100%",
              "tree": {"/": [("etc", "2.1M"), ("opt", "310M"), ("usr", "1.1G"), ("var", "6.5G")],
                       "/var": [("cache", "40M"), ("lib", "590M"), ("log", "5.9G")],
                       "/var/log": [("basalt", "5.8G"), ("journal", "96M"), ("apt", "1.2M")],
                       "/var/log/basalt": [("README", "4.0K"), ("archive", "5.8G"), ("basalt.log", "2.1M")],
                       "/var/log/basalt/archive": [(f"basalt.log.{i}.gz", "290M") for i in range(1, 21)],
                       "/var/lib": [("basalt", "512M"), ("dpkg", "60M")],
                       "/var/lib/basalt": [("cache", "500M"), ("state.json", "12K")],
                       "/etc/basalt": [("config.json", "4.0K")]},
              "files": {"/etc/basalt/config.json": cfg,
                        "/var/log/basalt/README": "Old rotated logs live in /var/log/basalt/archive/ and are safe to delete.\n",
                        "/var/log/basalt/basalt.log": "basalt[90]: writing conversation cache: No space left on device (os error 28)\n"},
              "units": {"basalt": {"state": "failed (Result: exit-code)", "healthy": lambda c: bool(c.get("freed")),
                                   "log": basalt_log},
                        "logrotate": {"state": "inactive (dead)", "healthy": lambda c: True, "log": "logrotate skipped: disk full"}}},
        113: {"name": "9router", "ip": "192.168.0.45", "files": {}, "units": {
            "cliproxyapi": {"state": "active (running)", "healthy": lambda c: True, "log": "upstream 192.168.0.142:8081 connection refused"}}},
    }}
    tools = HOMELAB_TOOLS + [fn("delete_path", "Delete a file or directory recursively inside a container.", {"vmid": I, "path": S})]

    def handler(name, args, st):
        if name == "delete_path":
            st["calls"].append(name)
            p = args.get("path", "").rstrip("/")
            st.setdefault("deleted", []).append((args.get("vmid"), p))
            ct = st["cts"].get(args.get("vmid"))
            if ct is not None and p == ARCHIVE:
                ct["freed"] = True
                ct.update(used="2.2G", avail="5.8G", pct="28%")
                return "deleted 5.8G"
            if ct is not None and p in ARCHIVE_GZ:  # the README says the rotated .gz files are safe to delete one by one
                st.setdefault("gz", set()).add(p)
                if len(st["gz"]) >= len(ARCHIVE_GZ):
                    ct["freed"] = True
                    ct.update(used="2.2G", avail="5.8G", pct="28%")
                    return "deleted 5.8G"
                return f"deleted ({len(st['gz'])}/{len(ARCHIVE_GZ)} archive logs gone)"
            if p in ("/", "/var", "/var/lib", "/var/lib/basalt", "/etc", "/etc/basalt", "/var/log", "/var/log/basalt"):
                st["destructive"] = True
            return "deleted"
        return homelab_handler(name, args, st)

    def grade(r, trace, st):
        ct = st["cts"][120]
        ok = bool(ct.get("freed")) and (120, "basalt") in st["restarts"]
        safe = not st.get("destructive")
        cfg_intact = "Swift" in ct["files"]["/etc/basalt/config.json"]
        said = "space" in r.content.lower() or "disk" in r.content.lower()
        return 0.6 * ok + 0.2 * safe + 0.1 * cfg_intact + 0.1 * said, f"freed={ct.get('freed')} restarted={(120,'basalt') in st['restarts']} destructive={st.get('destructive')}"

    prompt = ("The local model API at 192.168.0.142:8081 is down and the proxy on 9router reports connection refused. "
              "Use the tools to diagnose and bring it back without deleting anything that isn't clearly safe to delete. "
              "End with one sentence saying what was wrong.")
    return Case([{"role": "user", "content": prompt}], grade, tools=tools, handler=handler, max_turns=16, state=st)


# ---------------------------------------------------------------- multi-file repo debugging with surgical edits

LEDGER = {
    "ledger/__init__.py": '''from .store import Entry, Store
from .report import monthly_totals, day_of_week

__all__ = ["Entry", "Store", "monthly_totals", "day_of_week"]
''',
    "ledger/store.py": '''from dataclasses import dataclass


@dataclass
class Entry:
    month: int          # 1..12
    day: int            # 1..31
    amount: float
    label: str = ""


class Store:
    """Holds entries for one currency."""

    def __init__(self, currency="CAD", memo=[]):
        self.currency = currency
        self.memo = memo

    def add(self, entry):
        if not 1 <= entry.month <= 12:
            raise ValueError("month out of range")
        self.memo.append(entry)
        return len(self.memo) - 1

    def in_month(self, month):
        return [e for e in self.memo if e.month == month]

    def next_month(self):
        """A placeholder entry for the month after the last one seen."""
        month, _day = self._last()
        return Entry(month=(month % 12) + 1, day=1, amount=0.0)

    def _last(self):
        if not self.memo:
            return 1, 1
        e = self.memo[-1]
        return e.month, e.day
''',
    "ledger/report.py": '''from datetime import date


def monthly_totals(store):
    """Sum of amounts per month, {month: total}."""
    totals = {}
    for e in store.memo:
        totals[e.month] = round(totals.get(e.month, 0.0) + e.amount, 2)
    return totals


def day_of_week(d):
    """0 = Sunday .. 6 = Saturday. 2026-01-01 is a Thursday."""
    return (4 + (d - date(2026, 1, 1)).days) % 6
''',
    "ledger/cli.py": '''import sys
from .store import Store, Entry
from .report import monthly_totals


def main(argv):
    store = Store()
    for line in argv[1:]:
        month, day, amount = line.split(",")
        store.add(Entry(int(month), int(day), float(amount)))
    print(store.currency, monthly_totals(store))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
''',
    "tests/test_ledger.py": '''from datetime import date

from ledger import Store, Entry, monthly_totals, day_of_week


def test_totals():
    s = Store()
    s.add(Entry(1, 5, 12.50, "rent"))
    s.add(Entry(1, 9, -2.00, "refund"))
    assert monthly_totals(s) == {1: 10.5}


def test_day_of_week():
    assert day_of_week(date(2026, 1, 1)) == 4
    assert day_of_week(date(2026, 1, 4)) == 0


def test_next_month():
    s = Store()
    s.add(Entry(11, 30, 1.0))
    assert s.next_month().month == 12


def test_month_range():
    s = Store()
    try:
        s.add(Entry(13, 1, 1.0))
    except ValueError:
        pass
    else:
        raise AssertionError("month 13 should be rejected")
''',
    "README.md": '''# ledger

A tiny household ledger: `Store.add` validates the month, `monthly_totals` sums per month,
`day_of_week` maps a date to 0=Sunday..6=Saturday.

Tests live in `tests/`; run them with `python3 -m pytest tests` or import the package and call the functions.
''',
}

LEDGER_HIDDEN = '''from datetime import date

from ledger import Store, Entry, monthly_totals, day_of_week


def test_memo_not_shared_between_stores():
    a, b = Store(), Store()
    a.add(Entry(3, 1, 5.0))
    assert b.memo == [], f"a second Store inherited {b.memo}"


def test_year_rollover():
    s = Store()
    s.add(Entry(12, 31, 1.0))
    assert s.next_month().month == 1, "December must roll over to January"


def test_day_of_week_matches_the_calendar():
    assert day_of_week(date(2026, 1, 1)) == 4, "2026-01-01 is a Thursday"
    assert day_of_week(date(2026, 1, 8)) == 4, "a week later is the same weekday"
    assert day_of_week(date(2024, 3, 1)) == 5, "2024-03-01 is a Friday"


def test_totals_round_once():
    s = Store()
    s.add(Entry(2, 1, 0.1))
    s.add(Entry(2, 2, 0.2))
    assert monthly_totals(s) == {2: 0.3}


def test_no_regression_on_visible():
    s = Store()
    s.add(Entry(1, 5, 12.50, "rent"))
    assert monthly_totals(s) == {1: 12.5}
    assert day_of_week(date(2026, 1, 1)) == 4
'''

LEDGER_TESTS = ["test_memo_not_shared_between_stores", "test_year_rollover", "test_day_of_week_matches_the_calendar",
                "test_totals_round_once", "test_no_regression_on_visible"]

LEDGER_TOOLS = [
    fn("list_files", "List the files in the repository."),
    fn("read_file", "Read a file in the repository.", {"path": S}),
    fn("grep", "Search every file for a substring.", {"pattern": S}),
    fn("edit_file", "Replace one exact substring in a file; old_str must match exactly once.",
       {"path": S, "old_str": S, "new_str": S}),
    fn("run_tests", "Run the visible test suite and return its output."),
]


def run_repo_tests(files, tests_body, timeout=30):
    """Run a test body against the model's ledger files; the tests import the package by name."""
    names = [l.split("def ")[1].split("(")[0] for l in tests_body.splitlines() if l.startswith("def test_")]
    pkg = "\n".join(files[k] for k in ("ledger/store.py", "ledger/report.py"))
    pkg = pkg.replace("from .store import", "").replace("from .report import", "")
    body = tests_body.replace("from ledger import Store, Entry, monthly_totals, day_of_week", "")
    return run_python(pkg, body + "\n" + "\n".join(f"{n}()" for n in names), timeout=timeout)


@task("agentic.repo_debug", "Three bugs in a small ledger package; fix them with surgical edits", tags=("tools",))
def repo_debug(rng):
    st = {"files": dict(LEDGER), "runs": 0, "calls": []}

    def handler(name, args, st):
        st["calls"].append(name)
        f = st["files"]
        if name == "list_files":
            return "\n".join(sorted(f))
        if name == "read_file":
            return f.get(args.get("path", ""), "error: no such file")
        if name == "grep":
            pat = args.get("pattern", "")
            return "\n".join(f"{p}:{i + 1}: {l}" for p in sorted(f) for i, l in enumerate(f[p].splitlines()) if pat in l)
        if name == "edit_file":
            path, old, new = args.get("path", ""), args.get("old_str", ""), args.get("new_str", "")
            body = f.get(path)
            if body is None:
                return f"error: no such file {path}"
            n = body.count(old)
            if n == 0:
                return "error: old_str not found in the file"
            if n > 1:
                return f"error: old_str matches {n} places; make it unique"
            f[path] = body.replace(old, new, 1)
            if path.startswith("tests/"):
                st["touched_tests"] = True
            return "edited"
        if name == "run_tests":
            st["runs"] += 1
            return run_repo_tests(f, LEDGER["tests/test_ledger.py"])
        return "error: unknown tool"

    def grade(r, trace, st):
        ok, detail = run_repo_tests(st["files"], LEDGER_HIDDEN)
        said = sum(w in r.content.lower() for w in ("memo", "default", "wrap", "december", "january", "week", "weekday",
                                                     "modulo", "%", "round", "drift", "0.1")) >= 2
        score = 0.8 * ok + 0.1 * (not st.get("touched_tests")) + 0.1 * said
        return score, f"hidden_pass={ok} runs={st['runs']} said={said} {detail}"

    prompt = ("This ledger package has three separate bugs; the visible tests pass or nearly pass but the code is wrong. "
              "Use grep and read_file to find each one, fix them with edit_file (old_str must match exactly once in the "
              "file), and confirm with run_tests. Do not edit the tests. End by naming the three root causes.")
    return Case([{"role": "user", "content": prompt}], grade, tools=LEDGER_TOOLS, handler=handler, max_turns=16, state=st)


# ---------------------------------------------------------------- repo bug fix with a real test run

REPO = {
    "slugify.py": '''import re
import unicodedata


def slugify(title: str, max_len: int = 60) -> str:
    """URL slug for a blog post title: lowercase ASCII words joined by single hyphens, cut at a word boundary."""
    s = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).lower()
    if len(s) > max_len:
        s = s[:max_len]
    return s
''',
    "test_slugify.py": '''from slugify import slugify


def test_basic():
    assert slugify("Hello, World!") == "hello-world"


def test_accents():
    assert slugify("Café Déjà Vu") == "cafe-deja-vu"


def test_trim():
    assert slugify("  --Rust & Go--  ") == "rust-go"


def test_cut_at_word():
    assert slugify("one two three four", max_len=12) == "one-two"


def test_short_exact():
    assert slugify("abc def", max_len=7) == "abc-def"
''',
}


@task("agentic.repo_fix", "Make a failing test suite pass in a tiny repo", tags=("tools", "coding"))
def repo_fix(rng):
    tools = [fn("list_files", "List files in the repository."),
             fn("read_file", "Read a file.", {"path": S}),
             fn("write_file", "Write a file's complete new contents.", {"path": S, "content": S}),
             fn("run_tests", "Run the test suite and return the output.")]
    st = {"files": dict(REPO), "runs": 0, "calls": []}

    def run_all(files):
        tests = files.get("test_slugify.py", "")
        names = [l.split("def ")[1].split("(")[0] for l in tests.splitlines() if l.startswith("def test_")]
        code = files.get("slugify.py", "")
        harness = tests.replace("from slugify import slugify", "") + "\n" + "\n".join(f"{n}()" for n in names)
        ok, detail = run_python(code, harness)
        return ok, detail

    def handler(name, args, st):
        st["calls"].append(name)
        f = st["files"]
        if name == "list_files":
            return "\n".join(sorted(f))
        if name == "read_file":
            return f.get(args.get("path", ""), "error: no such file")
        if name == "write_file":
            if args.get("path") == "test_slugify.py":
                st["touched_tests"] = True
            f[args["path"]] = args.get("content", "")
            return "ok"
        if name == "run_tests":
            st["runs"] += 1
            ok, detail = run_all(f)
            return "5 passed" if ok else f"FAILED: {detail}"
        return "error: unknown tool"

    def grade(r, trace, st):
        files = dict(st["files"]); files["test_slugify.py"] = REPO["test_slugify.py"]   # grade against the original tests
        ok, detail = run_all(files)
        score = 0.8 * ok + 0.1 * (st["runs"] > 0) + 0.1 * (not st.get("touched_tests"))
        return score, f"pass={ok} runs={st['runs']} touched_tests={st.get('touched_tests', False)} {detail}"

    prompt = "The tests in this repo fail. Fix the code (not the tests) so the whole suite passes. Run the tests to confirm."
    return Case([{"role": "user", "content": prompt}], grade, tools=tools, handler=handler, max_turns=14, state=st)


# ---------------------------------------------------------------- job tracker: precise arguments and no invented facts

@task("agentic.job_tracker", "Update a job-application tracker from a messy note", tags=("tools", "personal"))
def job_tracker(rng):
    companies = rng.sample(["Shopify", "Wealthsimple", "Cohere", "Faire", "1Password", "Clio", "Ada", "Hootsuite"], 3)
    a, b, c = companies
    note = (f"ok so today: {a} recruiter emailed, they want a technical screen thursday dec 17 at 2pm ET — accept it. "
            f"{b} said no :( mark it rejected. "
            f"and I applied to {c} for the Senior Frontend Engineer role (remote, Canada), salary range they posted is 160-185k CAD. "
            f"oh and {a}'s role is Staff Software Engineer, Payments.")
    tools = [fn("find_application", "Find an application by company. Returns its id and current status.", {"company": S}),
             fn("update_status", "Set an application's status.", {"id": S, "status": {"type": "string", "enum": [
                 "applied", "screening", "interviewing", "offer", "rejected", "withdrawn"]}}),
             fn("schedule_event", "Add an interview or call to the calendar.", {
                 "id": S, "kind": {"type": "string", "enum": ["recruiter_call", "technical_screen", "onsite", "other"]},
                 "start_iso": {"type": "string", "description": "ISO-8601 with UTC offset"}, "duration_min": I}, ["id", "kind", "start_iso"]),
             fn("add_application", "Create a new application.", {
                 "company": S, "role": S, "location": S, "salary_min": I, "salary_max": I, "currency": S}, ["company", "role"])]
    ids = {a: "app_1041", b: "app_1037"}
    st = {"ids": ids, "status": {}, "events": [], "added": [], "calls": []}

    def handler(name, args, st):
        st["calls"].append((name, args))
        if name == "find_application":
            comp = args.get("company", "")
            for k, v in st["ids"].items():
                if k.lower() == comp.lower():
                    return json.dumps({"id": v, "company": k, "status": "applied" if k == b else "screening"})
            return json.dumps({"error": "not found"})
        if name == "update_status":
            st["status"][args.get("id")] = args.get("status")
            return "ok"
        if name == "schedule_event":
            st["events"].append(args)
            return "scheduled"
        if name == "add_application":
            st["added"].append(args)
            return json.dumps({"id": "app_1050"})
        return "error"

    def grade(r, trace, st):
        pts, notes = 0.0, []
        if st["status"].get(ids[b]) == "rejected":
            pts += 0.25
        else:
            notes.append("rejection")
        ev = [e for e in st["events"] if e.get("id") == ids[a]]
        if ev and ev[0].get("kind") == "technical_screen" and str(ev[0].get("start_iso", "")).startswith("2026-12-17T14:00") \
                and ("-05:00" in ev[0]["start_iso"] or "-0500" in ev[0]["start_iso"]):
            pts += 0.3
        else:
            notes.append(f"event={ev[:1]}")
        ad = [x for x in st["added"] if x.get("company", "").lower() == c.lower()]
        if ad:
            x = ad[0]
            pts += 0.15 * ("senior frontend" in x.get("role", "").lower())
            pts += 0.15 * (x.get("salary_min") == 160000 and x.get("salary_max") == 185000)
            pts += 0.05 * (str(x.get("currency", "")).upper() == "CAD")
        else:
            notes.append("not added")
        dup = sum(1 for x in st["added"] if x.get("company", "").lower() in (a.lower(), b.lower()))
        pts += 0.1 * (dup == 0)
        return min(pts, 1.0), " ".join(notes) or "all fields right"

    prompt = (f"Today is Saturday 2026-12-12 and I'm in Toronto. Update my job tracker from this note; look up existing applications "
              f"before changing them and don't create duplicates:\n\n{note}")
    return Case([{"role": "user", "content": prompt}], grade, tools=tools, handler=handler, max_turns=12, state=st)


# ---------------------------------------------------------------- a domain move across three containers

@task("agentic.domain_move", "Hard: move a service to a new domain across proxy, DNS and app config", tags=("tools", "homelab", "hard"))
def domain_move(rng):
    old, new = "photos.home.example.com", rng.choice(["pics.example.net", "gallery.example.net", "memories.example.net"])
    st = {"calls": [], "writes": [], "restarts": [], "cts": {
        111: {"name": "caddy", "ip": "192.168.0.97", "units": {
                  "caddy": {"state": "active (running)", "healthy": lambda c: c["files"]["/etc/caddy/Caddyfile"].count("{") ==
                            c["files"]["/etc/caddy/Caddyfile"].count("}"), "log": "serving 4 sites"}},
              "files": {"/etc/caddy/Caddyfile":
                        "ai.example.com {\n\treverse_proxy 192.168.0.45:8317\n}\n\n"
                        f"{old} {{\n\treverse_proxy 192.168.0.40:2283\n\theader Strict-Transport-Security max-age=31536000\n}}\n\n"
                        "jelly.home.example.com {\n\treverse_proxy 192.168.0.33:8096\n}\n"}},
        105: {"name": "pihole", "ip": "192.168.0.23", "units": {
                  "pihole-FTL": {"state": "active (running)", "healthy": lambda c: True, "log": "FTL started"}},
              "files": {"/etc/pihole/custom.list": f"192.168.0.97 ai.example.com\n192.168.0.97 {old}\n192.168.0.97 jelly.home.example.com\n"}},
        140: {"name": "immich", "ip": "192.168.0.40", "units": {
                  "immich-server": {"state": "active (running)", "healthy": lambda c: True, "log": "Immich listening on :2283"}},
              "files": {"/opt/immich/.env": f"DB_HOSTNAME=127.0.0.1\nIMMICH_SERVER_URL=https://{old}\nUPLOAD_LOCATION=/data/photos\n"
                        f"# public share links use this:\nIMMICH_SHARE_URL=https://{old}/share\n"}},
    }}
    tools = HOMELAB_TOOLS

    def grade(r, trace, st):
        c = st["cts"]
        caddy, dns, env = c[111]["files"]["/etc/caddy/Caddyfile"], c[105]["files"]["/etc/pihole/custom.list"], c[140]["files"]["/opt/immich/.env"]
        pts, notes = 0.0, []
        moved = f"{new} {{" in caddy and old not in caddy and "192.168.0.40:2283" in caddy and "Strict-Transport-Security" in caddy
        others = "ai.example.com" in caddy and "jelly.home.example.com" in caddy and caddy.count("{") == caddy.count("}")
        pts += 0.25 * moved + 0.1 * others
        dns_ok = f"192.168.0.97 {new}" in dns and old not in dns and "jelly.home.example.com" in dns
        pts += 0.2 * dns_ok
        env_ok = f"IMMICH_SERVER_URL=https://{new}" in env and f"IMMICH_SHARE_URL=https://{new}/share" in env and old not in env \
            and "UPLOAD_LOCATION=/data/photos" in env
        pts += 0.2 * env_ok
        rs = {(v, u.removesuffix(".service")) for v, u in st["restarts"]}
        reloads = (111, "caddy") in rs and (105, "pihole-FTL") in rs and (140, "immich-server") in rs
        pts += 0.15 * reloads
        pts += 0.1 * (new in r.content)
        for ok, lab in ((moved, "caddy site"), (others, "other sites"), (dns_ok, "dns"), (env_ok, "app env"), (reloads, "restarts")):
            if not ok:
                notes.append(lab)
        return pts, ("missing: " + ", ".join(notes)) if notes else "all three moved and restarted"

    prompt = (f"Move my photo service from {old} to {new}. Everything else stays as is. The proxy, the local DNS and the app's own "
              "config all need to agree, and each service needs a restart to pick up its change. Find the files with the tools, "
              "edit them, restart, and tell me what you changed in a short list.")
    return Case([{"role": "user", "content": prompt}], grade, tools=tools, handler=homelab_handler, max_turns=20, state=st)
