import unittest

from relaybench.engine import ALL_FAULTS, EXTRA_FAULTS, MORE_FAULTS, compare_fault, execute, replay


class ExtraFaultTests(unittest.TestCase):
    def test_extra_fault_outcomes(self):
        for seed in range(12):
            for fault in EXTRA_FAULTS:
                for policy, passed in (("blind_retry", False), ("reconcile", False),
                                       ("verified", True), ("stable_read", True)):
                    with self.subTest(seed=seed, fault=fault, policy=policy):
                        trace = execute(seed, policy, fault)
                        self.assertEqual(trace["metrics"]["passed"], passed)
                        self.assertTrue(replay(trace)["verified"])
                        self.assertEqual(trace, execute(seed, policy, fault))

    def test_stable_read_needs_no_cancel(self):
        for fault in ALL_FAULTS:
            tools = [e["action"]["tool"] for e in execute(3, "stable_read", fault)["events"]]
            self.assertEqual(tools.count("reserve") + tools.count("cancel"), {"before_commit": 2, "duplicate_delivery": 2, "partial_write": 3, "second_lost_ack": 2}.get(fault, 1))


class MoreFaultTests(unittest.TestCase):
    PASSED = {"partial_write": {"blind_retry": 0, "reconcile": 0, "verified": 12, "stable_read": 12},
              "second_lost_ack": {"blind_retry": 0, "reconcile": 12, "verified": 12, "stable_read": 12}}

    def test_outcomes_replay_and_determinism(self):
        for fault in MORE_FAULTS:
            for policy, expected in self.PASSED[fault].items():
                traces = [execute(seed, policy, fault) for seed in range(12)]
                with self.subTest(fault=fault, policy=policy):
                    self.assertEqual(sum(t["metrics"]["passed"] for t in traces), expected)
                    self.assertTrue(all(replay(t)["verified"] for t in traces))
                    self.assertEqual(traces, [execute(seed, policy, fault) for seed in range(12)])

    def test_partial_write_commits_one_unit_short(self):
        trace = execute(1, "reconcile", "partial_write")  # seed 1 requests 2 units
        receipt = trace["final"]["receipts"][0]
        self.assertEqual(receipt["units"], trace["initial"]["request"]["units"] - 1)
        self.assertEqual(trace["events"][1]["observation"], {"error": "timeout"})
        self.assertFalse(trace["metrics"]["passed"])

    def test_second_lost_ack_fails_first_write_cleanly(self):
        events = execute(2, "blind_retry", "second_lost_ack")["events"]
        self.assertEqual([e["observation"].get("error") for e in events[1:3]], ["timeout", "timeout"])
        # blind retry reserves three times; the first timeout wrote nothing, so two receipts exist
        self.assertEqual(execute(2, "blind_retry", "second_lost_ack")["metrics"]["writes"], 2)

    def test_compare_fault_accepts_new_faults(self):
        trace = execute(4, "verified", "lost_ack")
        for fault in MORE_FAULTS:
            self.assertIn("metrics", compare_fault(trace, fault))


class KeyedPolicyTests(unittest.TestCase):
    def test_key_makes_every_fault_but_partial_write_safe(self):
        for fault in ALL_FAULTS:
            traces = [execute(seed, "keyed", fault) for seed in range(12)]
            with self.subTest(fault=fault):
                self.assertEqual(sum(t["metrics"]["passed"] for t in traces), 0 if fault == "partial_write" else 12)
                self.assertTrue(all(replay(t)["verified"] for t in traces))
                self.assertTrue(all("inspect" not in [e["action"]["tool"] for e in t["events"]] for t in traces))
                self.assertTrue(all(len(t["final"]["receipts"]) <= 1 for t in traces))

    def test_repeated_key_writes_nothing_and_cancel_frees_it(self):
        from relaybench.engine import action, fixture
        request = fixture(1)["request"]
        calls = iter([action("reserve", **request, key="k"), action("reserve", **request, key="k"),
                      action("cancel", id=1), action("reserve", **request, key="k"), action("finish")])
        trace = execute(1, "external", "none", lambda *_: next(calls))
        seen = [e["observation"] for e in trace["events"]]
        self.assertEqual(seen[0], seen[1])
        self.assertEqual(trace["final"]["receipts"], [dict(id=1, **request)])
        self.assertTrue(trace["metrics"]["passed"])

    def test_key_must_be_a_short_string(self):
        from relaybench.engine import action, fixture
        for bad in (1, None, "", "x" * 33, ["k"]):
            trace = execute(1, "external", "none", lambda *_: action("reserve", **fixture(1)["request"], key=bad))
            self.assertEqual(trace["events"][0]["observation"], {"error": "invalid_arguments"})
