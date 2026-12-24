"""Reasoning with exact answers. Every case is generated from the seed and solved in code, so no model has seen it."""
from __future__ import annotations

import ipaddress
import itertools
import math

from ..grading import final_answer, numbers_in
from ..registry import Case, task

LAST = "\n\nThink it through, then put only the final answer on the last line."


def exact(expected: str, numeric: bool = False):
    def grade(r, trace, st):
        got = final_answer(r.content)
        if numeric:
            nums = numbers_in(got)
            ok = bool(nums) and math.isclose(float(nums[-1]), float(expected), rel_tol=1e-6, abs_tol=1e-6)
        else:
            ok = got.lower().replace(" ", "") == expected.lower().replace(" ", "")
        return (1.0 if ok else 0.0), f"expected {expected!r}, got {got[:60]!r}"
    return grade


def exact_case(q, expected, numeric=False, max_tokens=16000):
    """A user-only exact-answer case carrying its gold answer for exporters."""
    return Case([{"role": "user", "content": q}], exact(expected, numeric=numeric), max_tokens=max_tokens, gold=str(expected))


@task("reasoning.timetable", "Multi-leg trip arrival time")
def timetable(rng):
    h, m = rng.randint(5, 11), rng.choice(range(0, 60, 5))
    t = h * 60 + m
    parts = [f"A bus leaves Toronto at {h:02d}:{m:02d}."]
    legs = rng.randint(3, 4)
    for i in range(legs):
        while True:
            speed = rng.choice([40, 48, 60, 72, 80, 90])
            mins = rng.choice([20, 25, 30, 40, 45, 50, 75, 90, 100])
            if speed * mins % 60 == 0:
                break
        km = speed * mins // 60
        t += mins
        wait = rng.choice([0, 10, 15, 20, 35]) if i < legs - 1 else 0
        parts.append(f"Leg {i + 1}: {km} km at {speed} km/h" + (f", then a {wait} minute stop." if wait else "."))
        t += wait
    t %= 24 * 60
    ans = f"{t // 60:02d}:{t % 60:02d}"
    q = " ".join(parts) + " What time does it reach its final stop? Answer as HH:MM (24-hour)." + LAST
    return exact_case(q, ans)


def _knights(rng, n_people):
    names = rng.sample(["Asha", "Ben", "Chen", "Dev", "Esha", "Farid", "Gita", "Hari", "Isha"], n_people)
    while True:
        stmts = []
        for i, n in enumerate(names):
            kind = rng.choice(["is", "isnt", "same", "diff", "count"])
            j, k = rng.sample([x for x in range(n_people) if x != i], 2)
            stmts.append((i, kind, j, k, rng.randint(1, n_people - 1)))

        def holds(world, s):
            i, kind, j, k, c = s
            return {"is": world[j], "isnt": not world[j], "same": world[j] == world[k],
                    "diff": world[j] != world[k], "count": sum(world) == c}[kind]
        sols = [w for w in itertools.product([True, False], repeat=n_people) if all(holds(w, s) == w[s[0]] for s in stmts)]
        if len(sols) == 1:
            break
    text = {"is": "{j} is a knight.", "isnt": "{j} is a knave.", "same": "{j} and {k} are the same kind.",
            "diff": "{j} and {k} are different kinds.", "count": "Exactly {c} of us " + str(n_people) + " are knights."}
    lines = [f"{names[i]} says: \"" + text[kind].format(j=names[j], k=names[k], c=c) + "\"" for i, kind, j, k, c in stmts]
    knights_ = sorted(n for n, w in zip(names, sols[0]) if w)
    q = ("On an island, knights always tell the truth and knaves always lie. " + " ".join(lines) +
         " Who are the knights? List the names in alphabetical order separated by commas (write NONE if there are none)." + LAST)
    return exact_case(q, ", ".join(knights_) or "NONE")


@task("reasoning.knights", "Knights and knaves with a unique solution (4 people)")
def knights(rng):
    return _knights(rng, 4)


@task("reasoning.knights_hard", "Knights and knaves with a unique solution (7 people)")
def knights_hard(rng):
    return _knights(rng, 7)


@task("reasoning.critical_path", "Earliest finish of a dependent build pipeline")
def critical_path(rng):
    jobs = list("ABCDEFG")[: rng.randint(6, 7)]
    dur = {j: rng.randint(2, 15) for j in jobs}
    deps = {j: sorted(rng.sample(jobs[:i], rng.randint(0, min(2, i)))) for i, j in enumerate(jobs)}
    fin = {}
    for j in jobs:
        fin[j] = dur[j] + max((fin[d] for d in deps[j]), default=0)
    lines = [f"- {j}: {dur[j]} min" + (f", needs {' and '.join(deps[j])}" if deps[j] else "") for j in jobs]
    q = ("CI jobs run in parallel as soon as their dependencies finish (unlimited runners):\n" + "\n".join(lines) +
         "\nHow many minutes until every job has finished? Answer with a number." + LAST)
    return exact_case(q, str(max(fin.values())), numeric=True)


