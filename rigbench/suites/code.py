"""Write or fix Python and pass hidden tests. Tasks lean on the work this rig does: configs, logs, schedules, retries."""
from __future__ import annotations

from ..grading import code_block, run_python
from ..registry import Case, task

ASK = ("\n\nReply with one ```python code block containing the complete implementation (standard library only, "
       "no example usage, no input()).")


def tested(tests: str):
    def grade(r, trace, st):
        code = code_block(r.content)
        if not code:
            return 0.0, "no code block"
        ok, detail = run_python(code, tests)
        return (1.0 if ok else 0.0), detail
    return grade


def simple(prompt: str, tests: str, max_tokens: int = 16000):
    return Case([{"role": "user", "content": prompt + ASK}], tested(tests), max_tokens=max_tokens)


@task("code.cron_next", "Next run time of a cron expression")
def cron_next(rng):
    return simple(
        "Write `next_run(expr: str, after: datetime.datetime) -> datetime.datetime` for 5-field cron expressions "
        "(minute hour day-of-month month day-of-week). Support `*`, numbers, lists `a,b`, ranges `a-b`, and steps `*/n` and `a-b/n`. "
        "Day-of-week uses 0-6 with 0 = Sunday. If both day-of-month and day-of-week are restricted (not `*`), a day matches when EITHER matches "
        "(standard cron). Return the first matching minute strictly after `after`, with seconds and microseconds set to 0.",
        """
import datetime as dt
D = dt.datetime
assert next_run("*/15 * * * *", D(2026,1,1,10,7)) == D(2026,1,1,10,15)
assert next_run("0 9 * * 1-5", D(2026,12,11,9,0)) == D(2026,12,14,9,0)   # Fri 09:00 -> Mon
assert next_run("30 2 1 * *", D(2026,1,31,23,59)) == D(2026,2,1,2,30)
assert next_run("0 0 29 2 *", D(2026,3,1)) == D(2028,2,29,0,0)
assert next_run("5,35 */6 * * *", D(2026,5,5,6,35,10)) == D(2026,5,5,12,5)
assert next_run("0 12 13 * 5", D(2026,12,12,13,0)) == D(2026,12,13,12,0)  # dom OR dow
assert next_run("10-20/5 8 * * 0", D(2026,12,13,8,15)) == D(2026,12,13,8,20)
""")


@task("code.retry_backoff", "Retry with exponential backoff and jitter, testable clock")
def retry_backoff(rng):
    return simple(
        "Write `retry(fn, *, attempts, base, cap, sleep, rand, retry_on=(Exception,))`. Call `fn()` up to `attempts` times. "
        "If it raises an exception that is an instance of `retry_on`, sleep and try again; any other exception propagates at once. "
        "Delay before retry n (n starts at 1) is `min(cap, base * 2**(n-1)) * rand()` (full jitter; `rand()` returns a float in [0,1)). "
        "Use the injected `sleep(seconds)`, never time.sleep. If every attempt fails, re-raise the LAST exception. Return fn's result on success.",
        """
calls=[]; sleeps=[]
def flaky():
    calls.append(1)
    if len(calls) < 3: raise TimeoutError("t")
    return "ok"
assert retry(flaky, attempts=5, base=1, cap=10, sleep=sleeps.append, rand=lambda: 0.5) == "ok"
assert sleeps == [0.5, 1.0], sleeps
s2=[]
def always():
    raise ConnectionError(len(s2))
try:
    retry(always, attempts=4, base=2, cap=5, sleep=s2.append, rand=lambda: 1.0); raise AssertionError("no raise")
except ConnectionError as e:
    assert str(e) == "3", e
assert s2 == [2, 4, 5], s2
s3=[]
def bad(): raise KeyError("x")
try:
    retry(bad, attempts=3, base=1, cap=1, sleep=s3.append, rand=lambda: 1, retry_on=(OSError,)); raise AssertionError
except KeyError: pass
assert s3 == []
""")


