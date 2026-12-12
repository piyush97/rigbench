"""Long-context recall over synthetic homelab logs: find the planted facts and reason across them."""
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
        # Recall is what this measures: each planted value must appear in the reply's final answer line,
        # or, if the model added a note after it, in the last three lines.
        tail = "\n".join(r.content.strip().splitlines()[-3:])
        want = [code, str(port), ip]
        hits = sum(1 for w in want if re.search(r"(?<![\d.])" + re.escape(w) + r"(?![\d])", tail))
        return hits / 3, f"found {hits}/3 of {want} in: {final_answer(r.content)[:60]!r}"
    return Case([{"role": "user", "content": q}], grade, max_tokens=16000, timeout=3600)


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
