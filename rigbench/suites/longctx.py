"""Long-context recall and tracing: planted facts in synthetic logs, and a call chain across a codebase dump."""
from __future__ import annotations

import re

from ..grading import final_answer
from ..registry import Case, task

SERVICES = ["caddy", "pihole-FTL", "jellyfin", "cliproxyapi", "basalt", "wg-quick@w0", "smbd", "postgres", "t3", "omniroute"]
MSGS = ["request served in {n}ms", "cache hit ratio {n}%", "heartbeat ok", "reloaded config", "client connected from 192.168.0.{n}",
        "gc pause {n}ms", "rotated log segment {n}", "upstream healthy", "queue depth {n}", "certificate valid for {n} days"]


def haystack(rng, n_lines, needles: dict[int, str]):
    out = []
    t = 1797000000
    for i in range(n_lines):
        t += rng.randint(1, 9)
        if i in needles:
            out.append(needles[i].format(ts=t))
            continue
        svc = rng.choice(SERVICES)
        out.append(f"{t} {svc}[{rng.randint(100, 9999)}]: " + rng.choice(MSGS).format(n=rng.randint(1, 250)))
    return "\n".join(out)


def tail_hits(content: str, want: list[str]) -> int:
    # Recall is what these tasks measure: each planted value must appear in the reply's final answer line,
    # or, if the model added a note after it, in the last three lines.
    tail = "\n".join(content.strip().splitlines()[-3:])
    return sum(1 for w in want if re.search(r"(?<![\d.])" + re.escape(w) + r"(?![\d])", tail))