@task("reasoning.subnet", "Subnet math for a homelab VLAN")
def subnet(rng):
    prefix = rng.choice([22, 23, 25, 26, 27, 28])
    base = ipaddress.ip_network(f"10.{rng.randint(0, 255)}.{rng.randint(0, 255)}.0/{prefix}", strict=False)
    hosts = list(base.hosts())
    probe = ipaddress.ip_address(int(base.broadcast_address) + rng.choice([-1, 1, 5]))
    inside = "yes" if probe in base else "no"
    ans = f"{base.num_addresses - 2},{base.broadcast_address},{inside}"
    q = (f"A homelab VLAN uses the network containing {hosts[len(hosts) // 3]}/{prefix}. "
         f"Give: the number of usable host addresses, the broadcast address, and whether {probe} is inside the network (yes/no). "
         "Answer as three comma-separated values, e.g. 254,10.0.0.255,yes." + LAST)
    return exact_case(q, ans)


@task("reasoning.power_cost", "Monthly electricity cost of a GPU server")
def power_cost(rng):
    idle, load = rng.choice([45, 60, 75, 90]), rng.choice([250, 300, 350, 420])
    hours = rng.choice([3, 4, 6, 8, 10])
    price = rng.choice([0.098, 0.112, 0.131, 0.158])
    days = 30
    kwh = (load * hours + idle * (24 - hours)) * days / 1000
    ans = round(kwh * price, 2)
    q = (f"A home AI server draws {load} W for {hours} hours a day under load and {idle} W the rest of the day. "
         f"Electricity costs ${price} per kWh. What does it cost to run for {days} days, in dollars rounded to cents?" + LAST)
    return exact_case(q, f"{ans:.2f}", numeric=True)


@task("reasoning.grid_paths", "Lattice paths around a blocked cell")
def grid_paths(rng):
    w, h = rng.randint(5, 8), rng.randint(4, 7)
    bx, by = rng.randint(1, w - 1), rng.randint(1, h - 1)
    ways = [[0] * (w + 1) for _ in range(h + 1)]
    for y in range(h + 1):
        for x in range(w + 1):
            if (x, y) == (bx, by):
                ways[y][x] = 0
            elif x == 0 and y == 0:
                ways[y][x] = 1
            else:
                ways[y][x] = (ways[y][x - 1] if x else 0) + (ways[y - 1][x] if y else 0)
    q = (f"A robot walks on a grid from (0,0) to ({w},{h}), moving only +1 in x or +1 in y each step. "
         f"The point ({bx},{by}) is blocked. How many different paths are there?" + LAST)
    return exact_case(q, str(ways[h][w]), numeric=True)


@task("reasoning.digit_count", "Counting integers with two properties")
def digit_count(rng):
    n = rng.choice([500, 800, 1000, 1500])
    k = rng.choice([3, 4, 7])
    d = rng.choice([2, 5, 6])
    cnt = sum(1 for x in range(1, n + 1) if sum(map(int, str(x))) % k == 0 and x % d != 0)
    q = (f"How many integers from 1 to {n} inclusive have a digit sum divisible by {k} but are not divisible by {d}?" + LAST)
    return exact_case(q, str(cnt), numeric=True)


@task("reasoning.vram_budget", "Will the model fit? KV cache and weights arithmetic")
def vram_budget(rng):
    layers = rng.choice([10, 12, 16])
    kv_heads, head_dim = rng.choice([2, 4, 8]), rng.choice([128, 256])
    bytes_per = rng.choice([1, 2])
    ctx = rng.choice([32768, 65536, 131072, 262144])
    weights_gib = rng.choice([9.5, 11.25, 12.75, 13.5])
    vram = 16
    kv_gib = 2 * layers * kv_heads * head_dim * bytes_per * ctx / 2**30
    free = round(vram - weights_gib - kv_gib, 2)
    q = (f"A GPU has {vram} GiB of VRAM. The model's resident weights take {weights_gib} GiB. Only {layers} attention layers keep a KV cache; "
         f"each stores K and V with {kv_heads} KV heads of dimension {head_dim} at {bytes_per} byte(s) per value. "
         f"With a {ctx}-token context, how many GiB of VRAM are left (negative if it does not fit)? Round to 2 decimals." + LAST)
    return exact_case(q, f"{free:.2f}", numeric=True)


