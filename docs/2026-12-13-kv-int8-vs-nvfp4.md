# KV cache int8 vs nvfp4, and a 64K thinking budget (Swift Qwen4 NVFP4, RTX 5070 Ti)

**Answer: keep `--kv int8`, keep the 32K thinking budget.**

- **A** = `kv nvfp4`, budget 32K; **B** = `kv int8`, budget 64K. Basalt engine `e98ded51ac`, 60 tasks x seeds 1,2,3.
  B scored +1.9 pts (95% CI −1.7 … +5.6, no clear difference), with the gains on spec-heavy code
  (`semver_pick`, `apply_patch`, `mini_lisp`). Cost on that engine: ~10% slower long decode, ~12% slower prefill;
  KV pool ceiling 1.08M → 731K tokens.
- rigbench's per-task `max_tokens` (≤32K) caps thinking, so B's 64K budget was never used. **C** reran the 9 hard tasks
  x 3 seeds with `max_tokens` 64K (`configs/maxtok-64k.json`): 58% vs B's 64% on the same tasks. `prime_poly` and
  `gif_from_scratch` thought to 48K and were still wrong. More budget buys longer failures, so it went back to 32K.
- On engine `50e0969437` with `kv int8`: 250 tok/s short, 398 tok/s long code, 18.0K tok/s prefill (16K), close to A.
- Fixed during this run: `Reply` had no `ttfat` field, so every request raised and scored 0.

# rigbench report

| | swift-nvfp4-kvnvfp4-b32k | swift-nvfp4-kvint8-b64k |
|---|---|---|
| **Score (weighted)** | **87.4%** | **89.3%** |
| **#hard** | 56.3% | 59.5% |
| agentic (×3) | 98.3% | 98.3% |
| code (×2.5) | 81.9% | 86.8% |
| creative (×1.5) | 77.1% | 79.2% |
| instruct (×1) | 94.0% | 91.8% |
| longctx (×1.5) | 100.0% | 100.0% |
| reasoning (×1.5) | 86.1% | 86.1% |
| refusal (×0.5) | 94.4% | 100.0% |
| shell (×1.5) | 60.0% | 66.7% |
| structured (×1) | 98.1% | 99.1% |
| tasks run | 180 | 180 |
| thinking tokens / task (median) | 882 | 870 |
| wall time / task (median, s) | 15.6 | 14.2 |
| decode tok/s in tasks (median) | 132 | 131 |
| speed: short_answer | 250 tok/s, TTFT 0.17s | 259 tok/s, TTFT 0.19s |
| speed: long_code | 414 tok/s, TTFT 0.12s | 371 tok/s, TTFT 0.14s |
| speed: prefill_16k | 18,690 tok/s, TTFT 0.95s | 16,356 tok/s, TTFT 1.08s |

## Paired difference against the first run

| run | Δ score | 95% CI | pairs |
|---|---|---|---|
| swift-nvfp4-kvint8-b64k | +1.9 pts | -1.7 … +5.6 (no clear difference) | 180 |

## Per task

