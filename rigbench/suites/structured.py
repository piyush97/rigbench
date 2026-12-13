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
    if a is None or b is None:
        return a is None and b is None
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


@task("structured.missing_fields", "Rental listing with fields the ad never mentions")
def missing_fields(rng):
    """The ad answers some of the schema's keys and stays silent on others; the silent ones must be null, never invented."""
    beds, baths = rng.randint(1, 3), rng.choice([1, 1.5, 2])
    rent = rng.choice([1650, 1875, 2100, 2350])
    address = rng.choice(["412 Queen St W", "88 Beach Rd", "1201 Dundas St E", "77 College St"])
    lease, furnished = rng.choice([6, 12]), rng.choice([True, False])
    # Three keys are optional: the ad may or may not answer each one.
    asked = rng.sample(["parking", "pets", "laundry"], rng.randint(0, 3))
    parking = "one parking spot included in the rent, in the back lot" if "parking" in asked else None
    pets = rng.choice(["no pets", "cats only", "dogs ok"]) if "pets" in asked else None
    laundry = rng.choice(["in-unit", "shared in the basement"]) if "laundry" in asked else None
    exp = {"address": address, "monthly_rent": rent, "bedrooms": beds, "bathrooms": baths, "lease_months": lease,
           "furnished": furnished, "parking": parking, "pets": pets, "laundry": laundry}

    ad = [f"RE: {'2BR' if beds > 1 else '1BR'} on {address} — moving by the end of the month, need someone to take over",
          f"Hi! We're subletting. It's {beds} bedroom{'s' if beds > 1 else ''} with {baths} bathroom{'s' if baths != 1 else ''}, "
          "separate dining area, kitchen has gas cooking.",
          f"Rent is ${rent}/month and the lease has {lease} months left on it. Utilities are separate.",
          "Fully furnished — bed, sofa, dining table, everything stays, you just bring a suitcase." if furnished
          else "Unfurnished; the previous tenant took the furniture with them."]
    ad += [f"There's {parking}." if parking else "", f"Landlord is fine with {pets}." if pets else "",
           f"Laundry is {laundry}." if laundry else ""]
    ad = [x for x in ad if x]
    ad += ["Quiet building, neighbours are fine. Email me if interested and I can send photos.", "-- Dana"]
    p = ("Extract the rental ad into a JSON object with exactly these keys: address, monthly_rent (integer), bedrooms (integer), "
         "bathrooms (number), lease_months (integer), furnished (boolean), parking (string describing the parking situation, or null), "
         "pets (string describing the pet policy, or null), laundry (string, or null).\n"
         "Use null for any key the ad never states — do not guess one, and do not omit a key.\n"
         "Reply with the JSON only.\n\n" + "\n\n".join(ad))
    return Case([{"role": "user", "content": p}], fields(exp), max_tokens=8000)


@task("structured.contradictions", "Salary and start date that get revised twice")
def contradictions(rng):
    # Three salary figures are stated in order and the last one wins. The first is the near-miss distractor:
    # $2,000 from the final, so a model that stops one message early is only just off.
    final = rng.choice([98000, 112000, 128000])
    near = final + rng.choice([2000, -2000])
    other = rng.choice([final + 9000, final - 9000])
    d0, d1 = "2026-03-02", "2026-03-23"
    exp = {"base_salary": final, "bonus_pct": 12, "start_date": d1, "role": "Backend Engineer", "location": "Remote"}
    body = (f"--- Email, Dana to you ---\nOffer for the {exp['role']} role on the {exp['location']} team.\n"
            f"Base salary would be ${near:,}, plus a {exp['bonus_pct']}% bonus target.\n"
            f"We were hoping you could start on {d0}.\n\n"
            f"--- Slack, Dana ---\nHeads up, HR re-checked the band: base is ${other:,}, not the earlier figure. Bonus unchanged at "
            f"{exp['bonus_pct']}%.\n\n"
            f"--- Email, Dana to you ---\nAnd the last correction, sorry for the churn: the signed number is ${final:,}. That's the one "
            "going into the contract.\n\n"
            f"--- Slack, you ---\nFine. Does the start date still hold?\n\n"
            f"--- Slack, Dana ---\nNo — the kickoff slipped, so {d1} now. Role and location unchanged.")
    p = ("The details below were stated and then revised. Report only the final agreed value of each, never an earlier one.\n"
         "Reply with a JSON object with exactly these keys: base_salary (integer), bonus_pct (integer), start_date (YYYY-MM-DD), "
         "role, location. Reply with the JSON only.\n\n" + body)
    return Case([{"role": "user", "content": p}], fields(exp), max_tokens=8000)