@task("reasoning.prime_poly", "Hard: count composite values of a prime-rich quadratic", tags=("hard",))
def prime_poly(rng):
    c = rng.choice([17, 41])
    n = rng.choice([300, 400, 500, 600])

    def composite(v):
        return any(v % p == 0 for p in range(2, int(v ** 0.5) + 1))
    cnt = sum(1 for k in range(1, n + 1) if composite(k * k + k + c))
    q = (f"For how many integers k with 1 <= k <= {n} is k^2 + k + {c} NOT a prime number? You can't run code; reason it out "
         "carefully (think about which primes can divide k^2 + k + " + str(c) + ")." + LAST)
    return exact_case(q, str(cnt), numeric=True, max_tokens=32000)


@task("reasoning.meeting_slots", "Hard: earliest common meeting slot across time zones and rules", tags=("hard",))
def meeting_slots(rng):
    import datetime as dt
    zones = {"Toronto": -5, "Bengaluru": 5.5, "London": 0, "Vancouver": -8}
    people = rng.sample(list(zones), 3)
    hours = {p: (rng.choice([8, 9, 10]), rng.choice([17, 18])) for p in people}
    busy = {p: sorted(rng.sample(range(0, 24 * 2), 6)) for p in people}  # half-hour UTC slots of a fixed day
    dur = rng.choice([2, 3])  # in half hours
    day = dt.datetime(2026, 12, 15)
    ok = None
    for s in range(0, 48 - dur + 1):
        good = True
        for p in people:
            for h in range(s, s + dur):
                local = (h / 2 + zones[p]) % 24
                if not (hours[p][0] <= local < hours[p][1]) or h in busy[p]:
                    good = False
        if good:
            ok = s
            break
    fmt = lambda s: (day + dt.timedelta(minutes=30 * s)).strftime("%H:%M")
    lines = []
    for p in people:
        off = zones[p]
        sign = "+" if off >= 0 else "-"
        offs = f"UTC{sign}{int(abs(off)):02d}:{int(abs(off) % 1 * 60):02d}"
        b = ", ".join(f"{fmt(x)}-{fmt(x + 1)}" for x in busy[p])
        lines.append(f"- {p} ({offs}): works {hours[p][0]:02d}:00-{hours[p][1]:02d}:00 local; busy (UTC): {b}")
    ans = fmt(ok) if ok is not None else "NONE"
    q = (f"On Tuesday 2026-12-15, find the earliest UTC start time for a {dur * 30}-minute call that fits everyone's local working "
         "hours and avoids their busy slots (slots are UTC). Calls start on the hour or half hour.\n" + "\n".join(lines) +
         "\nAnswer with the UTC start as HH:MM, or NONE." + LAST)
    return exact_case(q, ans, max_tokens=24000)


@task("reasoning.zebra", "Hard: a generated 5-house logic grid with a unique solution", tags=("hard",))
def zebra(rng):
    cats = {"name": ["Aarav", "Bea", "Chen", "Dana", "Eli"], "drink": ["chai", "coffee", "kombucha", "lassi", "water"],
            "pet": ["cat", "dog", "fish", "parrot", "rabbit"], "stack": ["Go", "Python", "Rust", "TypeScript", "Zig"]}
    keys = list(cats)
    sol = {k: rng.sample(v, 5) for k, v in cats.items()}          # sol[k][house] = value
    where = {(k, v): sol[k].index(v) for k in keys for v in cats[k]}
    perms = list(itertools.permutations(range(5)))

    def count(clues, limit=2):
        # brute force: assign a permutation per category, prune with clues whose categories are all assigned
        n = 0
        def rec(i, assign):
            nonlocal n
            if n >= limit:
                return
            if i == len(keys):
                n += 1
                return
            k = keys[i]
            for p in perms:
                assign[k] = p
                ok = True
                for c in clues:
                    kind, x, y = c
                    if x[0] not in assign or (kind != "at" and y[0] not in assign):
                        continue
                    hx = assign[x[0]].index(cats[x[0]].index(x[1]))
                    if kind == "at":
                        ok = hx == y
                    else:
                        hy = assign[y[0]].index(cats[y[0]].index(y[1]))
                        ok = {"same": hx == hy, "left": hx + 1 == hy, "next": abs(hx - hy) == 1}[kind]
                    if not ok:
                        break
                if ok:
                    rec(i + 1, assign)
                del assign[k]
        rec(0, {})
        return n

    def true_clue():
        kind = rng.choice(["same", "same", "left", "next", "at"])
        k1, k2 = rng.sample(keys, 2)
        if kind == "at":
            v = rng.choice(cats[k1]); return ("at", (k1, v), where[(k1, v)])
        while True:
            v1, v2 = rng.choice(cats[k1]), rng.choice(cats[k2])
            a, b = where[(k1, v1)], where[(k2, v2)]
            if {"same": a == b, "left": a + 1 == b, "next": abs(a - b) == 1}[kind]:
                return (kind, (k1, v1), (k2, v2))

    clues = []
    while count(clues) != 1:
        clues.append(true_clue())
    # drop clues that aren't needed, to keep it tight
    for c in list(clues):
        rest = [x for x in clues if x is not c]
        if count(rest) == 1:
            clues = rest
    say = {"name": "{v}", "drink": "the person who drinks {v}", "pet": "the {v} owner", "stack": "the {v} developer"}
    def s(kv):
        return say[kv[0]].format(v=kv[1])
    text = []
    for kind, x, y in clues:
        if kind == "at":
            text.append(f"{s(x)[0].upper() + s(x)[1:]} lives in house {y + 1}.")
        elif kind == "same":
            text.append(f"{s(x)[0].upper() + s(x)[1:]} is {s(y)}.")
        elif kind == "left":
            text.append(f"{s(x)[0].upper() + s(x)[1:]} lives directly left of {s(y)}.")
        else:
            text.append(f"{s(x)[0].upper() + s(x)[1:]} lives next to {s(y)}.")
    ask_k = rng.choice(["pet", "stack", "drink"])
    ask_v = rng.choice(cats[ask_k])
    ans = sol["name"][where[(ask_k, ask_v)]]
    q = ("Five houses stand in a row, numbered 1-5 from left to right. Each has one person, drink, pet and programming stack, "
         "all different. Clues:\n" + "\n".join(f"{i + 1}. {t}" for i, t in enumerate(text)) +
         f"\nWho is {s((ask_k, ask_v))}? Answer with the name." + LAST)
    return exact_case(q, ans, max_tokens=32000)


