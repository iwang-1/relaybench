import json
import unittest
from copy import deepcopy
from pathlib import Path

from relaybench.engine import action, execute, replay
from relaybench.interruptions import interruptions, reference_traces, summarize

DOCS = Path(__file__).resolve().parents[1] / "docs"


class InterruptionTests(unittest.TestCase):
    def test_interruptions_distinguish_hidden_commit_and_no_commit(self):
        def at_timeout(fault):
            return interruptions(execute(42, "reconcile", fault))["cuts"][1]

        self.assertEqual(at_timeout("before_commit")["settled"]["outcome"], "empty")
        self.assertEqual(at_timeout("lost_ack")["settled"]["outcome"], "exact")
        late = at_timeout("late_success")
        self.assertEqual(late["at_stop"]["outcome"], "empty")
        self.assertEqual(late["settled"], {"outcome": "exact", "units": 1, "receipts": 1})
        self.assertEqual(late["ticks"], 2)

    def test_pending_commit_on_a_fork_does_not_mutate_the_main_world(self):
        trace = execute(1, "verified", "late_success")
        original = deepcopy(trace)
        cuts = interruptions(trace)["cuts"]
        self.assertEqual([c["ticks"] for c in cuts], [0, 2, 1, 0, 0, 0, 0, 0])
        self.assertEqual([c["settled"]["receipts"] for c in cuts], [0, 1, 1, 2, 2, 1, 1, 1])
        self.assertEqual(cuts[2]["at_stop"]["receipts"], 0)
        self.assertEqual(trace, original)
        self.assertTrue(trace["metrics"]["passed"])

    def test_stopping_on_final_step_can_still_leave_a_pending_commit(self):
        def decide(request, history):
            return action("reserve", **request) if len(history) == 9 else action("inspect")

        trace = execute(4, "external", "late_success", decide)
        self.assertFalse(trace["metrics"]["passed"])
        self.assertEqual(trace["final"]["receipts"], [])
        last = interruptions(trace)["cuts"][-1]
        self.assertEqual(last["ticks"], 2)
        self.assertEqual(last["settled"]["outcome"], "exact")
        self.assertTrue(replay(trace)["verified"])

    def test_zero_unit_receipt_is_not_an_empty_ledger(self):
        cuts = interruptions(execute(0, "stable_read", "partial_write"))["cuts"]
        self.assertEqual(cuts[1]["settled"], {"outcome": "mismatched", "units": 0, "receipts": 1})
        self.assertEqual(cuts[3]["settled"]["outcome"], "empty")
        self.assertEqual(cuts[-1]["settled"]["outcome"], "exact")

    def test_does_not_trust_edited_prefixes_or_unknown_faults(self):
        trace = execute(42, "reconcile", "lost_ack")
        trace["events"][1]["observation"] = {}
        with self.assertRaisesRegex(ValueError, "step 2"):
            interruptions(trace)
        trace["fault"] = "unknown"
        with self.assertRaisesRegex(ValueError, "fault"):
            interruptions(trace)

    def test_reference_and_recorded_studies_reproduce(self):
        studies = ["claude-study.json", "claude-study-extra.json"]
        recorded = [r["trace"] for name in studies
                    for r in json.loads((DOCS / name).read_text())["runs"]]
        for traces, expected, cuts, exposed in [
            (reference_traces(12), "interruption-results.json", 2028, 48),
            (recorded, "interruption-study.json", 134, 6),
        ]:
            rows = summarize(traces)
            self.assertEqual(rows, json.loads((DOCS / expected).read_text()))
            self.assertEqual(sum(r["cuts"] for r in rows), cuts)
            self.assertEqual(sum(r["passed_with_multiple"] for r in rows), exposed)
            for row in rows:
                self.assertEqual(row["cuts"], row["empty"] + row["exact"]
                                 + row["multiple"] + row["mismatched"])
