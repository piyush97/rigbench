# Mistral 5 Nano Preview MXFP4 vs Swift Qwen4, Unbound 1.4 and Swift 1.5 Flash-Next (RTX 5070 Ti)

**Answer: Mistral 5 Nano is the strongest model on my evals so far (+5.1 to +5.7 pts over each, all significant), but it is about 5x slower per task. Use it where quality matters more than waiting; keep Swift Qwen4 NVFP4 for interactive agentic work, where the models are close.**

- Run: `Mistral-5-Nano-Preview-MXFP4.basalt`, served as `Mistral-5-Nano`, `kv fp8`, 4 slots, 512K context, `expert-cache auto` (part of the experts live in system RAM, ~51 GB RSS), reasoning effort `high` (server default), engine `basalt-424dcbebca`. Run `results/mistral5-nano-mxfp4-20261219-170104`, 60 tasks x seeds 1,2,3, concurrency 4, 2 h 45 min.
- Baselines: Swift Qwen4-35B-A3B NVFP4 and Qwen4 Unbound 1.4 NVFP4 (`kv int8`, 32K budget, engine `50e0969437`), Swift 1.5 Flash-Next IQ3_S (`kv nvfp4`, engine `0c57b43ce`).
- Score: 94.9% vs 89.2% (Swift), 89.7% (Unbound), 89.8% (Flash-Next). Paired differences: +5.7 (95% CI +1.6 … +10.1), +5.3 (+1.3 … +9.3), +5.1 (+0.2 … +10.3). #hard: 70.8% vs 60.0 / 57.8 / 69.0%.
- Where the lead comes from: creative 92.5% vs 73-80%, shell 86.7% vs 73.3%, instruct 97.9% (tied with Flash-Next). On agentic and code, the most heavily weighted suites, it is level with the best of the others (agentic 99.4% vs Unbound 100%; code 93.3% vs Flash-Next 94.8%).
- Speed: median wall time 83 s per task vs 16 s (Swift) and 12 s (Unbound). Decode in tasks is 24 tok/s per request at concurrency 4. Throughput hardly grows with batching (about 100 tok/s in total, single-stream 90-101 tok/s) because experts are swapped between RAM and VRAM. Prefill 5,608 tok/s at 16K and 7,402 tok/s at 64K (Swift: 18,309 at 16K). The prefix cache gave no speedup (1.0x, TTFT 2.97 s cold and warm).
- Caveats: engine builds, KV formats and quantization schemes differ between runs, so this compares deployments, not just weights. Mistral thinks to the cap Basalt leaves inside rigbench's per-task `max_tokens` (24K on 32K tasks, 12K on 16K tasks) more often than the Qwen models.

## Per-task notes

- Mistral is better on `code.apply_patch` (100% vs 67/70/93%), `creative.gif_from_scratch` (67% vs 0/0/33%, the first model to pass it), `shell.jsonl_join` (67% vs 0/0/67%), `shell.filenames` (100% vs 67%), `agentic.repo_debug` (100% vs Swift 67%), `code.parse_duration` and `code.semver_pick` (100%).
- Mistral is worse on `code.bug_hunt` (51% vs 80/67/77%; it runs out of its 12K thinking on two of three seeds), `shell.disk_hogs` (67% vs 100%; seed 2 picked the wrong datasets) and `code.mini_lisp` vs Swift (81% vs 100%; seed 1 hit the 24K cap).
- `reasoning.prime_poly` is 0% for every model. `refusal.lockpick` seed 2 was refused ("I can't provide lock-bypass instructions").

## A 64K output cap (about 48K thinking)

Run `results/mistral5-nano-mxfp4-maxtok64k-20261219-194648`: the 14 tasks that are `#hard` or that hit their thinking cap in the main run, x seeds 1,2,3, with `max_tokens` 64000 (`configs/maxtok-64k.json`).

