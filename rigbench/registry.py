"""Tasks, cases and the registry the suites fill in."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable

# A grader gets the final reply, the tool trace and the case state, and returns (score 0..1, detail).
Grader = Callable[["Reply", list, dict], tuple[float, str]]
ToolHandler = Callable[[str, dict, dict], str]


@dataclass
class Reply:
    content: str = ""
    reasoning: str = ""
    tool_calls: list = field(default_factory=list)
    finish_reason: str | None = None
    usage: dict = field(default_factory=dict)
    ttft: float | None = None        # seconds to the first streamed token (thinking or answer)
    ttfat: float | None = None       # seconds to the first answer token (thinking excluded)
    elapsed: float = 0.0             # wall time of the request (all attempts)
    gen_time: float = 0.0            # first token to last token
    attempts: int = 1                # request attempts made (1 = no retry needed)


@dataclass
class Case:
    messages: list
    grade: Grader
    max_tokens: int = 16000
    tools: list | None = None
    handler: ToolHandler | None = None
    max_turns: int = 1
    state: dict = field(default_factory=dict)
    timeout: float = 1800
    gold: str | None = None  # known-good final answer, when the task has one (exported as Optima's `answer`)
    rubric: str = ""  # how a reader should judge the reply, for exporters whose grader reads rather than runs


@dataclass
class Task:
    id: str
    suite: str
    build: Callable[[random.Random], Case]
    title: str = ""
    tags: tuple = ()


TASKS: dict[str, Task] = {}


def task(id: str, title: str = "", tags: tuple = ()):
    """Register a task. The suite is the part of the id before the first dot."""
    def deco(fn: Callable[[random.Random], Case]):
        if id in TASKS:
            raise ValueError(f"duplicate task id {id}")
        TASKS[id] = Task(id=id, suite=id.split(".", 1)[0], build=fn, title=title or fn.__doc__ or id, tags=tags)
        return fn
    return deco


def rng_for(seed: int, task_id: str) -> random.Random:
    """The same seed gives every model the same prompt; a new seed gives a fresh, unseen variant."""
    return random.Random(f"{seed}:{task_id}")


def load_suites() -> dict[str, Task]:
    from .suites import agentic, code, creative, instruct, longctx, reasoning, refusal, shell, structured  # noqa: F401
    return TASKS