@task("code.parse_duration", "Parse human durations like 1h30m")
def parse_duration(rng):
    return simple(
        "Write `parse_duration(s: str) -> int` returning seconds. Accept combinations of `<int><unit>` with units "
        "w, d, h, m, s (e.g. `1h30m`, `2d`, `90s`, `1w2d3h4m5s`), optional spaces between parts, and a bare integer meaning seconds "
        "(only when the whole string is that integer; every part of a combination needs a unit). "
        "Units must appear at most once and in descending order (w,d,h,m,s). Raise ValueError for anything else, including empty strings, "
        "negative numbers, unknown units, repeated or out-of-order units.",
        """
assert parse_duration("1h30m") == 5400
assert parse_duration("90s") == 90
assert parse_duration("1w2d3h4m5s") == 604800+172800+10800+240+5
assert parse_duration("2d 4h") == 187200
assert parse_duration("45") == 45
for bad in ["", "h", "1x", "-5m", "1m1h", "1h1h", "1.5h", "1h 30"]:
    try: parse_duration(bad); raise AssertionError(bad)
    except ValueError: pass
""")


@task("code.merge_intervals", "Merge maintenance windows across time zones")
def merge_intervals(rng):
    return simple(
        "Write `merge_windows(windows: list[tuple[str, str]]) -> list[tuple[str, str]]`. Each window is a pair of ISO-8601 timestamps "
        "with UTC offsets (e.g. `2026-12-12T09:00:00-05:00`). Convert to UTC, merge windows that overlap or touch, sort by start, and return "
        "pairs formatted as `YYYY-MM-DDTHH:MM:SSZ`. Ignore windows whose end is not after their start.",
        """
r = merge_windows([("2026-12-12T09:00:00-05:00","2026-12-12T10:00:00-05:00"),
                   ("2026-12-12T15:30:00+00:00","2026-12-12T16:00:00+00:00"),
                   ("2026-12-12T20:30:00+05:30","2026-12-12T21:00:00+05:30"),
                   ("2026-12-12T18:00:00Z","2026-12-12T17:00:00Z")])
assert r == [("2026-12-12T14:00:00Z","2026-12-12T16:00:00Z")], r
assert merge_windows([]) == []
assert merge_windows([("2026-01-01T00:00:00Z","2026-01-01T01:00:00Z"),("2026-01-01T02:00:00Z","2026-01-01T03:00:00Z")]) == \
    [("2026-01-01T00:00:00Z","2026-01-01T01:00:00Z"),("2026-01-01T02:00:00Z","2026-01-01T03:00:00Z")]
""")


@task("code.fix_lru", "Find and fix the bug in a TTL + LRU cache")
def fix_lru(rng):
    buggy = '''import time
from collections import OrderedDict

class TTLCache:
    """LRU cache with a per-entry time-to-live. `clock` is injectable for tests."""
    def __init__(self, capacity, ttl, clock=time.monotonic):
        self.capacity, self.ttl, self.clock = capacity, ttl, clock
        self.data = OrderedDict()

    def get(self, key, default=None):
        item = self.data.get(key)
        if item is None:
            return default
        value, expires = item
        if self.clock() > expires:
            return default
        return value

    def put(self, key, value):
        self.data[key] = (value, self.clock() + self.ttl)
        if len(self.data) > self.capacity:
            self.data.popitem(last=True)

    def __len__(self):
        return len(self.data)
'''
    return simple(
        "This cache has bugs: reads don't refresh recency, eviction removes the wrong end, expired entries are never removed "
        "(an entry expires when clock() >= its expiry time), and `__len__` counts expired entries. Fix them all and keep the same API.\n\n"
        "```python\n" + buggy + "```",
        """
now=[0.0]; c=TTLCache(2, 10, clock=lambda: now[0])
c.put("a",1); c.put("b",2); assert c.get("a")==1
c.put("c",3)                       # b is least recently used
assert c.get("b") is None and c.get("a")==1 and c.get("c")==3
now[0]=10.0
assert c.get("a") is None and len(c)==0, len(c)
c.put("x",9); now[0]=19.999; assert c.get("x")==9; now[0]=20; assert c.get("x","gone")=="gone"
c.put("k",1); c.put("k",2); assert len(c)==1 and c.get("k")==2
""")