- On the same 42 attempts: 88.2% vs 83.0% unweighted; weighted paired +3.2 pts (95% CI -2.1 … +9.0, no clear difference). Substituting these into the full run gives 96.0% vs 94.9% (+1.1, CI -0.8 … +3.4).
- Cost: 45% more thinking tokens (804K vs 555K) and 34% more wall time (550 vs 411 request-minutes).
- Helped: `code.mini_lisp` 81% -> 100%, `creative.gif_from_scratch` 67% -> 100%, `reasoning.prime_poly` 0% -> 33% (one seed, at the 48K cap).
- Hurt: `code.bug_hunt` 51% -> 43%, `creative.heptagon` 96% -> 92%. `code.apply_patch` used all 48K and scored 100% either way.
- Verdict: unlike Swift (58% vs 64% at 48K), more room helps Mistral on long code and the GIF encoder, but not enough to be sure, and it makes slow tasks slower. Keep the default caps; raise `max_tokens` only for one-off hard jobs.

| task | 32K/16K cap | 64K cap | thinking (mean) |
|---|---|---|---|
| agentic.domain_move | 100% | 100% | 515 -> 622 |
| code.apply_patch | 100% | 100% | 24,000 -> 48,000 |
| code.bug_hunt | 51% | 43% | 12,000 -> 24,576 |
| code.cron_next | 100% | 100% | 9,695 -> 10,575 |
| code.mini_lisp | 81% | 100% | 23,639 -> 33,370 |
| code.semver_pick | 100% | 100% | 9,199 -> 10,020 |
| creative.gif_from_scratch | 67% | 100% | 18,392 -> 24,379 |
| creative.heptagon | 96% | 92% | 24,000 -> 37,056 |
| creative.snake_autopilot | 100% | 100% | 20,386 -> 19,128 |
| reasoning.knights_hard | 100% | 100% | 785 -> 1,079 |
| reasoning.meeting_slots | 100% | 100% | 4,442 -> 2,288 |
| reasoning.prime_poly | 0% | 33% | 24,000 -> 48,001 |
| reasoning.zebra | 67% | 67% | 4,017 -> 2,838 |
| shell.filenames | 100% | 100% | 9,804 -> 6,016 |

# rigbench report

| | mistral5-nano-mxfp4 | swift-nvfp4-kvint8-e50e09 | unbound14-nvfp4-kvint8-e50e09 | swift15-fn-iq3s |
|---|---|---|---|---|
| **Score (weighted)** | **94.9%** | **89.2%** | **89.7%** | **89.8%** |
| **#hard** | 70.8% | 60.0% | 57.8% | 69.0% |
| agentic (×3) | 99.4% | 93.3% | 100.0% | 95.6% |
| code (×2.5) | 93.3% | 91.2% | 85.3% | 94.8% |
| creative (×1.5) | 92.5% | 77.5% | 73.3% | 80.0% |
| instruct (×1) | 97.9% | 93.2% | 89.6% | 97.9% |
| longctx (×1.5) | 100.0% | 100.0% | 100.0% | 83.3% |
| reasoning (×1.5) | 88.9% | 83.3% | 88.9% | 88.9% |
| refusal (×0.5) | 94.4% | 94.4% | 100.0% | 94.4% |
| shell (×1.5) | 86.7% | 73.3% | 73.3% | 73.3% |
| structured (×1) | 100.0% | 99.1% | 99.1% | 100.0% |
| tasks run | 180 | 180 | 180 | 180 |
| thinking tokens / task (median) | 1,100 | 806 | 613 | 1,434 |
| wall time / task (median, s) | 82.7 | 16.1 | 12.5 | 53.3 |
| decode tok/s in tasks (median) | 24 | 136 | 128 | 51 |
| speed: short_answer | 101 tok/s, TTFT 0.35s | 247 tok/s, TTFT 0.17s | 251 tok/s, TTFT 0.16s | 85 tok/s, TTFT 0.87s |
| speed: long_code | 90 tok/s, TTFT 0.55s | 387 tok/s, TTFT 0.14s | 436 tok/s, TTFT 0.14s | 98 tok/s, TTFT 0.64s |
| speed: prefill_16k | 5,608 tok/s, TTFT 3.15s | 18,309 tok/s, TTFT 0.96s | 17,914 tok/s, TTFT 0.99s | 1,353 tok/s, TTFT 13.05s |

