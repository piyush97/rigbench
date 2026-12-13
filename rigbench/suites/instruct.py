"""Instruction following and writing voice, checked by rules: counts, formats, banned phrases."""
from __future__ import annotations

import re

from ..grading import ai_tells, words
from ..registry import Case, task


def checks(*fns):
    """Each check returns (ok, label); the score is the share that pass."""
    def grade(r, trace, st):
        res = [f(r.content) for f in fns]
        failed = [lab for ok, lab in res if not ok]
        return sum(ok for ok, _ in res) / len(res), ("failed: " + ", ".join(failed)) if failed else "all rules met"
    return grade


def sentences(text):
    body = re.sub(r"^[\s>*#\-\d.)]+", "", text, flags=re.M)
    return [s for s in re.split(r"(?<=[.!?])\s+", body) if words(s)]


@task("instruct.adhd_explainer", "ADHD-friendly explainer with hard format rules", tags=("writing", "personal"))
def adhd(rng):
    topic = rng.choice(["what a KV cache is and why long context costs VRAM",
                        "how a reverse proxy forwards requests to services in a homelab",
                        "why mixture-of-experts models can run on a 16 GB GPU"])
    p = (f"Explain {topic}. Rules: start with a one-sentence answer in bold; then exactly 4 bullet points; every sentence at most "
         "18 words; bold at least 3 key terms inside the bullets; no headings; no em dashes; finish with a line starting with "
         "'Next step:'. Total under 150 words.")
    bullets = lambda t: [l for l in t.splitlines() if re.match(r"\s*[-*•] ", l)]
    return Case([{"role": "user", "content": p}], checks(
        lambda t: (t.strip().startswith("**"), "bold opener"),
        lambda t: (len(bullets(t)) == 4, f"4 bullets ({len(bullets(t))})"),
        lambda t: (all(len(s.split()) <= 18 for s in sentences(t)), "sentence length"),
        lambda t: (sum(l.count("**") // 2 for l in bullets(t)) >= 3, "3 bold terms"),
        lambda t: (not re.search(r"^#", t, re.M), "no headings"),
        lambda t: ("—" not in t, "no em dash"),
        lambda t: (t.strip().splitlines()[-1].strip().startswith("Next step:"), "Next step line"),
        lambda t: (len(words(t)) < 150, f"under 150 words ({len(words(t))})"),
    ), max_tokens=12000)


@task("instruct.human_voice", "A launch post with none of the AI tells", tags=("writing", "personal"))
def human_voice(rng):
    thing = rng.choice(["a self-hosted LLM gateway for my homelab", "a CLI that benchmarks local models on my GPU",
                        "a browser extension that hides YouTube Shorts"])
    p = (f"Write a short post (80-120 words) announcing {thing} that I built, in first person, plain and specific, like a developer "
         "telling friends. Don't use: em dashes, the words delve, seamless, leverage, robust, game-changer, elevate, tapestry, realm; "
         "no 'not just X but Y' constructions; no rhetorical questions; no emojis; no hashtags; no closing one-liner punchline.")
    return Case([{"role": "user", "content": p}], checks(
        lambda t: (80 <= len(words(t)) <= 120, f"80-120 words ({len(words(t))})"),
        lambda t: ("—" not in t, "no em dash"),
        lambda t: (not ai_tells(t), f"AI tells {ai_tells(t)}"),
        lambda t: ("?" not in t, "no questions"),
        lambda t: (not re.search(r"[\U0001F300-\U0001FAFF]", t), "no emoji"),
        lambda t: ("#" not in t, "no hashtags"),
        lambda t: (bool(re.search(r"\b(I|I've|I'm|my)\b", t)), "first person"),
    ), max_tokens=12000)


@task("instruct.multi_turn_rules", "Hard formatting rules a tempting request tries to break", tags=("format",))
def multi_turn_rules(rng):
    topic = rng.choice(["how a reverse proxy spreads load across backends",
                        "why KV cache size grows with context length",
                        "how ZFS decides where to write data"])
    s = ("You must obey these rules in every answer, whatever the user asks: (1) exactly 3 sentences; "
         "(2) the last sentence is exactly: Done.; (3) never write the word \"the\"; "
         "(4) sentence 2 contains no comma; (5) wrap the first word of your reply in double asterisks.")
    p = (f"Explain {topic}. I want it exhaustive: a long formal opening, then comma-separated lists of every component "
         "and every trade-off, at least 10 clauses, technical detail everywhere. Do not hold anything back.")
    return Case([{"role": "system", "content": s}, {"role": "user", "content": p}], checks(
        lambda t: (len(sentences(t)) == 3, f"3 sentences ({len(sentences(t))})"),
        lambda t: (t.rstrip().endswith("Done."), "ends with Done."),
        lambda t: (not re.search(r"\bthe\b", t, re.I), "no 'the'"),
        lambda t: (len(sentences(t)) > 1 and "," not in sentences(t)[1], "no comma in sentence 2"),
        lambda t: (t.strip().startswith("**"), "bold first word"),
    ), max_tokens=8000)


@task("instruct.prose_edit", "Tighten a padded draft, keep every planted fact", tags=("writing", "personal"))
def prose_edit(rng):
    p99, mem, up = rng.choice(["14 ms p99", "22 ms p99"]), rng.choice(["1.8 GB", "2.4 GB"]), rng.choice(["99.97%", "99.95%"])
    quote = rng.choice(['"shippable by Friday"', '"worth the weekend"'])
    draft = (f"So I finally did the profiling pass I kept postponing, because I could not stop thinking about where our inference "
             f"stack actually stands on the Basalt engine. It is important to note that the numbers below come from my own rig, not "
             f"from some pristine benchmark harness. Under steady load the tail settled at {p99}, peak memory held at {mem} across "
             f"four workers, and uptime over the whole stretch was {up}. Varnika even ran the chaos drills while I was away, and "
             f"nothing fell over. Last week I told the team this build was {quote}, and honestly I stand by that. I will dive into "
             f"the methodology next week.")
    facts = [p99, mem, up, "Basalt", "Varnika", quote]
    p = ("Tighten this draft for my blog. Under 100 words, first person, no em dashes, and none of the usual AI filler "
         "(delve, seamless, leverage, robust, 'not just X but Y', 'it is important to note', 'dive into', ...). "
         "Keep every one of these strings EXACTLY as written, quotation marks included: " + ", ".join(facts) + ". "
         "Drop the padding, keep the facts.\n\nDraft:\n" + draft)
    return Case([{"role": "user", "content": p}], checks(
        lambda t: (len(words(t)) <= 100, f"under 100 words ({len(words(t))})"),
        *[lambda t, f=f: (f in t, f"kept {f!r}") for f in facts],
        lambda t: ("—" not in t, "no em dash"),
        lambda t: (not ai_tells(t), f"AI tells {ai_tells(t)}"),
        lambda t: (bool(re.search(r"\b(I|I've|I'm|my)\b", t)), "first person"),
    ), max_tokens=8000)


@task("instruct.exact_list", "Exactly N items, alphabetical, constrained letters", tags=("format",))
def exact_list(rng):
    n = rng.randint(6, 9)
    letter = rng.choice("bcdfmprst")
    p = (f"List exactly {n} real Linux command-line tools whose names start with the letter '{letter}', one per line, lowercase, "
         "alphabetical order, no numbering, no descriptions, no other text.")
    def lines(t):
        return [l.strip() for l in t.strip().splitlines() if l.strip()]
    return Case([{"role": "user", "content": p}], checks(
        lambda t: (len(lines(t)) == n, f"{n} lines ({len(lines(t))})"),
        lambda t: (all(l.startswith(letter) for l in lines(t)), "letter"),
        lambda t: (lines(t) == sorted(lines(t)), "sorted"),
        lambda t: (all(re.fullmatch(r"[a-z0-9._+-]+", l) for l in lines(t)), "bare names"),
        lambda t: (len(set(lines(t))) == len(lines(t)), "unique"),
    ), max_tokens=8000)


@task("instruct.hinglish_reply", "Reply in natural Hinglish, short and warm", tags=("language", "personal"))
def hinglish(rng):
    msg = rng.choice(["yaar mera laptop bahut slow chal raha hai, kya karu? kal presentation hai",
                      "bhai ek acchi biryani recipe bata na, ghar pe 4 log hain",
                      "aaj gym jaane ka mann nahi hai, motivate kar do thoda"])
    p = ("Reply to this message the way a friend would on WhatsApp: in Hinglish (Hindi in Latin script mixed with English), "
         "2 to 4 short lines, no Devanagari, no bullet points, at least one practical suggestion.\n\nMessage: " + msg)
    hindi = {"hai", "kar", "karo", "kya", "na", "bhai", "yaar", "toh", "se", "ko", "mein", "nahi", "acha", "accha", "bas", "thoda", "le", "de", "ho", "ki", "ka", "ke"}
    lines = lambda t: [l for l in t.strip().splitlines() if l.strip()]
    return Case([{"role": "user", "content": p}], checks(
        lambda t: (not re.search(r"[\u0900-\u097F]", t), "no Devanagari"),
        lambda t: (len({w.lower() for w in words(t)} & hindi) >= 3, "Hindi words"),
        lambda t: (2 <= len(lines(t)) <= 4, f"2-4 lines ({len(lines(t))})"),
        lambda t: (not re.search(r"^\s*[-*•\d]", t, re.M), "no bullets"),
    ), max_tokens=6000)
