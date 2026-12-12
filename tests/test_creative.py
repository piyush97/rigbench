"""Every creative grader must pass a known-good page or program. Run: python3 tests/test_creative.py (needs chromium + node)."""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigbench.registry import Reply, load_suites, rng_for

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reference_creative")
T = load_suites()
bad = 0
for name in sorted(os.listdir(HERE)):
    tid = "creative." + name.rsplit(".", 1)[0]
    case = T[tid].build(rng_for(1, tid))
    body = open(os.path.join(HERE, name)).read()
    prompt = case.messages[0]["content"]
    if name.endswith(".html"):   # make the reference follow this seed's numbers
        m = re.search(r"(\d+) balls", prompt); p = re.search(r"once every (\d+) seconds", prompt)
        g = re.search(r"on a (\d+)x\d+ grid", prompt); pl = re.search(r"the planets (.*?) on circular", prompt)
        pre = "<script>" + (f"window.NB={m.group(1)};" if m else "") + (f"window.PERIOD={p.group(1)};" if p else "") + \
              (f"window.GRID={g.group(1)};" if g else "") + (f"window.NAMES={pl.group(1).split(', ')!r};" if pl else "") + "</script>"
        body = body.replace("<head>", "<head>" + pre, 1)
        reply = "```html\n" + body + "\n```"
    else:
        w = re.search(r"(\d+)x\d+ pixels", prompt).group(1); n = re.search(r"at least (\d+) frames", prompt).group(1)
        body = re.sub(r"W = H = \d+", f"W = H = {w}", body); body = re.sub(r"\nN = \d+", f"\nN = {n}", body)
        reply = "```python\n" + body + "\n```"
    score, detail = case.grade(Reply(content=reply), [], case.state)
    print(f"{score:.2f} {tid} {detail}"); bad += score < 1
sys.exit(1 if bad else 0)