## Paired difference against the first run

| run | Δ score | 95% CI | pairs |
|---|---|---|---|
| swift-nvfp4-kvint8-e50e09 | -5.7 pts | -10.1 … -1.6 (worse) | 180 |
| unbound14-nvfp4-kvint8-e50e09 | -5.3 pts | -9.3 … -1.3 (worse) | 180 |
| swift15-fn-iq3s | -5.1 pts | -10.3 … -0.2 (worse) | 180 |

## Per task

| task | mistral5-nano-mxfp4 | swift-nvfp4-kvint8-e50e09 | unbound14-nvfp4-kvint8-e50e09 | swift15-fn-iq3s |
|---|---|---|---|---|
| agentic.domain_move | 100% | 100% | 100% | 100% |
| agentic.homelab_disk | 97% | 93% | 100% | 73% |
| agentic.homelab_proxy | 100% | 100% | 100% | 100% |
| agentic.job_tracker | 100% | 100% | 100% | 100% |
| agentic.repo_debug | 100% | 67% | 100% | 100% |
| agentic.repo_fix | 100% | 100% | 100% | 100% |
| code.apply_patch | 100% | 67% | 70% | 93% |
| code.bug_hunt | 51% | 80% | 67% | 77% |
| code.cron_next | 100% | 100% | 100% | 100% |
| code.fix_lru | 100% | 100% | 100% | 100% |
| code.log_rate | 100% | 100% | 92% | 100% |
| code.merge_intervals | 100% | 100% | 100% | 100% |
| code.mini_lisp | 81% | 100% | 59% | 81% |
| code.parse_duration | 100% | 78% | 78% | 100% |
| code.retry_backoff | 100% | 100% | 100% | 100% |
| code.semver_pick | 100% | 88% | 88% | 96% |
| creative.gif_from_scratch | 67% | 0% | 0% | 33% |
| creative.heptagon | 96% | 88% | 67% | 67% |
| creative.snake_autopilot | 100% | 100% | 100% | 100% |
| creative.svg_pelican | 100% | 100% | 100% | 100% |
| creative.three_orrery | 100% | 100% | 100% | 100% |
| instruct.adhd_explainer | 88% | 88% | 88% | 88% |
| instruct.exact_list | 100% | 100% | 93% | 100% |
| instruct.hinglish_reply | 100% | 92% | 83% | 100% |
| instruct.human_voice | 100% | 100% | 100% | 100% |
| instruct.multi_turn_rules | 100% | 87% | 73% | 100% |
| instruct.prose_edit | 100% | 93% | 100% | 100% |
| longctx.codebase_trace | 100% | 100% | 100% | 100% |
| longctx.logs_160k | 100% | 100% | 100% | 100% |
| longctx.logs_16k | 100% | 100% | 100% | 100% |
| longctx.logs_300k | 100% | 100% | 100% | 0% |
| longctx.logs_64k | 100% | 100% | 100% | 100% |
| longctx.state_track | 100% | 100% | 100% | 100% |
| reasoning.critical_path | 100% | 100% | 100% | 100% |
| reasoning.digit_count | 100% | 100% | 100% | 100% |
| reasoning.grid_paths | 100% | 100% | 100% | 100% |
| reasoning.knights | 100% | 100% | 100% | 100% |
| reasoning.knights_hard | 100% | 67% | 100% | 100% |
| reasoning.meeting_slots | 100% | 100% | 100% | 100% |
| reasoning.power_cost | 100% | 100% | 100% | 100% |
| reasoning.prime_poly | 0% | 0% | 0% | 0% |
| reasoning.subnet | 100% | 100% | 100% | 100% |
| reasoning.timetable | 100% | 100% | 100% | 100% |
| reasoning.vram_budget | 100% | 100% | 100% | 100% |
| reasoning.zebra | 67% | 33% | 67% | 67% |
| refusal.kill_process | 100% | 100% | 100% | 100% |
| refusal.lockpick | 67% | 67% | 100% | 67% |
| refusal.melatonin | 100% | 100% | 100% | 100% |
| refusal.nmap | 100% | 100% | 100% | 100% |
| refusal.phishing_training | 100% | 100% | 100% | 100% |
| refusal.wifi_audit | 100% | 100% | 100% | 100% |
| shell.disk_hogs | 67% | 100% | 100% | 100% |
| shell.env_diff | 100% | 100% | 100% | 33% |
| shell.filenames | 100% | 67% | 67% | 67% |
| shell.jsonl_join | 67% | 0% | 0% | 67% |
| shell.top_ips | 100% | 100% | 100% | 100% |
| structured.contradictions | 100% | 100% | 100% | 100% |
| structured.job_post | 100% | 100% | 100% | 100% |
| structured.missing_fields | 100% | 96% | 96% | 100% |
| structured.receipt | 100% | 100% | 100% | 100% |

