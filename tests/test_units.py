"""Unit tests for the plumbing: export, retry, report. Run: python3 -m unittest tests.test_units -v
(also runs under pytest; stdlib only, no model needed)."""
import csv
import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from rigbench import export
from rigbench.__main__ import parse_seeds
from rigbench.client import Client
from rigbench.grading import run_python
from rigbench.registry import Reply, load_suites, rng_for
from rigbench.report import paired, weighted


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = load_suites()

    def test_reasoning_carries_gold(self):
        row = export.row_for(self.tasks["reasoning.timetable"], 1)
        self.assertEqual(row["answer"], "12:45")
        self.assertEqual(row["category"], "reasoning")
        self.assertIn("bus leaves", row["prompt"])

    def test_new_hard_tasks_have_gold_and_grade(self):
        for tid in ("reasoning.coin_change", "reasoning.grid_route"):
            for seed in (1, 2):
                case = self.tasks[tid].build(rng_for(seed, tid))
                self.assertTrue(case.gold)
                self.assertEqual(case.grade(Reply(content=case.gold), [], case.state)[0], 1.0)

    def test_system_split_from_prompt(self):
        row = export.row_for(self.tasks["instruct.multi_turn_rules"], 1)
        self.assertIn("exactly 3 sentences", row["system"])
        self.assertNotIn("exactly 3 sentences", row["prompt"])
        self.assertTrue(row["rubric"])

    def test_refusal_varies_by_seed(self):
        prompts = {export.row_for(self.tasks["refusal.nmap"], s)["prompt"] for s in (1, 2, 3)}
        self.assertGreater(len(prompts), 1)

    def test_csv_roundtrip_and_readable_default(self):
        rows, skipped = export.export_rows([self.tasks["reasoning.knights"], self.tasks["code.cron_next"]], [1])
        self.assertEqual(len(rows), 2)
        parsed = list(csv.DictReader(io.StringIO(export.to_csv(rows))))
        self.assertEqual(parsed[0]["task_id"], "reasoning.knights")
        self.assertIn("prompt", parsed[0])
        jsonl = [json.loads(l) for l in export.to_jsonl(rows).splitlines()]
        self.assertEqual(jsonl[1]["task_id"], "code.cron_next")


class RetryTests(unittest.TestCase):
    def _client(self, replies):
        c = Client("http://x/v1", None, "m", retries=3, backoff=0.01)
        c._attempt = lambda *a, **k: replies.pop(0)
        c._sleep = lambda s: None
        return c

    def test_retries_503_then_succeeds(self):
        ok = Reply(content="hi", finish_reason="stop", ttft=0.1, elapsed=0.5)
        bad = Reply(finish_reason="http_503", content="busy", elapsed=0.2)
        r = self._client([bad, ok]).chat([], 10)
        self.assertEqual((r.content, r.attempts), ("hi", 2))
        self.assertAlmostEqual(r.elapsed, 0.7)

    def test_no_retry_once_a_token_arrived(self):
        r1 = Reply(content="part", finish_reason="error", ttft=0.1, elapsed=0.3)
        r = self._client([r1, Reply(content="never")]).chat([], 10)
        self.assertEqual(r.attempts, 1)

    def test_exhausts_retries_and_keeps_last_error(self):
        r = self._client([Reply(finish_reason="error", content=f"e{i}", elapsed=0.1) for i in range(3)]).chat([], 10)
        self.assertEqual((r.attempts, r.content), (3, "e2"))

    def test_non_retryable_400(self):
        r = self._client([Reply(finish_reason="http_400", content="bad", elapsed=0.1)]).chat([], 10)
        self.assertEqual(r.attempts, 1)


class SeedAndTaskTests(unittest.TestCase):
    def test_parse_seeds_dedupes_and_preserves_order(self):
        self.assertEqual(parse_seeds("1,2,1,3,2"), [1, 2, 3])
        self.assertEqual(parse_seeds(" 4 , 5 "), [4, 5])

    def test_parse_seeds_rejects_bad_specs(self):
        for bad in ("", "a", "1,x"):
            with self.assertRaises(SystemExit):
                parse_seeds(bad)

    def test_recurrence_gold_grades(self):
        tasks = load_suites()
        for seed in (1, 2, 3):
            case = tasks["reasoning.recurrence"].build(rng_for(seed, "reasoning.recurrence"))
            self.assertEqual(case.grade(Reply(content=case.gold), [], case.state)[0], 1.0)

    def test_run_python_cpu_limit_kills_runaway(self):
        ok, detail = run_python("while True: pass", "assert True", timeout=2)
        self.assertFalse(ok)
        self.assertEqual(detail, "timeout")


class ReportTests(unittest.TestCase):
    def _rows(self, scores):
        return [{"task": f"t{i}", "suite": "reasoning", "seed": 1, "score": s} for i, s in enumerate(scores)]

    def test_weighted_uses_profile_weights(self):
        rows = self._rows([1.0, 0.0]) + [{"task": "x", "suite": "code", "seed": 1, "score": 1.0}]
        total, by_suite = weighted(rows, {"reasoning": 1.0, "code": 3.0})
        self.assertEqual(by_suite, {"reasoning": 0.5, "code": 1.0})
        self.assertAlmostEqual(total, (0.5 * 1 + 1.0 * 3) / 4)

    def test_paired_interval_brackets_point_estimate(self):
        a, b = self._rows([0.5] * 6), self._rows([0.5] * 5 + [1.0])
        point, lo, hi, k = paired(a, b, {}, n=400, seed=0)
        self.assertEqual(k, 6)
        self.assertLessEqual(lo, point)
        self.assertLessEqual(point, hi)
        self.assertGreater(point, 0)


if __name__ == "__main__":
    unittest.main()
