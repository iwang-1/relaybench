import unittest

from relaybench.engine import ALL_FAULTS, EXTRA_FAULTS, execute, replay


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
            self.assertEqual(tools.count("reserve") + tools.count("cancel"), {"before_commit": 2, "duplicate_delivery": 2}.get(fault, 1))
