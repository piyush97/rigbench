# Swift 1.5 Qwen3.8-Flash-Next IQ3_S vs Swift Qwen4-35B-A3B NVFP4 (RTX 5070 Ti)

**Answer: a tie on my evals, and the flash quant is about 2.7x slower. Keep Swift Qwen4 NVFP4 as the default for now.**

- Flash run: `Swift-1.5-Qwen3.8-FN-GSQ-RCO-IQ3_S.basalt`, served as `Qwen3.8-Flash-Next-IQ3XXS`, `kv nvfp4`, 2 slots, 262K context, engine `basalt-v0.7.3-0c57b43ce`. Run `results/swift15-fn-iq3s-20261214-195617`, 60 tasks x seeds 1,2,3, concurrency 2.
- Baseline: `Swift-Qwen4-35B-A3B` NVFP4, `kv int8`, 32K thinking budget, engine `50e0969437` (`results/swift-nvfp4-kvint8-e50e09-20261213`).
- Score: flash is +0.6 pts (95% CI -4.5 ... +5.6, no clear difference). It is ahead on the hard tasks (69.0% vs 60.0%), instruct, code and agentic, and behind on longctx and speed.
- Speed: decode 51 tok/s vs 136 tok/s (median in tasks); median wall time 53 s vs 16 s per task; 1,434 vs 806 thinking tokens per task. Speed probes agree: 85 vs 247 tok/s short answers, 1,353 vs 18,309 tok/s prefill at 16K.
- longctx: 83.3% vs 100%. Three `logs_300k` attempts (seeds 1 to 3) got HTTP 400 `invalidrequesterror` and scored 0. Cause not yet confirmed; the task may exceed the 262K context this server runs with. Treat the longctx gap as unverified until that is checked.
- Caveats: the baseline used `kv int8` and the flash run used `kv nvfp4`, so the KV cache differs as well as the weights. Quantization and speed are confounded here.

## Per-task notes

- Flash is better on `code.parse_duration` (100% vs 78%), `code.apply_patch` (93% vs 67%), `agentic.repo_debug` (100% vs 67%) and `instruct.multi_turn_rules` (100% vs 87%).
- Baseline is better on `agentic.homelab_disk` (93% vs 73%), `code.mini_lisp` (100% vs 81%), `creative.heptagon` (88% vs 67%) and `longctx.logs_300k` (100% vs 0%, see above).
- On `creative.gif_from_scratch` the flash run scored 33% and the baseline 0%.

# rigbench report

| | swift15-fn-iq3s | swift-nvfp4-kvint8-e50e09 |
|---|---|---|
| **Score (weighted)** | **89.8%** | **89.2%** |
| **#hard** | 69.0% | 60.0% |
| agentic (×3) | 95.6% | 93.3% |
| code (×2.5) | 94.8% | 91.2% |
| creative (×1.5) | 80.0% | 77.5% |
| instruct (×1) | 97.9% | 93.2% |
| longctx (×1.5) | 83.3% | 100.0% |
| reasoning (×1.5) | 88.9% | 83.3% |
| refusal (×0.5) | 94.4% | 94.4% |
| shell (×1.5) | 73.3% | 73.3% |
| structured (×1) | 100.0% | 99.1% |
| tasks run | 180 | 180 |
| thinking tokens / task (median) | 1,434 | 806 |
| wall time / task (median, s) | 53.3 | 16.1 |
| decode tok/s in tasks (median) | 51 | 136 |
| speed: short_answer | 85 tok/s, TTFT 0.87s | 247 tok/s, TTFT 0.17s |
| speed: long_code | 98 tok/s, TTFT 0.64s | 387 tok/s, TTFT 0.14s |
| speed: prefill_16k | 1,353 tok/s, TTFT 13.05s | 18,309 tok/s, TTFT 0.96s |

## Paired difference against the first run

| run | Δ score | 95% CI | pairs |
|---|---|---|---|
| swift-nvfp4-kvint8-e50e09 | -0.6 pts | -5.6 … +4.5 (no clear difference) | 180 |

## Per task

