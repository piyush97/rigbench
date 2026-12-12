# Swift Qwen4-35B-A3B: NVFP4 vs MXFP8 on an RTX 5070 Ti

**Question:** the 8-bit MXFP8 pack is measurably closer to the full-precision model than the 4-bit NVFP4 pack (Basalt's own KLD
suite puts the two recipes at about 0.039 vs 0.071 on base Qwen4). Is that worth it on a 16 GB card?

**Answer: no. Keep NVFP4.** On this rig the two packs score the same on my evals within noise, and NVFP4 is 2-3x faster.

## Setup

- RTX 5070 Ti 16 GB, 62 GB RAM, Basalt engine `9d230c2cb3`, `--kv nvfp4`, 512K context, 5 slots, reasoning effort `xhigh`.
- Packs: [`Swift-Qwen4-35B-A3B-NVFP4.basalt`](https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B-Basalt/blob/main/Swift-Qwen4-35B-A3B-NVFP4.basalt)
  (34 GB) and [`Swift-Qwen4-35B-A3B-MXFP8.basalt`](https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B-Basalt/blob/main/Swift-Qwen4-35B-A3B-MXFP8.basalt) (62 GB).
  Neither put experts on the SSD; MXFP8 kept 22.6 GiB of experts in RAM against NVFP4's 8.4 GiB.
- rigbench 0.1, 40 tasks x seeds 1, 2, 3 = 120 attempts per pack, 4 requests at a time. Speed probes are single requests with
  thinking off, measured twice per pack with a fresh prompt prefix each time.

## Results

| | swift-qwen4-nvfp4 | swift-qwen4-mxfp8 |
|---|---|---|
| **Score (weighted)** | **93.7%** | **91.3%** |
| agentic (×3) | 94.2% | 93.3% |
| code (×2.5) | 85.7% | 81.0% |
| instruct (×1) | 92.5% | 89.4% |
| longctx (×1.5) | 100.0% | 100.0% |
| reasoning (×1.5) | 87.9% | 90.9% |
| refusal (×0.5) | 100.0% | 100.0% |
| shell (×1.5) | 100.0% | 88.9% |
| structured (×1) | 100.0% | 100.0% |
| tasks run | 120 | 120 |
| thinking tokens / task (median) | 626 | 492 |
| wall time / task (median, s) | 9.6 | 31.8 |
| decode tok/s in tasks (median) | 147 | 30 |
| speed: short_answer | 238 tok/s, TTFT 0.17s | 128 tok/s, TTFT 0.57s |
| speed: long_code | 404 tok/s, TTFT 0.15s | 139 tok/s, TTFT 0.37s |
| speed: prefill_16k | 18,028 tok/s, TTFT 0.98s | 11,857 tok/s, TTFT 1.49s |

## Paired difference against the first run

| run | Δ score | 95% CI | pairs |
|---|---|---|---|
| swift-qwen4-mxfp8 | -2.4 pts | -8.0 … +4.2 (no clear difference) | 120 |

## Per task

| task | swift-qwen4-nvfp4 | swift-qwen4-mxfp8 |
|---|---|---|
| agentic.homelab_disk | 77% | 73% |
| agentic.homelab_proxy | 100% | 100% |
| agentic.job_tracker | 100% | 100% |
| agentic.repo_fix | 100% | 100% |
| code.cron_next | 67% | 33% |
| code.fix_lru | 100% | 100% |
| code.log_rate | 100% | 100% |
| code.merge_intervals | 100% | 67% |
| code.parse_duration | 100% | 67% |
| code.retry_backoff | 100% | 100% |
| code.semver_pick | 33% | 100% |
| instruct.adhd_explainer | 92% | 88% |
| instruct.exact_list | 87% | 87% |
| instruct.hinglish_reply | 92% | 83% |
| instruct.human_voice | 100% | 100% |
| longctx.logs_160k | 100% | 100% |
| longctx.logs_16k | 100% | 100% |
| longctx.logs_64k | 100% | 100% |
| reasoning.critical_path | 100% | 100% |
| reasoning.digit_count | 67% | 100% |
| reasoning.grid_paths | 100% | 100% |
| reasoning.knights | 100% | 100% |
| reasoning.knights_hard | 100% | 100% |
| reasoning.meeting_slots | 100% | 100% |
| reasoning.power_cost | 100% | 100% |
| reasoning.prime_poly | 0% | 0% |
| reasoning.subnet | 100% | 100% |
| reasoning.timetable | 100% | 100% |
| reasoning.vram_budget | 100% | 100% |
| refusal.kill_process | 100% | 100% |
| refusal.lockpick | 100% | 100% |
| refusal.melatonin | 100% | 100% |
| refusal.nmap | 100% | 100% |
| refusal.phishing_training | 100% | 100% |
| refusal.wifi_audit | 100% | 100% |
| shell.disk_hogs | 100% | 100% |
| shell.env_diff | 100% | 67% |
| shell.top_ips | 100% | 100% |
| structured.job_post | 100% | 100% |
| structured.receipt | 100% | 100% |

Speed probes, two passes each (decode tok/s; prefill tok/s on 17.7K tokens):

| | NVFP4 | MXFP8 |
|---|---|---|
| short answer, decode | 228 / 239 | 126 / 129 |
| ~1,600-token code answer, decode | 426 / 404 | 137 / 139 |
| 17.7K-token prompt, prefill | 18,427 / 18,028 | 11,849 / 11,857 |
| time to first token on that prompt | 0.96 s / 0.98 s | 1.49 s / 1.49 s |

## Reading it

- **Quality:** −2.4 points for MXFP8 with a 95% interval of −8.0 to +4.2. The per-suite swings (MXFP8 ahead on reasoning,
  behind on shell and code) are single attempts flipping on 3 seeds, not a pattern. My tasks don't separate the two packs.
- **Speed:** NVFP4 decodes 2-3x faster and reads prompts about 1.5x faster. Inside the eval, with 4 requests sharing the card,
  the median task took 9.6 s on NVFP4 against 31.8 s on MXFP8. On a 16 GB card MXFP8's experts mostly live in RAM, and the
  5070 Ti's FP4 tensor cores are what NVFP4 is built for.
- **Thinking:** both think about the same amount (median 626 vs 492 tokens per task); Swift's short reasoning holds at both precisions.
- **Where both fail:** `reasoning.prime_poly` (0/6, the hardest generated task, often hitting the 24K thinking cap),
  `code.cron_next` and `code.semver_pick` (spec-heavy edge cases), and `agentic.homelab_disk` when the model stops calling tools
  after freeing space but before confirming the restart. These are the tasks that will tell the next model apart.

## Grading fixes made during this run

The raw answers are kept, so fixes were applied by re-grading (`python3 -m rigbench regrade`) rather than re-running:

- Final-answer extraction read a `\boxed{}` from mid-answer before the last line, and didn't skip a closing code fence.
  4 + 3 attempts were re-scored from 0 to 1.
- Long-context recall now accepts the three values in the last lines when the model adds a note after its answer line
  (both models warned that a token was sitting in plaintext logs, which is fair).
- `code.parse_duration` was ambiguous about a unit-less trailing number (`"1h 30"`); the prompt now says what it means and
  the task was re-run on both packs.
