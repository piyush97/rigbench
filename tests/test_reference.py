"""The hidden tests and graders must accept a known-good answer. Run: python3 tests/test_reference.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigbench.registry import Reply, load_suites, rng_for

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reference")
T = load_suites()
bad = 0
for name in sorted(os.listdir(HERE)):
    tid = "code." + name[:-3]
    code = open(os.path.join(HERE, name)).read()
    case = T[tid].build(rng_for(1, tid))
    score, detail = case.grade(Reply(content="```python\n" + code + "\n```"), [], case.state)
    print(f"{score:.2f} {tid} {detail}"); bad += score < 1

SHELL = {
    "shell.top_ips": "jq -r 'select(.status>=400)|.request.remote_ip' access.log | sort | uniq -c | sort -k1,1nr -k2,2 | head -3 | awk '{print $1, $2}'",
    "shell.disk_hogs": None,  # pool varies by seed; filled below
    "shell.env_diff": r"""norm(){ grep -v '^#' "$1" | grep -v '^$' | sort; }; join -t= -j1 <(norm old.env) <(norm new.env) | awk -F= '$2!=$3{print "~ "$1}'; comm -23 <(norm old.env|cut -d= -f1|sort) <(norm new.env|cut -d= -f1|sort) | sed 's/^/- /'; comm -13 <(norm old.env|cut -d= -f1|sort) <(norm new.env|cut -d= -f1|sort) | sed 's/^/+ /'""",
}
for tid, script in SHELL.items():
    case = T[tid].build(rng_for(1, tid))
    if script is None:
        pool = "vault" if "pool `vault`" in case.messages[0]["content"] else "tank"
        script = f"awk -F'\\t' 'NR>1 && $1 ~ /^{pool}\\// {{print $2, $1}}' zfs.tsv | sort -k1,1nr | head -2 | awk '{{printf \"%s %d\\n\", $2, $1/1073741824}}'"
    score, detail = case.grade(Reply(content="```bash\n" + script + "\n```"), [], case.state)
    print(f"{score:.2f} {tid} {detail}"); bad += score < 1

fixed = open(os.path.join(HERE, "..", "repo_fix_slugify.py")).read()
case = T["agentic.repo_fix"].build(rng_for(1, "agentic.repo_fix"))
case.handler("write_file", {"path": "slugify.py", "content": fixed}, case.state)
case.handler("run_tests", {}, case.state)
score, detail = case.grade(Reply(content="done"), [], case.state)
print(f"{score:.2f} agentic.repo_fix {detail}"); bad += score < 1
sys.exit(1 if bad else 0)