@task("code.log_rate", "Errors per service per minute from a journal export")
def log_rate(rng):
    return simple(
        "Write `error_bursts(lines: list[str], threshold: int) -> list[tuple[str, str, int]]`. Each line looks like "
        "`2026-12-12T08:21:15.123-05:00 host service[pid]: LEVEL message` where LEVEL is one of DEBUG, INFO, WARN, ERROR, FATAL; "
        "the `[pid]` part is optional. Malformed lines are skipped. Count ERROR and FATAL lines per (service, UTC minute). Return "
        "(service, 'YYYY-MM-DDTHH:MMZ', count) for every bucket with count >= threshold, sorted by minute then service.",
        """
L = ["2026-12-12T08:21:15.1-05:00 rig basalt[42]: ERROR cuda oom",
     "2026-12-12T13:21:59Z rig basalt: FATAL abort",
     "2026-12-12T13:22:00Z rig basalt[42]: ERROR again",
     "garbage line",
     "2026-12-12T08:21:30-05:00 rig caddy[7]: ERROR tls",
     "2026-12-12T08:21:31-05:00 rig caddy[7]: WARN slow",
     "2026-12-12T08:21:32-05:00 rig caddy[7]: ERROR tls"]
assert error_bursts(L, 2) == [("basalt","2026-12-12T13:21Z",2),("caddy","2026-12-12T13:21Z",2)], error_bursts(L,2)
assert error_bursts(L, 1)[-1] == ("basalt","2026-12-12T13:22Z",1)
assert error_bursts([], 1) == []
""")


@task("code.semver_pick", "Pick the newest release that satisfies a range")
def semver_pick(rng):
    return simple(
        "Write `best_match(versions: list[str], spec: str) -> str | None`. Versions are semver `MAJOR.MINOR.PATCH` with an optional "
        "`-prerelease` (dot-separated identifiers, compared per semver 2.0: numeric identifiers numerically, lower than alphanumeric; a "
        "shorter set of identifiers is lower when all preceding ones are equal; a prerelease is lower than the release). "
        "`spec` is a space-separated list of constraints that must all hold, each one of `>=X`, `>X`, `<=X`, `<X`, `=X`, `^X`, `~X` "
        "(npm meanings for ^ and ~ with X a full version; ^0.y.z means >=0.y.z <0.(y+1).0). Prerelease versions only match when a "
        "constraint names the same MAJOR.MINOR.PATCH with a prerelease. Return the highest match or None.",
        """
V = ["1.2.3","1.2.10","1.3.0-beta.2","1.3.0-beta.11","1.3.0","2.0.0-rc.1","2.0.0","0.4.1","0.4.9","0.5.0"]
assert best_match(V, "^1.2.3") == "1.3.0"
assert best_match(V, "~1.2.3") == "1.2.10"
assert best_match(V, ">=1.3.0-beta.2 <1.3.0") == "1.3.0-beta.11"
assert best_match(V, "^0.4.1") == "0.4.9"
assert best_match(V, ">1.3.0 <2.0.0") is None
assert best_match(V, "<2.0.0") == "1.3.0"
assert best_match(V, "=2.0.0-rc.1") == "2.0.0-rc.1"
""")


