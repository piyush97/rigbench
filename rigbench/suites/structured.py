"""Pull structured data out of messy text. The JSON is compared field by field with what the generator planted."""
from __future__ import annotations

from ..grading import json_object
from ..registry import Case, task


def fields(expected: dict):
    def grade(r, trace, st):
        got = json_object(r.content)
        if not isinstance(got, dict):
            return 0.0, "no JSON object"
        ok = [k for k, v in expected.items() if same(got.get(k), v)]
        extra = set(got) - set(expected)
        score = len(ok) / len(expected) - 0.1 * bool(extra)
        miss = {k: got.get(k) for k in expected if k not in ok}
        return max(score, 0.0), f"wrong={miss} extra={sorted(extra)}"
    return grade


def same(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) <= 0.011
    return norm(a) == norm(b)


def norm(v):
    if isinstance(v, str):
        return v.strip().lower()
    if isinstance(v, list):
        return sorted(norm(x) for x in v)
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


@task("structured.job_post", "Extract a job posting into a fixed schema", tags=("personal",))
def job_post(rng):
    co = rng.choice(["Northwind Labs", "Maple Compute", "Lakeshore AI"])
    lo, hi = rng.choice([(140, 165), (155, 190), (170, 210)])
    yrs = rng.choice([5, 6, 7, 8])
    remote = rng.choice([True, False])
    post = (f"🚀 {co} is hiring!! We're looking for a Staff Frontend Engineer (React/TypeScript, some Rust is a plus) to lead our design "
            f"system. You've shipped production UIs for {yrs}+ years. Comp: ${lo}k–${hi}k CAD base + equity. "
            f"{'Fully remote within Canada.' if remote else 'Hybrid, 3 days/week at our Toronto office (King St W).'} "
            "Visa sponsorship is not available at this time. Apply by Jan 15, 2027 — we reply to everyone within 2 weeks!")
    exp = {"company": co, "title": "Staff Frontend Engineer", "salary_min": lo * 1000, "salary_max": hi * 1000, "currency": "CAD",
           "min_years": yrs, "remote": remote, "visa_sponsorship": False, "deadline": "2027-01-15",
           "skills": ["React", "TypeScript", "Rust"]}
    p = ("Extract this job post into a JSON object with exactly these keys: company, title, salary_min, salary_max (integers, full "
         "amounts), currency, min_years (integer), remote (boolean, true only if fully remote), visa_sponsorship (boolean), deadline "
         "(YYYY-MM-DD), skills (array of technologies named). Reply with the JSON only.\n\n" + post)
    return Case([{"role": "user", "content": p}], fields(exp), max_tokens=8000)


@task("structured.receipt", "Itemised split of a shared bill", tags=("personal",))
def receipt(rng):
    items = rng.sample([("Paneer tikka", 16.5), ("Butter chicken", 19.0), ("Garlic naan", 4.25), ("Dal makhani", 15.75),
                        ("Mango lassi", 6.0), ("Gulab jamun", 7.5), ("Masala chai", 3.75)], 5)
    people = ["Piyush", "Varnika"]
    owner = {name: rng.choice(people + ["shared"]) for name, _ in items}
    tip_pct = rng.choice([15, 18, 20])
    tax_pct = 13
    lines = "\n".join(f"{n} ........ {p:.2f}" for n, p in items)
    who = "; ".join(f"{n}: {'split evenly' if o == 'shared' else o}" for n, o in owner.items())
    sub = {x: 0.0 for x in people}
    for n, p in items:
        if owner[n] == "shared":
            for x in people:
                sub[x] += p / 2
        else:
            sub[owner[n]] += p
    tot = {x: round(sub[x] * (1 + tax_pct / 100) * (1 + tip_pct / 100), 2) for x in people}
    p = (f"Receipt:\n{lines}\nHST {tax_pct}% applies to everything; tip is {tip_pct}% on the after-tax amount.\nWho had what: {who}.\n"
         "Reply with only a JSON object mapping each person (Piyush, Varnika) to what they owe, as numbers rounded to cents.")
    return Case([{"role": "user", "content": p}], fields(tot), max_tokens=8000)
