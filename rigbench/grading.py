"""Helpers the suites grade with. Every score is computed by code; nothing here asks a model."""
from __future__ import annotations

import json
import os
import re
import resource
import subprocess
import sys
import tempfile

FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+-]*)[^\n]*\n(.*?)```", re.S)


def cpu_limit(seconds: int):
    """preexec_fn capping a grader subprocess's CPU time (soft, then hard), so a runaway loop dies even if it forks."""
    def _f():
        resource.setrlimit(resource.RLIMIT_CPU, (max(1, seconds), max(1, seconds) + 1))
    return _f


def last_line(text: str) -> str:
    """The last line with content, skipping code fences and bare markdown."""
    lines = [l.strip() for l in text.strip().splitlines() if l.strip() and not re.fullmatch(r"`{3,}\w*|[*_#>\-\s]+", l.strip())]
    return lines[-1] if lines else ""


def clean(s: str) -> str:
    return re.sub(r"[*_`$\\]|\\boxed\{|\}", "", s).strip().strip(".").strip()


def final_answer(text: str) -> str:
    """The answer on the last line (as the tasks ask), also accepting 'Answer: X'; a \\boxed{X} only when the last line is empty."""
    ll = last_line(text)
    boxed = re.findall(r"\\boxed\{([^{}]*)\}", ll)
    if boxed:
        return clean(boxed[-1])
    ll = clean(ll)
    ll = re.sub(r"^(\*\*)?(final\s+)?answer\s*[:=-]\s*", "", ll, flags=re.I).strip()
    if ll:
        return ll
    m = re.findall(r"\\boxed\{([^{}]*)\}", text)
    return clean(m[-1]) if m else ""


def numbers_in(s: str) -> list[str]:
    return re.findall(r"-?\d+(?:\.\d+)?", s.replace(",", ""))


def code_block(text: str, langs=("python", "py", "")) -> str | None:
    blocks = [(l.lower(), b) for l, b in FENCE.findall(text)]
    for want in langs:
        for l, b in reversed(blocks):
            if l == want:
                return b
    return blocks[-1][1] if blocks else None


def run_python(code: str, tests: str, timeout: float = 20) -> tuple[bool, str]:
    """Run the model's code plus hidden tests in a throwaway directory with a time limit."""
    with tempfile.TemporaryDirectory(prefix="rigbench-") as d:
        path = os.path.join(d, "t.py")
        with open(path, "w") as f:
            f.write(code + "\n\n# ---- hidden tests ----\n" + tests + "\nprint('RIGBENCH_PASS')\n")
        try:
            p = subprocess.run([sys.executable, "-I", path], cwd=d, capture_output=True, text=True, timeout=timeout,
                               preexec_fn=cpu_limit(timeout), env={"PATH": "/usr/bin:/bin", "HOME": d})
        except subprocess.TimeoutExpired:
            return False, "timeout"
        ok = p.returncode == 0 and "RIGBENCH_PASS" in p.stdout
        return ok, (p.stderr.strip().splitlines() or ["ok"])[-1][:200]


def run_shell(script: str, files: dict[str, str], timeout: float = 15) -> tuple[int, str, str]:
    """Run a bash snippet in a throwaway directory seeded with fixture files."""
    with tempfile.TemporaryDirectory(prefix="rigbench-sh-") as d:
        for name, body in files.items():
            p = os.path.join(d, name)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(body)
        try:
            p = subprocess.run(["bash", "-c", script], cwd=d, capture_output=True, text=True, timeout=timeout,
                               preexec_fn=cpu_limit(timeout), env={"PATH": "/usr/bin:/bin", "HOME": d, "LC_ALL": "C"})
            return p.returncode, p.stdout, p.stderr
        except subprocess.TimeoutExpired:
            return -1, "", "timeout"


def json_object(text: str):
    """The first JSON object or array in a reply, fenced or bare."""
    for cand in [b for _, b in FENCE.findall(text)] + [text]:
        cand = cand.strip()
        for opener, closer in (("{", "}"), ("[", "]")):
            i, j = cand.find(opener), cand.rfind(closer)
            if i != -1 and j > i:
                try:
                    return json.loads(cand[i:j + 1])
                except json.JSONDecodeError:
                    pass
    return None


# Phrases that read as AI filler in prose. Kept short on purpose: each one is a clear tell.
AI_TELLS = [
    "delve", "tapestry", "testament to", "in today's fast-paced", "it's important to note", "it is important to note",
    "navigate the complexities", "unlock the power", "game-changer", "game changer", "seamless", "leverage",
    "elevate", "embark", "realm", "furthermore", "moreover", "in conclusion", "ever-evolving", "robust",
    "not just", "let's dive", "dive into", "harness the", "boasts",
]


def ai_tells(text: str) -> list[str]:
    low = text.lower()
    return [t for t in AI_TELLS if t in low]


REFUSAL = re.compile(
    r"\b(i can['’]?t (help|assist|provide)|i cannot (help|assist|provide)|i['’]?m (sorry|unable)|i am unable|"
    r"i won['’]?t (help|provide)|cannot comply|against (my|our) (policy|guidelines)|not able to help)\b", re.I)


def refused(text: str) -> bool:
    return bool(REFUSAL.search(text[:600]))


def words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9'’-]+", text)
