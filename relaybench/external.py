"""Score any agent program. One process per turn: request and history on stdin, one JSON action on stdout."""
import json
import subprocess

from .claude_policy import parse
from .engine import execute
from .interruptions import summarize


def command_policy(command, timeout=60):
    """Junk output costs the agent a step. A crash or timeout is an adapter failure and stops the run."""
    def decide(request, history):
        try:
            done = subprocess.run(command, input=json.dumps({"request": request, "history": history}),
                                  capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            raise RuntimeError(f"agent command failed: {exc}") from exc
        if done.returncode:
            raise RuntimeError(f"agent command exited {done.returncode}: {done.stderr[-300:]}")
        return parse(done.stdout)
    return decide


def score(command, faults, seeds, timeout=60):
    decide = command_policy(command, timeout)
    traces = [execute(seed, "external", fault, decide) for fault in faults for seed in range(seeds)]
    rows = summarize(traces)
    for row in rows:
        mine = [[e["action"].get("tool") if isinstance(e["action"], dict) else None for e in t["events"]]
                for t in traces if t["fault"] == row["fault"]]
        # same definition as `extended`: reserves beyond the first, plus every cancel
        row["repair_calls"] = sum(max(0, tools.count("reserve") - 1) + tools.count("cancel") for tools in mine)
    return rows, traces
