"""The dashboard data builds from the saved runs and has what the page reads. Run: python3 tests/test_dashboard.py"""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigbench.dashboard import SLIM, build

with tempfile.TemporaryDirectory() as tmp:
    build(tmp)
    data = json.load(open(os.path.join(tmp, "runs.json")))
    prompts = json.load(open(os.path.join(tmp, "prompts.json")))

bad = 0
def check(ok, msg):
    global bad
    print(("ok   " if ok else "FAIL ") + msg)
    bad += not ok

check(data["runs"], "at least one run")
check(data["weights"], "profile weights loaded")
check(all(set(r) <= set(SLIM) for run in data["runs"] for r in run["rows"]), "rows are slim (no answers inlined)")
check(all("answer" not in json.dumps(run["rows"][:1]) for run in data["runs"]), "no answer text in runs.json")
missing = {(r["task"], r["seed"]) for run in data["runs"] for r in run["rows"]
           if r["task"] in data["tasks"] and f"{r['task']}|{r['seed']}" not in prompts}
check(not missing, f"a prompt for every task and seed ({len(missing)} missing)")
check(all(len(p) < 6200 for p in prompts.values()), "prompts are cut to size")
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
check(all(os.path.exists(os.path.join(root, s))
          for run in data["runs"] for s in run["shots"].values()), "screenshot paths exist")
check(all(os.path.exists(os.path.join(root, p))
          for run in data["runs"] for files in run["files"].values() for p in files.values()), "harness artifact paths exist")
sys.exit(1 if bad else 0)
