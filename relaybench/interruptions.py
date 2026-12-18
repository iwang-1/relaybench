"""Ask what the ledger would contain if the agent stopped after each tool call."""
from collections import Counter
from copy import deepcopy

from .engine import ALL_FAULTS, event, execute, mature, replay

OUTCOMES = ("empty", "exact", "multiple", "mismatched")


def _snapshot(initial, world):
    """Judge side effects only. Receipt IDs and the finish signal are immaterial here."""
    receipts = world["receipts"]
    request = initial["request"]
    expected = initial["stock"].copy()
    expected[request["pool"]] -= request["units"]
    if not receipts:
        outcome = "empty"
    elif len(receipts) > 1:
        outcome = "multiple"
    elif (all(receipts[0][k] == v for k, v in request.items())
          and world["stock"] == expected):
        outcome = "exact"
    else:
        outcome = "mismatched"
    return {"outcome": outcome, "receipts": len(receipts),
            "units": sum(r["units"] for r in receipts)}


def interruptions(trace):
    """Fork each verified prefix once. Advance only already scheduled writes on the fork."""
    verification = replay(trace)
    if not verification["verified"]:
        raise ValueError("source trace diverged at " + verification["divergence"])
    initial = trace["initial"]
    world = deepcopy(initial)
    injected = False
    cuts = []
    for record in trace["events"]:
        step = record["step"]
        actual = event(world, record["action"], trace["fault"], injected, step)
        injected |= actual["fault_injected"]
        stopped = deepcopy(world)
        ticks = 0
        while stopped.get("pending"):
            mature(stopped)
            ticks += 1
        cuts.append({"step": step, "ticks": ticks, "at_stop": _snapshot(initial, world),
                     "settled": _snapshot(initial, stopped)})
    return {"source_checksum": trace["checksum"], "cuts": cuts}


def summarize(traces):
    """One row per policy/model/fault. Every run contributes all its non-empty prefixes."""
    groups = {}
    for trace in traces:
        cuts = interruptions(trace)["cuts"]
        key = trace["policy"], trace["model"], trace["fault"]
        counts = groups.setdefault(key, Counter())
        passed = trace["metrics"]["passed"]
        multiple = any(c["settled"]["outcome"] == "multiple" for c in cuts)
        counts["runs"] += 1
        counts["passed"] += passed
        counts["passed_with_multiple"] += passed and multiple
        counts["cuts"] += len(cuts)
        counts["changed_after_stop"] += sum(c["at_stop"] != c["settled"] for c in cuts)
        counts.update(c["settled"]["outcome"] for c in cuts)
    return [
        {"policy": policy, "model": model, "fault": fault,
         **{key: counts[key] for key in ("runs", "passed", "passed_with_multiple",
                                         "cuts", "changed_after_stop", *OUTCOMES)}}
        for (policy, model, fault), counts in groups.items()
    ]


def reference_traces(seeds):
    for policy in ("blind_retry", "reconcile", "verified", "stable_read", "keyed"):
        for fault in ALL_FAULTS:
            for seed in range(seeds):
                yield execute(seed, policy, fault)
