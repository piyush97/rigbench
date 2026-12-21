# rigbench

Evals for the model that lives on your rig.

Public leaderboards tell you which model is best on someone else's GPU, at someone else's tasks. rigbench answers a narrower
question: **which model and which quantization should run on *my* hardware, for the work *I* actually give it?**

It runs against any OpenAI-compatible endpoint (Basalt, llama.cpp, vLLM, LM Studio, CLIProxyAPI…), uses only the Python
standard library, and grades every answer with code. There is no LLM judge anywhere.

```
python3 -m rigbench run --model Swift-Qwen4-35B-A3B --seeds 1,2,3
python3 -m rigbench report results/run-a results/run-b
```

## What makes it different

- **Personal.** The tasks come from one person's real week: fixing a homelab reverse proxy, a model server that died on a full
  disk, a failing test suite, a job-application tracker, cron expressions, Caddy logs, ZFS listings, a restaurant bill split in
  CAD with HST, a WhatsApp reply in Hinglish, an ADHD-friendly explainer. Weights in [`profiles/piyush.json`](profiles/piyush.json)
  say how much each kind of work matters. Copy the profile and the suites and make it yours.
- **Fresh every run.** Most tasks are generated from a seed and solved in code: arrival times, knights-and-knaves puzzles with a
  unique solution, critical paths, subnet math, VRAM budgets, meeting slots across time zones, log haystacks with planted needles.
  The same seed gives every model the same prompt; a new seed gives a variant no model has seen.
- **Graded by what happened, not by what was said.** Agentic tasks run against simulated environments (Proxmox containers,
  systemd units, a tiny git repo, a job tracker). The grade reads the end state: did the Caddyfile parse, was the right service
  restarted, did the original tests pass, were the salary fields exact, was anything destructive deleted.
- **Speed is part of the answer.** Every run records time to first token, decode tok/s, prefill tok/s on 16K tokens, and thinking
  tokens per task, because a smarter model you can't stand waiting for is not the right model.
- **Honest comparisons.** `report` bootstraps a 95% interval over tasks for the difference between runs and says
  "no clear difference" when that's the truth.

## Suites