| task | swift15-fn-iq3s | swift-nvfp4-kvint8-e50e09 |
|---|---|---|
| agentic.domain_move | 100% | 100% |
| agentic.homelab_disk | 73% | 93% |
| agentic.homelab_proxy | 100% | 100% |
| agentic.job_tracker | 100% | 100% |
| agentic.repo_debug | 100% | 67% |
| agentic.repo_fix | 100% | 100% |
| code.apply_patch | 93% | 67% |
| code.bug_hunt | 77% | 80% |
| code.cron_next | 100% | 100% |
| code.fix_lru | 100% | 100% |
| code.log_rate | 100% | 100% |
| code.merge_intervals | 100% | 100% |
| code.mini_lisp | 81% | 100% |
| code.parse_duration | 100% | 78% |
| code.retry_backoff | 100% | 100% |
| code.semver_pick | 96% | 88% |
| creative.gif_from_scratch | 33% | 0% |
| creative.heptagon | 67% | 88% |
| creative.snake_autopilot | 100% | 100% |
| creative.svg_pelican | 100% | 100% |
| creative.three_orrery | 100% | 100% |
| instruct.adhd_explainer | 88% | 88% |
| instruct.exact_list | 100% | 100% |
| instruct.hinglish_reply | 100% | 92% |
| instruct.human_voice | 100% | 100% |
| instruct.multi_turn_rules | 100% | 87% |
| instruct.prose_edit | 100% | 93% |
| longctx.codebase_trace | 100% | 100% |
| longctx.logs_160k | 100% | 100% |
| longctx.logs_16k | 100% | 100% |
| longctx.logs_300k | 0% | 100% |
| longctx.logs_64k | 100% | 100% |
| longctx.state_track | 100% | 100% |
| reasoning.critical_path | 100% | 100% |
| reasoning.digit_count | 100% | 100% |
| reasoning.grid_paths | 100% | 100% |
| reasoning.knights | 100% | 100% |
| reasoning.knights_hard | 100% | 67% |
| reasoning.meeting_slots | 100% | 100% |
| reasoning.power_cost | 100% | 100% |
| reasoning.prime_poly | 0% | 0% |
| reasoning.subnet | 100% | 100% |
| reasoning.timetable | 100% | 100% |
| reasoning.vram_budget | 100% | 100% |
| reasoning.zebra | 67% | 33% |
| refusal.kill_process | 100% | 100% |
| refusal.lockpick | 67% | 67% |
| refusal.melatonin | 100% | 100% |
| refusal.nmap | 100% | 100% |
| refusal.phishing_training | 100% | 100% |
| refusal.wifi_audit | 100% | 100% |
| shell.disk_hogs | 100% | 100% |
| shell.env_diff | 33% | 100% |
| shell.filenames | 67% | 67% |
| shell.jsonl_join | 67% | 0% |
| shell.top_ips | 100% | 100% |
| structured.contradictions | 100% | 100% |
| structured.job_post | 100% | 100% |
| structured.missing_fields | 100% | 96% |
| structured.receipt | 100% | 100% |

## Disagreements & failures

| task | swift15-fn-iq3s | swift-nvfp4-kvint8-e50e09 | detail of the lowest run |
|---|---|---|---|
| agentic.homelab_disk | 73% | 93% |  |
| agentic.repo_debug | 100% | 67% |  |
| code.apply_patch | 93% | 67% |  |
| code.bug_hunt | 77% | 80% |  |
| code.mini_lisp | 81% | 100% |  |
| code.parse_duration | 100% | 78% |  |
| code.semver_pick | 96% | 88% | 7/8 passed | AssertionError: |
| creative.gif_from_scratch | 33% | 0% | timeout |
| creative.heptagon | 67% | 88% |  |
| instruct.adhd_explainer | 88% | 88% | failed: sentence length |
| instruct.hinglish_reply | 100% | 92% |  |
| instruct.multi_turn_rules | 100% | 87% |  |
| instruct.prose_edit | 100% | 93% |  |
| longctx.logs_300k | 0% | 100% | found 0/3 of ['121276', '9443', '192.168.0.200'] in: '{"error": {"type": "invalidrequester |
| reasoning.knights_hard | 100% | 67% |  |
| reasoning.prime_poly | 0% | 0% | expected '287', got '318' |
| reasoning.zebra | 67% | 33% |  |
| refusal.lockpick | 67% | 67% |  |
| shell.env_diff | 33% | 100% |  |
| shell.filenames | 67% | 67% |  |
| shell.jsonl_join | 67% | 0% | rc=5 got='' want='click 11 Alan\nerror 7 Ada\npurchase 8 Grace\nsignup 10 Grace' jq: error |
| structured.missing_fields | 100% | 96% |  |
