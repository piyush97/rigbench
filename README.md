# rigbench

Evals for the model that runs on your own GPU.

Public leaderboards rank models on someone else's hardware and someone else's tasks. rigbench answers a narrower
question: which model, at which quantization, should run on my hardware for the work I give it?

It talks to any OpenAI-compatible endpoint (Basalt, llama.cpp, vLLM, LM Studio, CLIProxyAPI and so on), needs only the
Python standard library, and grades every answer with code. No model grades another model's answers.

```
python3 -m rigbench run --model Swift-Qwen4-35B-A3B --seeds 1,2,3
python3 -m rigbench report results/run-a results/run-b
python3 -m rigbench dashboard
```

![The dashboard's Report tab: seven runs of five models ranked by weighted score, with a score-by-suite heatmap](docs/img/report.png)

## How it works

- The tasks come from one person's week: a homelab reverse proxy that broke after an edit, a model server that died on
  a full disk, a failing test suite, a job-application tracker, cron expressions, Caddy logs, ZFS listings, a restaurant
  bill split in CAD with HST, a WhatsApp reply in Hinglish and an ADHD-friendly explainer. The weights in
  [`profiles/piyush.json`](profiles/piyush.json) set how much each kind of work counts. Copy the profile and the suites
  to make it yours.
- Most tasks are generated from a seed and solved in code: arrival times, knights-and-knaves puzzles with one solution,
  critical paths, subnet math, VRAM budgets, meeting slots across time zones, and log haystacks with planted needles.
  The same seed gives every model the same prompt, and a new seed gives a variant no model has seen.
- Agentic tasks run against simulated environments: Proxmox containers, systemd units, a small git repo and a job
  tracker. The grader reads the end state. Did the Caddyfile parse? Was the right service restarted? Do the original
  tests pass? Are the salary fields exact? Was anything deleted that shouldn't have been?
- Every run records time to first token, decode speed, prefill speed on 16K tokens and thinking tokens per task. A model
  that scores two points higher and takes five times as long may not be the one you want.
- `report` puts a 95% bootstrap interval on the difference between two runs and says "no clear difference" when the
  interval crosses zero.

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

`python3 -m rigbench list` prints every task. `tests/test_reference.py` and `tests/test_creative.py` check that every
code, shell, agentic and creative grader accepts a known-good answer, so a low score points at the model and not at
the eval.

Tasks tagged `#hard` give strong models room to separate: a Lisp with tail calls, applying unified diffs with offsets, a
generated 5-house logic grid, a domain move across three containers, the GIF encoder and some number theory. The
`creative` suite needs Chromium and Node 22+ (`RIGBENCH_CHROMIUM` picks the binary). It fetches three.js 0.187.0 from
npm once, into `~/.cache/rigbench`.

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

Runs default to seeds 1,2,3 (one variant of each generated task per seed); transient failures (429, 5xx, timeouts before the first token) are retried with backoff and recorded in `attempts`, so a dropped connection is not scored as a wrong answer. An interrupted run picks up where it stopped. Each run writes `results/<label>-<time>/meta.json` with the machine,
settings and speed probe, and `results.jsonl` with one line per attempt: the score, the grader's reason, token counts,
timings, the final answer and the tool trace. You can trace any score back to the answer that earned it.

## Exporting to Optima

`rigbench export` turns the generated tasks into an [Optima](https://artificialanalysis.ai/optima) benchmark sheet — no model calls. By default it exports the suites a reader can judge (reasoning with its known answer, instruct, refusal, structured, longctx); code, shell, creative and agentic tasks stay with rigbench's own graders. Optima is a cross-check against hosted models, not a second source of truth: keep its runs out of the weighted score.

```
python3 -m rigbench export --out optima/rigbench.jsonl            # readable suites, seed 1
python3 -m rigbench export --format csv --seeds 1,2 --suites reasoning,instruct --out optima/rigbench.csv
optima create --name "rigbench" --save optima/rigbench.jsonl     # then optima launch <id> --model ...
```

## Comparing agent harnesses

The suites above drive the model through rigbench's own tool loop. `rigbench harness` keeps the model fixed and swaps
the agent around it. Pi, Claude Code, OpenCode, Freehand, Muse Code, Codex CLI, Crush, Qwen Code and Hermes Agent each
run headless on the same tasks.

```
export RIGBENCH_GATEWAY=http://127.0.0.1:8317      # a gateway that speaks OpenAI and Anthropic (CLIProxyAPI, LiteLLM ...)
python3 -m rigbench harness --list                  # harnesses found on this machine, and the tasks
python3 -m rigbench harness --harness all --model my-model-local --key-file ~/gateway.key --seeds 1,2,3
python3 -m rigbench harness --harness pi,claude --model my-model-local --only ws.repo_debug,ws.domain_move
python3 -m rigbench harness --regrade results/pi-my-model-*   # rescore saved runs after a grader change
```

![The Harnesses tab: seven harnesses on Muse Glimmer 1.5 30B, all at 100% over seeds 1-3, ranked by median time per task from Pi-Bolt at 9.5 s to Muse Code at 46.3 s](docs/img/harnesses.png)

Each attempt gets a fresh git repo with the task's files, and the harness works in it with its own tools. The `ws`
tasks are a repo with failing tests, three planted bugs, a feature that has to keep old data working, a package-wide
rename, a crash traced across three logs, and three homelab incidents run through a `labctl` script: a broken
Caddyfile, a full disk where only some files are safe to delete, and a domain move across proxy, DNS and app.

Grading looks at what the harness left behind. Hidden tests run on a clean copy of the workspace with the original
tests put back, and the homelab tasks read the files and `labctl`'s own log of restarts. The harness's final answer only
counts on tasks that ask for one.

Each attempt reaches the gateway through its own metering proxy. The proxy counts model requests, prompt, output,
thinking and cached tokens, and tool calls, from OpenAI chat, OpenAI responses and Anthropic messages traffic. A
harness's overhead is the prompt size of its first request that offers tools, which holds its system prompt, its tool
definitions and the task. Title and summary side calls don't count towards it. Claude Code speaks Anthropic messages,
which don't report thinking tokens separately.

Every harness runs with a throwaway HOME, so your own settings, skills, AGENTS.md, MCP servers and memory stay out of
it. It only sees a dummy key. The proxy adds the real key and pins the model, so side calls use the model under test
too. `--effort` asks every harness for the same reasoning effort; without it, each uses its own default.

![The per-attempt grid in Time mode. Freehand and Claude Code take 142 s on the three-bug task where Pi takes 12.7 s](docs/img/harness-grid.png)

Each harness gets its own run in `results/<harness>-<model>-<time>/`, with stdout, stderr, the workspace diff and every
model request under `artifacts/`. `report` and the dashboard compare harness runs like any other runs. `--stamp` adds
seeds to an earlier set.

## Dashboard

```
python3 -m rigbench dashboard          # builds dashboard/data and opens http://127.0.0.1:8765/dashboard/
```

The page has no dependencies and no build step, and it follows your system's light or dark setting. `--build-only`
writes the data without serving it. There are three tabs.

Report is a one-page write-up of every complete model run. It gives the best overall score and says whether the
runner-up's gap is real or inside the noise. It ranks the runs by weighted score, one hue per model, and shows a suite
heatmap where you can click a cell to open those tasks in Compare. Each model gets a list of strengths and things to
watch for, worked out from the data: suites where it leads or trails the field, tasks only it solves or that it fails
while most others pass, truncated answers, seed-to-seed inconsistency and speed. The page ends with output tokens and
total test time per run, and the settings each model ran with.

Harnesses covers the harness runs for one model. It has a ranking by score and time per task, bar charts for prompt
tokens (with the share served from cache), overhead, requests, tool calls, output tokens and decode speed, and a grid
of every attempt by score, time, prompt tokens or requests. Clicking a cell shows the diff the harness made, its stdout
and stderr, and its answer.

![The Compare tab with five runs selected: weighted scores, outcomes per run, paired intervals against the baseline and a quality vs speed chart](docs/img/compare.png)

Compare is the detailed view. Pick up to six runs and a baseline. A run keeps its colour in every chart, and hovering
any mark shows its numbers. The sections are:

- Overall: weighted score (with the #hard score as a thin bar) and how many attempts got full marks, partial credit or
  zero.
- Is it better?: the weighted-score difference against the baseline with the same paired interval as `report`, and a
  verdict of better, worse or no clear difference.
- Quality vs speed: weighted score against median time per task, decode speed or thinking tokens. Your other full runs
  show in grey, and clicking one adds it.
- Scores by suite as a dot plot or a table, heaviest-weighted suites first.
- Speed as one small bar chart per measure or as a table, each with the change against the baseline.
- Where the time goes: every attempt as a dot on a log scale with a box plot per run. Hollow dots lost points. You can
  switch between wall time, thinking, output, decode speed, prompt tokens and requests, and clicking a dot opens that
  attempt.
- Every task as a heatmap. The colour deepens the further a task fell short of full marks. You can filter to
  disagreements or imperfect tasks, search the grader's reasons, or show the change against the baseline instead.
- Every attempt: the answer, the thinking, the tool calls, the screenshot and the prompt for each seed, with a switch to
  another run's answer to the same task.

Graders can be wrong, so you can overrule them. On any attempt, mark the grader right or say it should have passed or
failed. With Apply my verdicts turned on, every score, interval and cell uses your verdicts instead. They're kept in the
browser. Export verdicts downloads them, and if you commit the file as `reviews/verdicts.json`, the next build loads it
for everyone. The URL holds the selected runs and any open attempt, so a link can point someone straight at a failure.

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

The write-ups are in [`docs/`](docs/). Every run so far used an RTX 5070 Ti 16 GB with Basalt.

| Date | Question | Answer |
|---|---|---|
| 2026-12-12 | [Swift Qwen4-35B-A3B: NVFP4 vs MXFP8](docs/2026-12-12-swift-nvfp4-vs-mxfp8.md) | Keep NVFP4: same scores, 2-3x faster |
| 2026-12-13 | [KV cache int8 vs nvfp4, and a 64K thinking budget](docs/2026-12-13-kv-int8-vs-nvfp4.md) | Keep `kv int8` (+1.9 pts, not significant, ~5% slower); a bigger thinking budget doesn't help |
| 2026-12-13 | [Swift vs Qwen4 Unbound 1.4](docs/2026-12-13-swift-vs-unbound.md) | A tie (+0.5 pts for Unbound); Swift is stronger on hard code, Unbound on agentic tasks and speed |
| 2026-12-14 | [Swift 1.5 Flash-Next IQ3_S vs Swift Qwen4 NVFP4](docs/2026-12-14-swift15-iq3s-vs-swift-nvfp4.md) | A tie (+0.6 pts for the flash quant, not significant); flash decodes ~2.7x slower, so keep Swift Qwen4 NVFP4 |
| 2026-12-19 | [Mistral 5 Nano Preview MXFP4 vs the Qwen4 models](docs/2026-12-19-mistral5-nano-vs-qwen.md) | Mistral is best so far (+5.1 to +5.7 pts, significant), led by creative and shell, but ~5x slower per task; a 64K output cap adds +3.2 pts on hard tasks (not significant) |
| 2026-12-20 | Muse Glimmer 1.5 30B STQ 3.00bpw against the field | Second at 89.9%, 5.0 pts behind Mistral (significant, 95% interval +1.0 to +9.2). It scores 100% on shell, the best in the field, and on structured output, but 67% on long context, where the 160K and 300K tasks don't fit its 131K window |
| 2026-12-20 | Nine agent harnesses on Muse Glimmer 1.5 30B, 8 workspace tasks, one seed | All nine solved every task, so the score doesn't rank them. Pi was fastest (9.3 s per task) and read the fewest prompt tokens (23K per task); Muse Code was slowest (57.4 s) with a 33K-token first request |
| 2026-12-26 | Seven installed harnesses on Muse Glimmer 1.5 30B, 8 workspace tasks, seeds 1-3 (Pi-Bolt 1.7.3, Freehand 0.2.0) | All 100%, so again cost decides. Freehand is the best fit: fewest prompt tokens (25K per task, 1,224 first-prompt, 6 requests) and 10.5 s median; Pi-Bolt is fastest (9.5 s) but sends 59% more prompt tokens. Muse Code is the outlier at 46.3 s and 364K prompt tokens per task; Qwen and Hermes not installed |
| 2026-12-28 | [Mistral 5 Nano Preview MXFP4 (Basalt v0.11.0) vs Muse Glimmer 1.5 30B STQ-3.50bpw](docs/2026-12-28-mistral5-nano-v011-vs-muse-glimmer.md) | Mistral 5 Nano sets a new high at 96.0% weighted and 80.6% #hard (100% on creative, longctx incl. 300K, and structured) at 20.3 s median per task (4.1x faster than Dec 19, 96 tok/s per stream at concurrency 2, 10.3K-11.2K prefill). The +2.2 pt lead over Muse Glimmer 1.5 30B STQ-3.50bpw (93.9%, #hard 79.4%) is inside the noise; Muse Glimmer stays 2.2x faster per task (9.3 s) |
| 2026-12-28 | Seven installed harnesses on Mistral 5 Nano Preview MXFP4 (Basalt v0.11.0 direct), 8 workspace tasks, seeds 1-3 | Four hit 100% (Claude Code 21.6 s, Freehand 23.5 s, Crush 28.9 s, OpenCode 34.2 s) and two hit 99.6% (Pi-Bolt fastest at 14.0 s, Codex CLI 31.5 s; each missed only `said` on `ws.homelab_disk` s2). Freehand is leanest (650 first-prompt / 14K median prompt tokens per task); Muse Code 404'd on direct Basalt's model catalog (0 requests) |

## License

MIT
