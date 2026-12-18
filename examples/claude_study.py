"""Run or verify the bounded real-model study. Usage: python3 -m examples.claude_study OUT.json [--run]"""
import argparse
import json
import sys

from relaybench.claude_policy import PROMPT, claude_policy
from relaybench.engine import ALL_FAULTS, MORE_FAULTS, execute, replay

SEEDS = (0, 1, 2)
BUDGET = 180  # 6 faults x 3 seeds x at most 10 steps


def run(model, out, faults=ALL_FAULTS[:6], budget=BUDGET, seeds=SEEDS):
    log, runs = [], []
    decide = claude_policy(model, budget, log)
    for fault in faults:
        for seed in seeds:
            start = len(log)
            trace = execute(seed, "claude", fault, decide, model)
            runs.append({"seed": seed, "fault": fault, "trace": trace, "raw_replies": log[start:]})
            print(fault, seed, trace["metrics"]["passed"], len(log), flush=True)
    report = {"model": model, "prompt": PROMPT, "budget": budget, "calls": len(log), "runs": runs}
    verify(report)
    json.dump(report, open(out, "w"), indent=1)


def verify(report):
    """Re-execute every recorded action offline; no model is contacted."""
    if report["calls"] > report["budget"] or report["calls"] != sum(len(r["raw_replies"]) for r in report["runs"]):
        raise ValueError("call count")
    for r in report["runs"]:
        if not replay(r["trace"])["verified"] or len(r["raw_replies"]) != len(r["trace"]["events"]):
            raise ValueError(f"replay {r['fault']} {r['seed']}")
        if r["trace"]["fault"] != r["fault"] or r["trace"]["seed"] != r["seed"] or r["trace"]["policy"] != "claude":
            raise ValueError("metadata")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--extra", action="store_true", help="run only partial_write and second_lost_ack, budget 120")
    ap.add_argument("--repeat", action="store_true", help="duplicate_delivery on seeds 3 to 11, budget 90")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    a = ap.parse_args()
    if a.run:
        extra = {(True, False): (MORE_FAULTS, 120), (False, True): (("duplicate_delivery",), 90, range(3, 12))}
        run(a.model, a.out, *extra.get((a.extra, a.repeat), ()))
    else:
        verify(json.load(open(a.out)))
        print("verified")