@task("reasoning.coin_change", "Hard: number of ways to make an amount with given coin denominations", tags=("hard",))
def coin_change(rng):
    coins = sorted(rng.sample([1, 2, 3, 5, 7, 10, 15, 20, 25, 50], rng.randint(4, 5)))
    if 1 not in coins:
        coins = sorted([1] + coins)
    target = rng.randint(40, 120)
    ways = [0] * (target + 1)
    ways[0] = 1
    for c in coins:  # unbounded coins, order-independent: outer loop over coins
        for a in range(c, target + 1):
            ways[a] += ways[a - c]
    q = (f"How many ways are there to make exactly {target} using unlimited coins of denominations {coins}? "
         "Two ways that use the same multiset of coins count once, regardless of order. Answer with a number." + LAST)
    return exact_case(q, str(ways[target]), numeric=True)


@task("reasoning.grid_route", "Hard: shortest route through a blocked grid", tags=("hard",))
def grid_route(rng):
    w, h = rng.randint(6, 8), rng.randint(6, 8)
    from collections import deque
    while True:
        blocked = {(rng.randint(0, w - 1), rng.randint(0, h - 1)) for _ in range(rng.randint(w, w + h))}
        blocked.discard((0, 0))
        blocked.discard((w - 1, h - 1))
        dist = {(0, 0): 0}
        dq = deque([(0, 0)])
        while dq:
            x, y = dq.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in blocked and (nx, ny) not in dist:
                    dist[(nx, ny)] = dist[(x, y)] + 1
                    dq.append((nx, ny))
        if (w - 1, h - 1) in dist and dist[(w - 1, h - 1)] >= max(w, h) + 2:
            break
    rows = []
    for y in range(h):
        rows.append("".join("#" if (x, y) in blocked else ("." if (x, y) != (0, 0) and (x, y) != (w - 1, h - 1) else ("S" if (x, y) == (0, 0) else "G")) for x in range(w)))
    q = ("A grid, rows top to bottom. S is the start, G the goal, # is blocked, . is open. "
         "You may move one square up, down, left or right. What is the fewest moves from S to G? Answer with a number.\n" + "\n".join(rows) + LAST)
    return exact_case(q, str(dist[(w - 1, h - 1)]), numeric=True)


@task("reasoning.recurrence", "Hard: term of a generated two-term linear recurrence", tags=("hard",))
def recurrence(rng):
    p, q = rng.choice([-3, -2, -1, 1, 2, 3]), rng.choice([-3, -2, -1, 1, 2, 3])
    a0, a1 = rng.randint(-5, 5), rng.randint(-5, 5)
    n = rng.randint(12, 16)
    seq = [a0, a1]
    while len(seq) <= n:
        seq.append(p * seq[-1] + q * seq[-2])
    qtext = (f"A sequence is defined by a(0) = {a0}, a(1) = {a1}, and a(n) = {p}*a(n-1) + {q}*a(n-2) for n >= 2. "
             f"What is a({n})? Answer with a number." + LAST)
    return exact_case(qtext, str(seq[n]), numeric=True)