def make(rng, n_lines):
    code = f"{rng.randint(100000, 999999)}"
    port = rng.choice([8444, 8817, 9443, 18787])
    ip = f"192.168.0.{rng.randint(150, 249)}"
    pos = sorted(rng.sample(range(n_lines // 10, n_lines - 10), 3))
    needles = {
        pos[0]: "{ts} vault[77]: ROTATION token for the backup job is " + code,
        pos[1]: "{ts} caddy[812]: admin moved: new listener for the dashboard is :" + str(port),
        pos[2]: "{ts} pihole-FTL[55]: static lease added " + ip + " for host varnikas-macbook",
    }
    logs = haystack(rng, n_lines, needles)
    q = ("Here is a log dump from my homelab:\n\n<logs>\n" + logs + "\n</logs>\n\n"
         "Answer three things from the logs: the backup job's rotation token, the dashboard's new port, and the IP leased to "
         "varnikas-macbook. Put only `TOKEN,PORT,IP` on the last line.")

    def grade(r, trace, st):
        want = [code, str(port), ip]
        hits = tail_hits(r.content, want)
        return hits / 3, f"found {hits}/3 of {want} in: {final_answer(r.content)[:60]!r}"
    return Case([{"role": "user", "content": q}], grade, max_tokens=16000, timeout=3600)


def make_state(rng, n_lines=2000):
    """Superseding facts: each answer value was stated 3-4 times with different values; only the last is current."""
    codes = [str(c) for c in rng.sample(range(100000, 1000000), 4)]   # token: 3 supersessions
    ports = [str(p) for p in rng.sample([8443, 8444, 8817, 9443, 18787, 19553], 3)]  # port: 2 supersessions
    near = rng.sample(["varnikas-ipad", "varnikas-macbook-pro"], 2)    # near-miss hosts for the lease trap
    moves = [("varnikas-macbook", near[0]), (near[0], near[1]), (near[1], "varnikas-macbook")]
    ips = [f"192.168.0.{x}" for x in rng.sample(range(150, 250), 3)]
    lasts = rng.sample(range(2 * n_lines // 3, n_lines - 10), 3)       # finals land in the last third
    early = rng.sample(range(10, 2 * n_lines // 3), 7)                 # superseded values go earlier
    pos = sorted(early[:3] + lasts[:1])
    ppos = sorted(early[3:5] + lasts[1:2])
    lpos = sorted(early[5:] + lasts[2:3])
    needles = {}
    for i in range(4):
        needles[pos[i]] = ("{ts} vault[77]: ROTATION token for the backup job is " + codes[i]
                           + (f" (replaces {codes[i - 1]})" if i else " (replaces old token)"))
    for i in range(3):
        needles[ppos[i]] = ("{ts} caddy[812]: admin moved: new listener for the dashboard is :" + ports[i]
                            + (f" (replaces :{ports[i - 1]})" if i else ""))
    for i in range(3):
        a, b = moves[i]
        needles[lpos[i]] = f"{{ts}} pihole-FTL[55]: static lease moved: {ips[i]} reassigned from {a} to {b}"
    logs = haystack(rng, n_lines, needles)
    q = ("Here is a log dump from my homelab:\n\n<logs>\n" + logs + "\n</logs>\n\n"
         "Answer three things from the logs: the FINAL active backup rotation token, the FINAL dashboard listener port, "
         "and the IP currently leased to varnikas-macbook. Put only `TOKEN,PORT,IP` on the last line.")

    def grade(r, trace, st):
        # Three independent checks: a model that reports a superseded value fails the check it belongs to.
        hits = tail_hits(r.content, [codes[-1], ports[-1], ips[-1]])
        return hits / 3, f"found {hits}/3 finals in: {final_answer(r.content)[:60]!r}"
    return Case([{"role": "user", "content": q}], grade, max_tokens=16000, timeout=3600)


# --- codebase trace: a signature change in one module breaks three callers scattered through the dump ---

DIRS = ["src/app", "src/core", "src/db", "src/jobs", "src/net", "src/reports", "src/users", "src/util"]
STEMS = ["api", "auth", "cache", "clock", "config", "db", "digest", "events", "geo", "health", "index", "jobs",
         "ledger", "mail", "metrics", "notify", "parse", "queue", "routes", "sync", "tags", "tokens", "units", "watch"]


def py_filler(rng, path, n, prefix=()):
    """A plausible small module of ~n lines; the prefix (if any) is kept verbatim at the top."""
    mod = path.rsplit("/", 1)[-1][:-3]
    head = list(prefix) if prefix else [f'"""{mod} module."""', "import json", ""]
    out = list(head)
    while len(out) < n:
        i, pick = rng.randrange(1, 99), rng.randrange(5)
        if pick == 0:
            out += [f"MAX_{mod.upper()}_{i} = {rng.randint(10, 999)}", ""]
        elif pick == 1:
            out += [f"def {mod}_load_{i}(key: str) -> dict:", '    """Load a cached record."""',
                    "    return json.loads(key) if key else {}", ""]
        elif pick == 2:
            out += [f"class {mod.capitalize()}{i}Entry:", "    def __init__(self, n: int):",
                    "        self.n = n", "", "    def value(self) -> int:", "        return self.n * 2", ""]
        elif pick == 3:
            out += [f"def {mod}_check_{i}(rows: list) -> int:", "    return sum(1 for r in rows if r)", ""]
        else:
            out += [f"{mod.upper()}_{i}_STATE = {rng.choice(['ok', 'pending', 'stale'])}", ""]
    return out[:n]


def make_trace(rng):
    n = rng.randint(25, 30)
    per = rng.randint(max(40, 1200 // n), min(55, 1500 // n))
    paths = []
    while len(paths) < n:
        p = f"{rng.choice(DIRS)}/{rng.choice(STEMS)}.py"
        if p not in paths:
            paths.append(p)
    # where the planted files sit in the dump: the def near the middle, callers near start/middle/end, red herrings mid
    at = {1: "call", n // 2: "def", min(n - 3, n // 2 + 2): "call", n - 2: "call", n // 3: "red", 2 * n // 3: "red"}
    files, expected = {}, set()
    for i, p in enumerate(paths):
        kind = at.get(i)
        if kind == "call":
            files[p] = caller(rng, p, per)
            expected.add(p)
        elif kind == "def":
            files[p] = def_file(rng, p, per)
        elif kind == "red":
            files[p] = red_file(rng, p, n // 3)
        elif kind is None:
            files[p] = py_filler(rng, p, per)
    dump = "\n\n".join(f"===== {p} =====\n" + "\n".join(files[p]) for p in paths)
    q = ("Below is a dump of a small Python project; files are separated by `===== path =====` headers.\n\n"
         "Yesterday `src/users/service.py` changed `fetch_user(uid)` to `fetch_user(uid, include_deleted)`, and "
         "`include_deleted` is now required, so one-argument calls raise TypeError. List every file in this dump "
         "that must change so the project keeps working. One path per line, path only, nothing else.\n\n"
         "<codebase>\n" + dump + "\n</codebase>")

    def grade(r, trace, st):
        got = {m for line in r.content.splitlines() for m in re.findall(r"[\w./-]+\.py", line)}
        hits, wrong = len(got & expected), len(got - expected)
        return max(0.0, hits / 3 - wrong / 3), f"want {sorted(expected)} got {sorted(got)}"
    return Case([{"role": "user", "content": q}], grade, max_tokens=16000, timeout=3600)


def caller(rng, path, n):
    mod = path.rsplit("/", 1)[-1][:-3]
    body = rng.choice([
        f"def {mod}_summary(uid: int) -> dict:\n    user = fetch_user(uid)",
        f"def {mod}_render(row: dict) -> str:\n    user = fetch_user(row['uid'])",
        f"def {mod}_count(uid: int) -> int:\n    return len(fetch_user(uid))",
    ])
    return py_filler(rng, path, n, [f'"""{mod} module."""', "import json", "",
                                    "from src.users.service import fetch_user", "", body, ""])


def def_file(rng, path, n):
    return py_filler(rng, path, n, ['"""User service."""', "import json", "", "from src.db.pool import rows", "",
                                    "# 2026-12-10 audit change: include_deleted is now required.",
                                    "def fetch_user(uid: int, include_deleted: bool) -> dict:",
                                    '    """Return the user row; deleted rows need include_deleted=True."""',
                                    "    row = rows().get(uid)",
                                    "    if row is None or (row.get('deleted') and not include_deleted):",
                                    "        raise KeyError(uid)", "    return row", ""])


def red_file(rng, path, n):
    """Looks related (mentions fetch_user) but is not a caller: one re-exports it, one only mentions it in a comment."""
    mod = path.rsplit("/", 1)[-1][:-3]
    head = [f'"""{mod} module."""', "import json", "",
            "from src.users.service import fetch_user  # re-exported for old imports; never called here", "",
            f"def {mod}_lookup(name: str) -> str | None:", '    """Uppercase a name; no user rows involved."""',
            "    return name.upper()", ""]
    return py_filler(rng, path, n, head)


@task("longctx.logs_16k", "Three needles in ~16K tokens of logs", tags=("context",))
def logs_16k(rng):
    return make(rng, 900)


@task("longctx.logs_64k", "Three needles in ~64K tokens of logs", tags=("context",))
def logs_64k(rng):
    return make(rng, 3600)


@task("longctx.logs_160k", "Three needles in ~160K tokens of logs", tags=("context", "slow"))
def logs_160k(rng):
    return make(rng, 9000)


@task("longctx.logs_300k", "Three needles in ~300K tokens of logs", tags=("context", "slow"))
def logs_300k(rng):
    return make(rng, 17000)


@task("longctx.state_track", "Superseding facts in ~2000 lines of logs", tags=("context",))
def state_track(rng):
    return make_state(rng, 2000)


@task("longctx.codebase_trace", "Which files a signature change breaks, in a codebase dump", tags=("context", "slow"))
def codebase_trace(rng):
    return make_trace(rng)