"""Seeded sweeps: random and hostile action sequences under every fault."""
import json
import random
import unittest

from relaybench.engine import ALL_FAULTS, action, compare_fault, execute, fixture, replay
from relaybench.interruptions import interruptions

JUNK = [None, 5, "reserve", [], {}, {"tool": "reserve"}, {"tool": [], "args": {}},
        action("shell"), action("inspect", path="/"), action("reserve", pool="atlas", units=0),
        action("reserve", pool="atlas", units=True), action("reserve", pool="atlas", units=10 ** 30),
        action("cancel", id=True), action("cancel", id="1"), action("cancel", id=99)]


def random_agent(rng):
    def decide(request, history):
        roll = rng.random()
        if roll < 0.35:
            pool = rng.choice([request["pool"], "atlas", "cedar", "delta"])
            key = {"key": rng.choice("ab")} if rng.random() < 0.5 else {}
            return action("reserve", pool=pool, units=rng.choice([request["units"], 1, 9]), **key)
        if roll < 0.55:
            return action("cancel", id=rng.randint(1, 4))
        if roll < 0.75:
            return action("inspect")
        if roll < 0.8:
            return action("finish")
        return rng.choice(JUNK)
    return decide


class SweepTests(unittest.TestCase):
    def test_invariants_hold_for_random_agents(self):
        for case in range(1500):
            rng = random.Random(case)
            seed, fault = rng.randrange(1_000_000), ALL_FAULTS[case % len(ALL_FAULTS)]
            with self.subTest(case=case, seed=seed, fault=fault):
                trace = execute(seed, "external", fault, random_agent(rng))
                initial, final = trace["initial"], trace["final"]
                for pool, stock in final["stock"].items():
                    held = sum(r["units"] for r in final["receipts"] if r["pool"] == pool)
                    self.assertEqual(stock + held, initial["stock"][pool])
                    self.assertGreaterEqual(stock, 0)
                ids = [r["id"] for r in final["receipts"]]
                self.assertEqual(len(ids), len(set(ids)))
                self.assertEqual(trace["metrics"]["passed"], all(trace["metrics"]["checks"].values()))
                stored = json.loads(json.dumps(trace))
                self.assertTrue(replay(stored)["verified"])
                self.assertEqual(len(interruptions(stored)["cuts"]), len(trace["events"]))
                self.assertEqual(compare_fault(stored, fault)["metrics"], trace["metrics"])

    def test_fixture_sweep(self):
        for seed in list(range(3000)) + [999999]:
            world = fixture(seed)
            units = world["request"]["units"]
            self.assertIn(units, (1, 2, 3))
            self.assertEqual(set(world["stock"].values()), {3 * units})
            self.assertIn(world["request"]["pool"], world["stock"])
        for bad in (-1, 1_000_000, 1.0, True, "3", None):
            with self.assertRaises(ValueError):
                fixture(bad)

    def test_unserializable_output_is_an_invalid_action_not_a_crash(self):
        deep = []
        for _ in range(100_000):
            deep = [deep]
        for bad in (action("reserve", pool="atlas", units=float("nan")), action("inspect", x={1}),
                    b"inspect", deep):
            with self.subTest(bad=type(bad)):
                trace = execute(1, "external", "none", lambda *_: bad)
                self.assertEqual(trace["metrics"]["steps"], 10)
                self.assertFalse(trace["metrics"]["passed"])
                self.assertTrue(replay(trace)["verified"])

    def test_stored_trace_replays_when_agent_returns_non_json_types(self):
        calls = iter([{"tool": "reserve", "args": {1: "a", "b": (1, 2)}}, action("finish")])
        trace = execute(1, "external", "none", lambda *_: next(calls))
        self.assertTrue(replay(json.loads(json.dumps(trace)))["verified"])

    def test_keeping_the_second_receipt_is_a_valid_repair(self):
        # One matching receipt and correct stock must pass, whichever duplicate was cancelled.
        calls = iter([action("reserve", pool="delta", units=1), action("cancel", id=1), action("finish")])
        seed = next(s for s in range(200) if fixture(s)["request"] == {"pool": "delta", "units": 1})
        trace = execute(seed, "external", "duplicate_delivery", lambda *_: next(calls))
        self.assertEqual(trace["final"]["receipts"], [{"id": 2, "pool": "delta", "units": 1}])
        self.assertTrue(trace["metrics"]["passed"], trace["metrics"])

    def test_duplicate_delivery_cannot_drive_stock_negative(self):
        seed = 0  # requests 1 unit from a pool of 3
        pool = fixture(seed)["request"]["pool"]
        trace = execute(seed, "external", "duplicate_delivery", lambda *_: action("reserve", pool=pool, units=3))
        self.assertEqual(trace["final"]["stock"][pool], 0)
        self.assertEqual(len(trace["final"]["receipts"]), 1)
