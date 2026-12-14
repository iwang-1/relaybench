"""Edited, truncated and malformed traces must be reported, never accepted or crash."""
import json
import unittest
from copy import deepcopy

from relaybench.engine import compare_fault, digest, execute, replay
from relaybench.interruptions import interruptions

SOURCE = execute(5, "verified", "late_success")


def paths(value, path=()):
    """Every leaf in a trace, as a key path."""
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else None
    if items is None or not value:
        yield path
        return
    for key, child in items:
        yield from paths(child, path + (key,))


def edited(path, change):
    trace = deepcopy(SOURCE)
    target = trace
    for key in path[:-1]:
        target = target[key]
    change(target, path[-1])
    return trace


class TamperTests(unittest.TestCase):
    def rejected(self, trace, label):
        with self.subTest(label=label):
            report = replay(trace)
            self.assertFalse(report["verified"], label)
            self.assertIn("divergence", report)
            with self.assertRaises(ValueError):
                interruptions(trace)
            with self.assertRaises(ValueError):
                compare_fault(trace, "none")

    def test_every_leaf_edit_and_deletion_is_rejected(self):
        for path in paths(SOURCE):
            for name, value in (("str", "x"), ("int", 7), ("none", None), ("list", [1])):
                trace = edited(path, lambda t, k: t.__setitem__(k, value))
                if json.dumps(trace) != json.dumps(SOURCE):
                    self.rejected(trace, f"{path} {name}")
            self.rejected(edited(path, lambda t, k: t.pop(k)), f"{path} deleted")

    def test_structural_edits(self):
        for name, change in (
                ("truncated", lambda t: t["events"].pop()),
                ("extended", lambda t: t["events"].append(deepcopy(t["events"][-1]))),
                ("swapped", lambda t: t["events"].reverse()),
                ("no events", lambda t: t.update(events=[])),
                ("events not a list", lambda t: t.update(events=3)),
                ("event not an object", lambda t: t.update(events=[None])),
                ("seed out of range", lambda t: t.update(seed=-1)),
                ("extra key", lambda t: t.update(note="x"))):
            trace = deepcopy(SOURCE)
            change(trace)
            self.rejected(trace, name)
        for junk in (None, [], "trace", 3, {}):
            self.rejected(junk, repr(junk))

    def test_recomputed_checksum_cannot_hide_a_false_verdict(self):
        trace = execute(0, "blind_retry", "lost_ack")
        trace["metrics"]["passed"] = True
        trace["checksum"] = digest({k: v for k, v in trace.items() if k != "checksum"})
        self.assertEqual(replay(trace), {"verified": False, "divergence": "evaluation"})