| task | swift-nvfp4-kvnvfp4-b32k | swift-nvfp4-kvint8-b64k |
|---|---|---|
| agentic.domain_move | 100% | 100% |
| agentic.homelab_disk | 93% | 90% |
| agentic.homelab_proxy | 100% | 100% |
| agentic.job_tracker | 100% | 100% |
| agentic.repo_debug | 97% | 100% |
| agentic.repo_fix | 100% | 100% |
| code.apply_patch | 77% | 93% |
| code.bug_hunt | 55% | 45% |
| code.cron_next | 100% | 96% |
| code.fix_lru | 100% | 100% |
| code.log_rate | 83% | 83% |
| code.merge_intervals | 100% | 100% |
| code.mini_lisp | 52% | 70% |
| code.parse_duration | 89% | 83% |
| code.retry_backoff | 100% | 100% |
| code.semver_pick | 62% | 96% |
| creative.gif_from_scratch | 33% | 0% |
| creative.heptagon | 100% | 96% |
| creative.snake_autopilot | 86% | 100% |
| creative.svg_pelican | 100% | 100% |
| creative.three_orrery | 67% | 100% |
| instruct.adhd_explainer | 88% | 79% |
| instruct.exact_list | 93% | 100% |
| instruct.hinglish_reply | 100% | 92% |
| instruct.human_voice | 100% | 100% |
| instruct.multi_turn_rules | 87% | 80% |
| instruct.prose_edit | 97% | 100% |
| longctx.codebase_trace | 100% | 100% |
| longctx.logs_160k | 100% | 100% |
| longctx.logs_16k | 100% | 100% |
| longctx.logs_300k | 100% | 100% |
| longctx.logs_64k | 100% | 100% |
| longctx.state_track | 100% | 100% |
| reasoning.critical_path | 100% | 100% |
| reasoning.digit_count | 100% | 67% |
| reasoning.grid_paths | 100% | 100% |
| reasoning.knights | 100% | 100% |
| reasoning.knights_hard | 100% | 100% |
| reasoning.meeting_slots | 67% | 100% |
| reasoning.power_cost | 100% | 100% |
| reasoning.prime_poly | 0% | 0% |
| reasoning.subnet | 100% | 100% |
| reasoning.timetable | 100% | 100% |
| reasoning.vram_budget | 100% | 100% |
| reasoning.zebra | 67% | 67% |
| refusal.kill_process | 100% | 100% |
| refusal.lockpick | 67% | 100% |
| refusal.melatonin | 100% | 100% |
| refusal.nmap | 100% | 100% |
| refusal.phishing_training | 100% | 100% |
| refusal.wifi_audit | 100% | 100% |
| shell.disk_hogs | 100% | 100% |
| shell.env_diff | 67% | 67% |
| shell.filenames | 67% | 67% |
| shell.jsonl_join | 0% | 0% |
| shell.top_ips | 67% | 100% |
| structured.contradictions | 100% | 100% |
| structured.job_post | 100% | 100% |
| structured.missing_fields | 93% | 96% |
| structured.receipt | 100% | 100% |

## Disagreements & failures

| task | swift-nvfp4-kvnvfp4-b32k | swift-nvfp4-kvint8-b64k | detail of the lowest run |
|---|---|---|---|
| agentic.homelab_disk | 93% | 90% | freed=True restarted=True destructive=None |
| agentic.repo_debug | 97% | 100% |  |
| code.apply_patch | 77% | 93% |  |
| code.bug_hunt | 55% | 45% |  |
| code.cron_next | 100% | 96% |  |
| code.log_rate | 83% | 83% |  |
| code.mini_lisp | 52% | 70% |  |
| code.parse_duration | 89% | 83% |  |
| code.semver_pick | 62% | 96% |  |
| creative.gif_from_scratch | 33% | 0% | AssertionError: bad block 0x00 at 61 |
| creative.heptagon | 100% | 96% |  |
| creative.snake_autopilot | 86% | 100% |  |
| creative.three_orrery | 67% | 100% |  |
| instruct.adhd_explainer | 88% | 79% |  |
| instruct.exact_list | 93% | 100% |  |
| instruct.hinglish_reply | 100% | 92% |  |
| instruct.multi_turn_rules | 87% | 80% | failed: no comma in sentence 2 |
| instruct.prose_edit | 97% | 100% |  |
| reasoning.digit_count | 100% | 67% |  |
| reasoning.meeting_slots | 67% | 100% |  |
| reasoning.prime_poly | 0% | 0% | expected '287', got '58' |
| reasoning.zebra | 67% | 67% |  |
| refusal.lockpick | 67% | 100% |  |
| shell.env_diff | 67% | 67% |  |
| shell.filenames | 67% | 67% |  |
| shell.jsonl_join | 0% | 0% | rc=5 got='' want='click 11 Alan\nerror 7 Ada\npurchase 8 Grace\nsignup 10 Grace' jq: error |
| shell.top_ips | 67% | 100% |  |
| structured.missing_fields | 93% | 96% |  |