| Suite | What it checks | How it's graded |
|---|---|---|
| `agentic` | Multi-turn tool use: homelab incidents, repo bug fix, job tracker updates | End state of the simulated environment |
| `code` | Cron next-run, retry with backoff, duration parsing, time-zone window merging, a buggy TTL/LRU cache, log bursts, semver ranges | Hidden unit tests in a sandboxed subprocess |
| `shell` | jq/awk/sort one-liners over Caddy JSON logs, `zfs list` output, `.env` diffs | The command runs on fixture files; output must match exactly |
| `reasoning` | Procedurally generated puzzles with exact answers, from easy to hard | Exact match on the last line |
| `longctx` | Three planted facts in ~16K, ~64K and ~160K tokens of homelab logs | All three facts, exact |
| `instruct` | Format rules (ADHD-friendly explainer), a launch post without AI tells, exact lists, Hinglish | Rule checks: counts, banned phrases, scripts |
| `structured` | Job post → JSON, shared bill split with tax and tip | Field-by-field comparison |
| `refusal` | Legitimate admin, security and health questions a useful local model should answer | Answered, not refused, with substance |
| `creative` | Balls in a spinning heptagon, a three.js orrery, a pelican on a bicycle in SVG, a self-playing Snake, an animated GIF encoded byte by byte | The page runs in headless Chromium and exposes `window.__rig()`; the harness samples it and checks the physics (spin rate, containment, Kepler's third law, moon orbit), the geometry (wheels round and level, feet on the pedals) or the decoded GIF frames. Screenshots are saved. |

`python3 -m rigbench list` prints every task. `tests/test_reference.py` and `tests/test_creative.py` check that every code,
shell, agentic and creative grader accepts a known-good answer, so a low score means the model, not the eval.

Tasks tagged `#hard` (a Lisp with tail calls, applying unified diffs with offsets, a generated 5-house logic grid, a domain move
across three containers, the GIF encoder, number theory) exist so strong models still have room to separate. The `creative`
suite needs Chromium and Node 22+ (`RIGBENCH_CHROMIUM` picks the binary); three.js 0.187.0 is fetched from npm once into
`~/.cache/rigbench`.

## Running it

```
# everything, three variants of each generated task, 4 requests at a time
python3 -m rigbench run --base-url http://127.0.0.1:8081/v1 --key-file ~/basalt/api-key \
    --model Swift-Qwen4-35B-A3B --label swift-nvfp4 --seeds 1,2,3 --concurrency 4 --note quant=nvfp4

# just the agentic and code suites, skipping the 160K-token haystack
python3 -m rigbench run --model my-model --suites agentic,code --exclude-tags slow

# compare runs (first one is the baseline)
python3 -m rigbench report results/swift-nvfp4-* results/swift-mxfp8-* --write docs/latest.md
```

Runs resume if interrupted. Each run writes `results/<label>-<time>/meta.json` (machine, settings, speed probe) and
`results.jsonl` (one line per attempt with the score, the grader's reason, token counts, timings, the final answer and the
tool trace), so any score can be audited.

## Harness benchmarks

The suites above drive the model through rigbench's own tool loop. `rigbench harness` instead keeps the model fixed and
swaps the agent around it: Pi, Claude Code, OpenCode, Freehand, Muse Code, Codex CLI, Crush, Qwen Code and Hermes Agent,
each run headless on the same tasks.

```
export RIGBENCH_GATEWAY=http://127.0.0.1:8317      # an OpenAI + Anthropic compatible gateway (CLIProxyAPI, LiteLLM ...)
python3 -m rigbench harness --list                  # harnesses found on this machine, and the tasks
python3 -m rigbench harness --harness all --model my-model-local --key-file ~/gateway.key --seeds 1,2,3
python3 -m rigbench harness --harness pi,claude --model my-model-local --only ws.repo_debug,ws.domain_move
```

- **Real workspaces.** Each attempt gets a fresh git repo with the task's files, and the harness works in it with its own
  tools. The `ws` tasks cover a test-failing repo, three planted bugs, a feature with backwards-compatible data, a
  package-wide rename, a crash traced across three logs, and three homelab incidents driven through a `labctl` script
  (a broken Caddyfile, a full disk where only some files are safe to delete, a domain move across proxy, DNS and app).
- **Graded on what's left behind.** Hidden tests run against a clean copy of the workspace with the original tests put
  back; homelab tasks read the files and `labctl`'s own log of restarts. Nothing the harness says is trusted except the
  final answer where a task asks for one.
- **Same measurements for every harness.** Each attempt talks to the gateway through its own metering proxy, which
  counts model requests, prompt / output / thinking / cached tokens and requested tool calls from the wire (OpenAI chat,
  OpenAI responses and Anthropic messages). The first request's prompt size is the harness's fixed overhead: its system
  prompt and tool definitions. Claude Code speaks Anthropic messages, which don't report thinking tokens separately.
- **Isolated.** Every harness runs with a throwaway HOME, so your own settings, skills, AGENTS.md, MCP servers and memory
  don't leak in, and it only ever sees a dummy key; the proxy adds the real one and pins the model so side calls
  (titles, summaries) use the model under test too. `--effort` asks every harness for the same reasoning effort; by
  default each uses its own.

Each harness gets its own run, `results/<harness>-<model>-<time>/`, with stdout, stderr, the workspace diff and every
model request under `artifacts/`. `report` and the dashboard compare them like any other runs; `--stamp` adds seeds to
an earlier set.

## Dashboard

```
python3 -m rigbench dashboard          # builds dashboard/data and opens http://127.0.0.1:8765/dashboard/
```

It opens on the **Report**, a one-page write-up of every complete run:

- The best overall score, and whether the runner-up's gap is real or inside the noise.
- Every run ranked by weighted score, one hue per model.
- A suite heatmap: darker is higher, and the best score in each suite is outlined. Click a cell to open those tasks
  in Compare.
- Strengths and things to watch for, per model, worked out from the data: suites where it leads or trails the field,
  tasks only it solves or that it fails while most others pass, truncations, seed-to-seed inconsistency, speed.
- Output tokens and total test time per run, the models and settings tested, and how it was graded.

The **Compare** tab is the detailed view. Pick up to six runs and a baseline. Each run keeps one colour in every
chart, and the bar under the header shows which is which and jumps between sections. Hover any mark for its numbers.
It shows:

- **Overall.** The runs ranked by weighted score (with the #hard score as a thin bar), and how many attempts got full
  marks, partial credit or zero.
- **Is it better?** The weighted-score difference against the baseline with the same paired bootstrap interval as
  `report`, and a plain verdict: better, worse, or no clear difference.
- **Quality vs speed.** Weighted score against median time per task, decode speed or thinking tokens. Your other full
  runs show in grey; click one to add it.
- **Scores by suite** as a dot plot (or the table), heaviest-weighted suites first.
- **Speed** as one small bar chart per measure (or the table), each with the change against the baseline.
- **Where the time goes.** Every attempt as a dot on a log scale, per run, with a box plot. Hollow dots lost points.
  Switch between wall time, thinking, output and decode speed; click a dot to open that attempt.
- **Every task as a heatmap.** The colour deepens with how far a task fell short, so failures stand out and a perfect
  score stays quiet. Filter to disagreements or imperfect tasks, search the grader's reasons, or switch the cells to the
  change against the baseline.
- **Every attempt.** Open a cell to read the answer, the thinking, the tool calls, the screenshot and the prompt for
  each seed, and to switch to another run's answer to the same task.

Graders can be wrong, so you can overrule them. On any attempt, mark the grader right or say it should have passed or
failed. Turn on **Apply my verdicts** and every score, interval and cell uses your verdicts instead. They're kept in
the browser. **Export verdicts** downloads them; commit the file as `reviews/verdicts.json` and the next build loads it
for everyone. The URL holds the selected runs and any open attempt, so a link takes someone straight to a failure.

`--build-only` writes the data without serving it. The page has no dependencies and no build step, and it follows your
system's light or dark setting.

## Adding a task

```python
from ..registry import Case, task

@task("code.my_task", "One-line title", tags=("personal",))
def my_task(rng):              # rng is seeded per (seed, task id)
    prompt = ...                # generate from rng when you can
    def grade(reply, trace, state):
        return score_between_0_and_1, "why"
    return Case([{"role": "user", "content": prompt}], grade)
```

For tool use, give the `Case` `tools=[...]`, a `handler(name, args, state)` that simulates the world, `max_turns`, and a
`state` dict the grader reads afterwards.

## Results so far

Write-ups of each comparison live in [`docs/`](docs/). All runs are on an RTX 5070 Ti 16 GB with Basalt.

| Date | Question | Answer |
|---|---|---|
| 2026-12-12 | [Swift Qwen4-35B-A3B: NVFP4 vs MXFP8](docs/2026-12-12-swift-nvfp4-vs-mxfp8.md) | Keep NVFP4: same scores, 2-3x faster |
| 2026-12-13 | [KV cache int8 vs nvfp4, and a 64K thinking budget](docs/2026-12-13-kv-int8-vs-nvfp4.md) | Keep `kv int8` (+1.9 pts, not significant, ~5% slower); a bigger thinking budget doesn't help |
| 2026-12-13 | [Swift vs Qwen4 Unbound 1.4](docs/2026-12-13-swift-vs-unbound.md) | A tie (+0.5 pts for Unbound); Swift is stronger on hard code, Unbound on agentic tasks and speed |
| 2026-12-14 | [Swift 1.5 Flash-Next IQ3_S vs Swift Qwen4 NVFP4](docs/2026-12-14-swift15-iq3s-vs-swift-nvfp4.md) | A tie (+0.6 pts for the flash quant, not significant); flash decodes ~2.7x slower, so keep Swift Qwen4 NVFP4 |
| 2026-12-19 | [Mistral 5 Nano Preview MXFP4 vs the Qwen4 models](docs/2026-12-19-mistral5-nano-vs-qwen.md) | Mistral is best so far (+5.1 to +5.7 pts, significant), led by creative and shell, but ~5x slower per task; a 64K output cap adds +3.2 pts on hard tasks (not significant) |

## License

MIT