@task("code.mini_lisp", "Hard: a small Lisp with closures and proper tail calls", tags=("hard",))
def mini_lisp(rng):
    return simple(
        "Write `run(src: str)` that evaluates a program in a small Lisp and returns the value of its last expression. Syntax: "
        "integers (arbitrary size), symbols, `#t`/`#f`, lists in parentheses, `;` comments to end of line. Special forms: "
        "`(define name expr)`, `(define (f args...) body...)`, `(lambda (args...) body...)`, `(if c a b)`, `(let ((x e) ...) body...)`, "
        "`(begin e...)`, `(set! name expr)`, `(quote x)` and `'x`. Builtins: `+ - * <  = >` (variadic + and *, `-` with one arg negates), "
        "`quotient`, `remainder`, `list`, `car`, `cdr`, `cons`, `null?`. Only `#f` is false. Lists come back as Python lists, booleans "
        "as True/False. Closures capture their defining environment. Calls in tail position must not grow the Python stack: a "
        "tail-recursive loop of 200000 iterations must work. Errors (unbound symbol, wrong arity, calling a non-function) raise "
        "`LispError` (define that class).",
        """
assert run("(+ 1 2 (* 3 4))") == 15
assert run("(define (fact n) (if (< n 2) 1 (* n (fact (- n 1))))) (fact 25)") == 15511210043330985984000000
assert run("(define (loop i acc) (if (= i 0) acc (loop (- i 1) (+ acc 1)))) (loop 200000 0)") == 200000
assert run("(define (mk) (let ((n 0)) (lambda () (set! n (+ n 1)) n))) (define c (mk)) (c) (c) (c)") == 3
assert run("(define (map f xs) (if (null? xs) '() (cons (f (car xs)) (map f (cdr xs))))) (map (lambda (x) (* x x)) '(1 2 3))") == [1, 4, 9]
assert run("; comment\\n(let ((a 5) (b 7)) (begin (define z 1) (- a b z)))") == -3
assert run("(if '() 1 2)") == 1 and run("(if #f 1 2)") == 2 and run("(quote (a (b)))") == ["a", ["b"]]
assert run("(define (even? n) (if (= n 0) #t (odd? (- n 1)))) (define (odd? n) (if (= n 0) #f (even? (- n 1)))) (even? 100001)") is False
for bad in ["(undefined-thing 1)", "((lambda (x) x))", "(5 3)"]:
    try: run(bad); raise AssertionError(bad)
    except LispError: pass
""", max_tokens=32000)


PATCH_BASE = """import os


def load(path):
    with open(path) as f:
        return f.read()


def save(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def size(path):
    return os.path.getsize(path)
"""


@task("code.apply_patch", "Hard: apply a unified diff with offsets, like patch(1)", tags=("hard",))
def apply_patch(rng):
    return simple(
        "Write `apply_patch(original: str, diff: str) -> str` that applies a unified diff (one file, any number of hunks) to "
        "`original` and returns the new text. Hunk headers are `@@ -a,b +c,d @@` (counts default to 1 when omitted). Like GNU "
        "patch, if a hunk's context does not match at its stated line, search outward (both directions, nearest first) for a "
        "position where all its context and removed lines match exactly, and apply it there; later hunks keep the offset found. "
        "If a hunk matches nowhere, raise `PatchError` (define it). Handle `\\\\ No newline at end of file` markers, and keep the "
        "original's line endings otherwise.",
        """
B = '''""" + PATCH_BASE + """'''
D1 = '''--- a/f.py
+++ b/f.py
@@ -4,3 +4,4 @@
 def load(path):
-    with open(path) as f:
+    with open(path, encoding="utf-8") as f:
         return f.read()
+
@@ -15,2 +16,2 @@
 def size(path):
-    return os.path.getsize(path)
+    return os.stat(path).st_size
'''
out = apply_patch(B, D1)
assert 'encoding="utf-8"' in out and "st_size" in out and "getsize" not in out
# same patch, but the file gained three lines at the top: hunks must be found by offset
out2 = apply_patch("#!/usr/bin/env python3\\n# header\\n\\n" + B, D1)
assert out2 == "#!/usr/bin/env python3\\n# header\\n\\n" + out, out2
try:
    apply_patch(B.replace("def size", "def sz"), D1); raise AssertionError("should fail")
except PatchError: pass
D2 = '''--- a/x
+++ b/x
@@ -1,2 +1,2 @@
 a
-b
\\\\ No newline at end of file
+c
\\\\ No newline at end of file
'''
assert apply_patch("a\\nb", D2) == "a\\nc"
assert apply_patch("x\\r\\ny\\r\\n", "--- a\\n+++ b\\n@@ -1 +1 @@\\n-x\\n+z\\n") == "z\\r\\ny\\r\\n"
""", max_tokens=32000)