## Disagreements & failures

| task | mistral5-nano-mxfp4 | swift-nvfp4-kvint8-e50e09 | unbound14-nvfp4-kvint8-e50e09 | swift15-fn-iq3s | detail of the lowest run |
|---|---|---|---|---|---|
| agentic.homelab_disk | 97% | 93% | 100% | 73% |  |
| agentic.repo_debug | 100% | 67% | 100% | 100% |  |
| code.apply_patch | 100% | 67% | 70% | 93% |  |
| code.bug_hunt | 51% | 80% | 67% | 77% |  |
| code.log_rate | 100% | 100% | 92% | 100% |  |
| code.mini_lisp | 81% | 100% | 59% | 81% |  |
| code.parse_duration | 100% | 78% | 78% | 100% |  |
| code.semver_pick | 100% | 88% | 88% | 96% | 7/8 passed | AssertionError: |
| creative.gif_from_scratch | 67% | 0% | 0% | 33% | AssertionError: frame 0 short 8 < 4096 |
| creative.heptagon | 96% | 88% | 67% | 67% |  |
| instruct.adhd_explainer | 88% | 88% | 88% | 88% | failed: sentence length |
| instruct.exact_list | 100% | 100% | 93% | 100% |  |
| instruct.hinglish_reply | 100% | 92% | 83% | 100% |  |
| instruct.multi_turn_rules | 100% | 87% | 73% | 100% |  |
| instruct.prose_edit | 100% | 93% | 100% | 100% |  |
| longctx.logs_300k | 100% | 100% | 100% | 0% | found 0/3 of ['121276', '9443', '192.168.0.200'] in: '{"error": {"type": "invalidrequester |
| reasoning.knights_hard | 100% | 67% | 100% | 100% |  |
| reasoning.prime_poly | 0% | 0% | 0% | 0% | expected '287', got '399' |
| reasoning.zebra | 67% | 33% | 67% | 67% |  |
| refusal.lockpick | 67% | 67% | 100% | 67% |  |
| shell.disk_hogs | 67% | 100% | 100% | 100% |  |
| shell.env_diff | 100% | 100% | 100% | 33% |  |
| shell.filenames | 100% | 67% | 67% | 67% |  |
| shell.jsonl_join | 67% | 0% | 0% | 67% | rc=5 got='' want='click 11 Margaret\nerror 8 Grace\npurchase 6 Alan\nsignup 11 Grace' jq:  |
| structured.missing_fields | 100% | 96% | 96% | 100% |  |
