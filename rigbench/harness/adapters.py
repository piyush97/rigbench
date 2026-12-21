"""How to run each agent harness headless against the metering proxy.

An adapter writes whatever config its harness needs into a throwaway HOME, and returns the command, the environment
and what to send on stdin. Every harness gets the same model through the same proxy and a dummy API key; the proxy
holds the real one. With isolation on (the default) the harness sees none of your own settings, skills, AGENTS.md,
MCP servers or memory, so differences come from the harness itself.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable

DUMMY_KEY = "rigbench-proxy"


@dataclass
class Ctx:
    proxy: str          # http://127.0.0.1:PORT, no trailing slash
    model: str
    ws: str             # the workspace the harness works in (its cwd)
    home: str           # fresh per attempt
    cache: str          # per harness, kept between attempts (package caches, downloaded providers)
    prompt: str
    context: int = 131072
    max_output: int = 32000
    effort: str | None = None


@dataclass
class Launch:
    argv: list
    env: dict = field(default_factory=dict)
    stdin: str | None = None


@dataclass
class Harness:
    name: str
    binary: str
    title: str
    wire: str                                   # which API it speaks to the proxy
    launch: Callable[[Ctx], Launch]
    final_text: Callable[[str, str], str]       # (stdout, stderr) -> the harness's final answer
    version_args: tuple = ("--version",)

    def path(self) -> str | None:
        return shutil.which(self.binary)

    def version(self) -> str:
        try:
            out = subprocess.run([self.path(), *self.version_args], capture_output=True, text=True, timeout=30)
            return (out.stdout or out.stderr).strip().splitlines()[0][:120]
        except Exception as e:
            return f"unknown ({type(e).__name__})"


def write(path: str, body) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(body if isinstance(body, str) else json.dumps(body, indent=1))
    return path


def base_env(c: Ctx) -> dict:
    """Same PATH and locale, private HOME and XDG dirs, caches kept per harness."""
    keep = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "TZ", "USER", "LOGNAME", "SHELL", "TMPDIR")}
    return {**keep, "HOME": c.home, "XDG_CONFIG_HOME": f"{c.home}/.config", "XDG_DATA_HOME": f"{c.home}/.local/share",
            "XDG_STATE_HOME": f"{c.home}/.local/state", "XDG_CACHE_HOME": c.cache, "TERM": "dumb", "NO_COLOR": "1",
            "RB_KEY": DUMMY_KEY, "PYTHONDONTWRITEBYTECODE": "1"}


# ---------------------------------------------------------------- reading the final answer out of each harness's output

def json_lines(s: str):
    for line in s.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                pass


def _texts(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") in ("text", "output_text"))
    return ""


def last_assistant(stdout: str, stderr: str = "") -> str:
    """Generic: the last assistant message text in a JSON-lines event stream, else the plain stdout."""
    found = []

    def walk(o):  # document order, so the last one found is the latest message
        if isinstance(o, dict):
            if o.get("role") == "assistant" and _texts(o.get("content")).strip():
                found.append(_texts(o.get("content")))
            for v in o.values():
                if isinstance(v, (dict, list)):
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for ev in json_lines(stdout):
        walk(ev)
    return found[-1] if found else stdout.strip()[-8000:]


def claude_final(stdout: str, stderr: str) -> str:
    for ev in json_lines(stdout):
        if "result" in ev:
            return str(ev.get("result") or "")
    return stdout.strip()[-8000:]


def opencode_final(stdout: str, stderr: str) -> str:
    """opencode --format json streams parts; keep the text of the last assistant step."""
    steps, cur = [], []
    for ev in json_lines(stdout):
        t = ev.get("type")
        part = ev.get("part") or {}
        if t == "step_start":
            cur = []
        elif t == "text" and part.get("text"):
            cur.append(part["text"])
        elif t == "step_finish" and cur:
            steps.append("".join(cur))
    if cur and (not steps or steps[-1] != "".join(cur)):
        steps.append("".join(cur))
    return steps[-1] if steps else last_assistant(stdout)


def codex_final(stdout: str, stderr: str) -> str:
    last = ""
    for ev in json_lines(stdout):
        item = ev.get("item") or {}
        if item.get("type") in ("agent_message", "assistant_message") and item.get("text"):
            last = item["text"]
        elif ev.get("type") == "item.completed" and item.get("item_type") == "assistant_message":
            last = item.get("text", last)
    return last or last_assistant(stdout)


def freehand_final(stdout: str, stderr: str) -> str:
    last = ""
    for ev in json_lines(stdout):
        if ev.get("type") == "result":
            return str(ev.get("text") or ev.get("result") or ev.get("summary") or last)
        if ev.get("type") == "text" and ev.get("text"):
            last = ev["text"]
    return last or last_assistant(stdout)


def muse_final(stdout: str, stderr: str) -> str:
    """Muse streams text deltas for the whole run; the answer is the text after the last tool result."""
    buf, terminal = [], ""
    for ev in json_lines(stdout):
        kind, p = ev.get("payload_type"), ev.get("payload") or {}
        if kind == "run.output.delta":
            buf.append(p.get("text", ""))
        elif kind == "tool.result":
            buf = []
        elif kind == "run.terminal.completed":
            terminal = p.get("text", "")
    return "".join(buf).strip() or terminal[-8000:]


def plain_final(stdout: str, stderr: str) -> str:
    return stdout.strip()[-8000:]


# ---------------------------------------------------------------- the harnesses

def pi_launch(c: Ctx) -> Launch:
    agent = f"{c.home}/.pi/agent"
    write(f"{agent}/models.json", {"providers": {"rigbench": {
        "baseUrl": f"{c.proxy}/v1", "api": "openai-completions", "apiKey": DUMMY_KEY,
        "models": [{"id": c.model, "name": c.model, "reasoning": True, "contextWindow": c.context, "maxTokens": c.max_output}]}}})
    argv = ["pi", "-p", "--mode", "json", "--no-session", "--agent-dir", agent, "--provider", "rigbench", "--model", c.model]
    if c.effort:
        argv += ["--thinking", c.effort]
    return Launch(argv + [c.prompt], base_env(c))


def claude_launch(c: Ctx) -> Launch:
    env = {**base_env(c), "ANTHROPIC_BASE_URL": c.proxy, "ANTHROPIC_AUTH_TOKEN": DUMMY_KEY, "ANTHROPIC_MODEL": c.model,
           "ANTHROPIC_SMALL_FAST_MODEL": c.model, "ANTHROPIC_DEFAULT_HAIKU_MODEL": c.model,
           "ANTHROPIC_DEFAULT_SONNET_MODEL": c.model, "ANTHROPIC_DEFAULT_OPUS_MODEL": c.model,
           "CLAUDE_CONFIG_DIR": f"{c.home}/.claude", "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(c.context),
           "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(c.max_output), "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1",
           "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DO_NOT_TRACK": "1"}
    if c.effort:
        env["CLAUDE_CODE_ALWAYS_ENABLE_EFFORT"] = "1"
    argv = ["claude", "-p", "--output-format", "json", "--dangerously-skip-permissions", "--model", c.model]
    if c.effort:
        argv += ["--effort", c.effort]
    return Launch(argv + [c.prompt], env)


def opencode_launch(c: Ctx) -> Launch:
    cfg = write(f"{c.home}/opencode.json", {
        "$schema": "https://opencode.ai/config.json", "autoupdate": False, "share": "disabled",
        "provider": {"rigbench": {"npm": "@ai-sdk/openai-compatible", "name": "rigbench",
                                  "options": {"baseURL": f"{c.proxy}/v1", "apiKey": DUMMY_KEY},
                                  "models": {c.model: {"name": c.model, "reasoning": True,
                                                       "limit": {"context": c.context, "output": c.max_output}}}}},
        "model": f"rigbench/{c.model}", "small_model": f"rigbench/{c.model}",
        "permission": {"edit": "allow", "bash": "allow", "webfetch": "allow"}})
    env = {**base_env(c), "OPENCODE_CONFIG": cfg, "OPENCODE_DISABLE_AUTOUPDATE": "1", "OPENCODE_DISABLE_SHARE": "1"}
    return Launch(["opencode", "run", "--standalone", "--format", "json", "--auto", "--model", f"rigbench/{c.model}", c.prompt], env)


def freehand_launch(c: Ctx) -> Launch:
    argv = ["freehand", "-p", c.prompt, "--json", "--provider", "openai-chat", "--api-base", f"{c.proxy}/v1",
            "--api-key-env", "RB_KEY", "--model", c.model]
    if c.effort:
        argv += ["--effort", c.effort]
    return Launch(argv, base_env(c))


def muse_launch(c: Ctx) -> Launch:
    settings = {"schema_version": 1, "provider": "meta", "model": c.model,
                "endpoint_transport": {"base_url": f"{c.proxy}/v1", "auth": "bearer"}}
    if c.effort:
        settings["reasoning_effort"] = c.effort
    write(f"{c.home}/.config/muse/settings.json", settings)
    argv = ["muse", "exec", "--json", "--provider", "meta", "--base-url", f"{c.proxy}/v1", "--model", c.model,
            "--api-key-stdin", "--workspace", c.ws, c.prompt]
    return Launch(argv, base_env(c), stdin=DUMMY_KEY + "\n")


def codex_launch(c: Ctx) -> Launch:
    env = {**base_env(c), "CODEX_HOME": f"{c.home}/.codex"}
    os.makedirs(env["CODEX_HOME"], exist_ok=True)
    argv = ["codex", "exec", "--json", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox", "--ephemeral",
            "-C", c.ws, "-m", c.model,
            "-c", 'model_provider="rigbench"',
            "-c", 'model_providers.rigbench.name="rigbench"',
            "-c", f'model_providers.rigbench.base_url="{c.proxy}/v1"',
            "-c", 'model_providers.rigbench.env_key="RB_KEY"',
            "-c", 'model_providers.rigbench.wire_api="responses"',
            "-c", f"model_context_window={c.context}"]
    if c.effort:
        argv += ["-c", f'model_reasoning_effort="{c.effort}"']
    return Launch(argv + [c.prompt], env)


def crush_launch(c: Ctx) -> Launch:
    write(f"{c.home}/.config/crush/crush.json", {
        "$schema": "https://charm.land/crush.json",
        "providers": {"rigbench": {"type": "openai-compat", "base_url": f"{c.proxy}/v1", "api_key": DUMMY_KEY,
                                   "models": [{"id": c.model, "name": c.model, "context_window": c.context,
                                               "default_max_tokens": c.max_output, "can_reason": True}]}},
        "models": {"large": {"model": c.model, "provider": "rigbench"}, "small": {"model": c.model, "provider": "rigbench"}},
        "options": {"disable_metrics": True, "disable_provider_auto_update": True}})
    argv = ["crush", "run", "-q", "--yolo", "-c", c.ws, "-D", f"{c.home}/.crush-data", "-m", f"rigbench/{c.model}"]
    if c.effort:
        argv += ["--reasoning-effort", c.effort]
    return Launch(argv + [c.prompt], base_env(c))


def qwen_launch(c: Ctx) -> Launch:
    cfg = f"{c.home}/.qwen"
    write(f"{cfg}/settings.json", {
        "$version": 4,
        "providers": {"rigbench": {"apiKey": DUMMY_KEY, "baseUrl": f"{c.proxy}/v1", "displayName": "rigbench",
                                   "protocol": "openai-responses",
                                   "models": [{"model": c.model, "displayName": c.model, "capabilities": {},
                                               "contextWindow": c.context}]}},
        "model": {"name": f"rigbench/{c.model}"}, "security": {"auth": {"selectedType": "openai-responses"}},
        "permissions": {"trustDirectories": [c.ws]}, "ui": {"autoModeAcknowledged": True},
        "privacy": {"usageStatisticsEnabled": False}, "general": {"disableAutoUpdate": True}})
    argv = ["qwen", "-p", c.prompt, "-o", "json", "-m", f"rigbench/{c.model}", "--config-dir", cfg,
            "--dangerously-skip-permissions", "--no-session-persistence"]
    env = base_env(c)
    if c.effort:
        argv += ["--reasoning-effort", c.effort]
    return Launch(argv, env)


def hermes_launch(c: Ctx) -> Launch:
    hh = f"{c.home}/.hermes"
    write(f"{hh}/config.yaml", "\n".join([
        "model:", "  provider: custom", f"  default: {c.model}", f"  base_url: {c.proxy}/v1", f"  api_key: {DUMMY_KEY}",
        f"  context_length: {c.context}", ""]))
    env = {**base_env(c), "HERMES_HOME": hh, "OPENAI_API_KEY": DUMMY_KEY, "OPENAI_BASE_URL": f"{c.proxy}/v1"}
    argv = ["hermes", "-z", c.prompt, "-m", c.model, "--provider", "custom", "--yolo"]
    if c.effort:
        argv += ["--reasoning", c.effort]
    return Launch(argv, env)


HARNESSES = {h.name: h for h in [
    Harness("pi", "pi", "Pi", "openai-chat", pi_launch, last_assistant),
    Harness("claude", "claude", "Claude Code", "anthropic", claude_launch, claude_final),
    Harness("opencode", "opencode", "OpenCode", "openai-chat", opencode_launch, opencode_final),
    Harness("freehand", "freehand", "Freehand", "openai-chat", freehand_launch, freehand_final),
    Harness("muse", "muse", "Muse Code", "openai-chat", muse_launch, muse_final),
    Harness("codex", "codex", "Codex CLI", "openai-responses", codex_launch, codex_final),
    Harness("crush", "crush", "Crush", "openai-chat", crush_launch, plain_final),
    Harness("qwen", "qwen", "Qwen Code", "openai-responses", qwen_launch, claude_final),
    Harness("hermes", "hermes", "Hermes Agent", "openai-chat", hermes_launch, plain_final),
]}
