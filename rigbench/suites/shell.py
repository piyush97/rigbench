"""Shell one-liners that are executed against fixture files; the output must match exactly."""
from __future__ import annotations

import json

from ..grading import code_block, run_shell
from ..registry import Case, task

ASK = ("\n\nReply with one ```bash code block holding a single command or pipeline that prints exactly the requested output "
       "and nothing else. Use only coreutils, grep, sed, awk, sort, uniq, cut, head, tail, wc, tr and jq. The files are in the "
       "current directory.")


def shell_case(prompt: str, files: dict, expected: str):
    def grade(r, trace, st):
        script = code_block(r.content, ("bash", "sh", "shell", ""))
        if not script:
            return 0.0, "no code block"
        rc, out, err = run_shell(script, files)
        ok = out.strip() == expected.strip()
        return (1.0 if ok else 0.0), f"rc={rc} got={out.strip()[:80]!r} want={expected.strip()[:80]!r} {err.strip()[:80]}"
    return Case([{"role": "user", "content": prompt + ASK}], grade)


@task("shell.top_ips", "Top client IPs from a Caddy access log")
def top_ips(rng):
    ips = [f"192.168.0.{rng.randint(2, 250)}" for _ in range(7)]
    rows, counts = [], {}
    for _ in range(140):
        ip = rng.choice(ips[:3] * 4 + ips)
        status = rng.choice([200, 200, 200, 304, 404, 502])
        rows.append(json.dumps({"ts": 1797085304 + len(rows), "request": {"remote_ip": ip, "uri": "/v1/chat"}, "status": status}))
        if status >= 400:
            counts[ip] = counts.get(ip, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    expected = "\n".join(f"{c} {ip}" for ip, c in top)
    return shell_case("`access.log` is a Caddy JSON access log, one object per line. Print the 3 client IPs "
                      "(`request.remote_ip`) with the most responses whose `status` is 400 or higher, as `COUNT IP` per line, "
                      "highest count first, ties broken by IP in ascending string order.",
                      {"access.log": "\n".join(rows) + "\n"}, expected)


@task("shell.disk_hogs", "Biggest datasets from a zfs list dump")
def disk_hogs(rng):
    names = ["vault/media-data", "vault/myshare", "vault/backups", "tank/vm-113-disk-0", "tank/vm-105-disk-0", "vault/photos", "tank/ct-104"]
    lines = ["NAME\tUSED\tAVAIL\tREFER\tMOUNTPOINT"]
    vals = {}
    for n in names:
        b = rng.randint(1, 9000) * 1024**3 + rng.randint(0, 1023) * 1024**2
        vals[n] = b
        lines.append(f"{n}\t{b}\t{rng.randint(1, 900) * 1024**3}\t{b // 2}\t/{n}")
    pool = rng.choice(["vault", "tank"])
    top = sorted(((v, n) for n, v in vals.items() if n.startswith(pool + "/")), reverse=True)[:2]
    expected = "\n".join(f"{n} {v // 1024**3}" for v, n in top)
    return shell_case(f"`zfs.tsv` is `zfs list -Hp`-style output with a header row (tab-separated, USED in bytes). Print the two "
                      f"largest datasets in pool `{pool}` by USED, as `NAME GIB` where GIB is USED divided by 1073741824 rounded DOWN "
                      "to an integer, largest first.", {"zfs.tsv": "\n".join(lines) + "\n"}, expected)


@task("shell.filenames", "Line counts for files whose names contain spaces")
def filenames(rng):
    files = {}
    for name in ["my report 2026.log", "quarterly notes.txt", "deploy.log", "todo list.txt"]:
        n = rng.randint(0, 40)
        body = "\n".join(f"line {i}: {' '.join(rng.choice(['disk', 'proxy', 'cache', 'gpu', 'ok']) for _ in range(4))}" for i in range(n))
        files[name] = body + "\n" if body else ""
    expected = "\n".join(f"{body.count(chr(10))} {name}" for name, body in sorted(files.items()))
    return shell_case("Several files are here, and some names contain spaces. Print one line per file, `COUNT NAME`: how many lines "
                      "the file holds and its exact full name, sorted by name (LC_ALL=C byte order). No totals, no header, no blank "
                      "lines.", files, expected)


@task("shell.jsonl_join", "Event counts joined with the latest user per type")
def jsonl_join(rng):
    names = ["Ada", "Alan", "Barbara", "Grace", "Linus", "Margaret"]
    types = ["click", "error", "purchase", "signup"]
    users = [{"id": i + 1, "name": n} for i, n in enumerate(names)]
    events = [{"id": users[0]["id"], "type": t} for t in types]                 # every type shows up
    events += [{"id": rng.choice(users)["id"], "type": rng.choice(types)} for _ in range(rng.randint(24, 48))]
    for i, ev in enumerate(events):
        ev["ts"] = 1797000000 + i                                              # unique, and not in file order
    rng.shuffle(events)
    latest = {}
    for t in types:
        evs = [e for e in events if e["type"] == t]
        who = max(evs, key=lambda e: e["ts"])["id"]
        latest[t] = (len(evs), next(u["name"] for u in users if u["id"] == who))
    expected = "\n".join(f"{t} {latest[t][0]} {latest[t][1]}" for t in sorted(latest))
    files = {"events.jsonl": "".join(json.dumps(e) + "\n" for e in events),
             "users.jsonl": "".join(json.dumps(u) + "\n" for u in users)}
    return shell_case("`events.jsonl` holds one object per line with id, ts and type; `users.jsonl` maps an id to a name. Print one "
                      "line per event type, `TYPE COUNT NAME`: how many events that type has, and the name of the user behind the event "
                      "with the highest ts for that type. One line per type, sorted by type.", files, expected)


@task("shell.env_diff", "Keys that changed between two .env files")
def env_diff(rng):
    keys = ["PORT", "BASE_URL", "MODEL", "MAX_TOKENS", "LOG_LEVEL", "CACHE_DIR", "TIMEOUT", "RETRIES"]
    a, b = {}, {}
    for k in keys:
        a[k] = str(rng.randint(1, 99))
        r = rng.random()
        if r < 0.35:
            b[k] = str(int(a[k]) + 1)
        elif r < 0.5:
            pass
        else:
            b[k] = a[k]
    b["NEW_FLAG"] = "1"
    fa = "# old\n" + "\n".join(f"{k}={v}" for k, v in a.items()) + "\n\n"
    fb = "\n".join(f"{k}={v}" for k, v in reversed(list(b.items()))) + "\n# comment=1\n"
    changed = sorted([k for k in a if k in b and a[k] != b[k]])
    removed = sorted([k for k in a if k not in b])
    added = sorted([k for k in b if k not in a])
    expected = "\n".join([f"~ {k}" for k in changed] + [f"- {k}" for k in removed] + [f"+ {k}" for k in added])
    return shell_case("`old.env` and `new.env` hold KEY=VALUE lines (ignore blank lines and lines starting with #). Print one line per "
                      "difference: `~ KEY` for keys whose value changed, then `- KEY` for keys only in old.env, then `+ KEY` for keys "
                      "only in new.env; each group sorted by key.", {"old.env": fa, "new.env": fb}, expected)
