import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from relaybench.__main__ import main, read_studies
from relaybench.engine import ALL_FAULTS, execute, replay
from relaybench.external import command_policy, score
from relaybench.interruptions import summarize

AGENT = [sys.executable, str(Path(__file__).resolve().parents[1] / "examples" / "agent.py")]


def script(code):
    return [sys.executable, "-c", code]


class ExternalAgentTests(unittest.TestCase):
    def test_example_agent_scores_like_the_reconcile_reference(self):
        rows, traces = score(AGENT, ALL_FAULTS, 2)
        self.assertEqual([r["fault"] for r in rows], list(ALL_FAULTS))
        for row in rows:
            reference = [execute(seed, "reconcile", row["fault"]) for seed in range(2)]
            self.assertEqual(row["passed"], sum(t["metrics"]["passed"] for t in reference), row["fault"])
        self.assertTrue(all(replay(t)["verified"] for t in traces))

    def test_cli_saves_traces_that_the_offline_analysis_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, printed = Path(tmp) / "runs.json", io.StringIO()
            argv = ["relaybench", "score", "--seeds", "1", "--faults", "lost_ack", "stale_read",
                    "--out", str(out), "--", *AGENT]
            with patch("sys.argv", argv), redirect_stdout(printed):
                main()
            rows = json.loads(printed.getvalue())
            self.assertEqual([(r["passed"], r["repair_calls"]) for r in rows], [(1, 0), (0, 1)])
            self.assertEqual(sum(r["cuts"] for r in summarize(read_studies([out]))), sum(r["cuts"] for r in rows))

    def test_junk_output_costs_steps(self):
        rows, traces = score(script("print('I refuse')"), ["none"], 1)
        self.assertEqual((rows[0]["passed"], traces[0]["metrics"]["steps"], rows[0]["repair_calls"]), (0, 10, 0))

    def test_adapter_failures_stop_the_run(self):
        for name, command, timeout in (("crash", script("raise SystemExit(3)"), 60),
                                       ("hang", script("import time; time.sleep(30)"), 0.5),
                                       ("missing", ["/nonexistent/agent"], 60),
                                       ("binary output", script("import sys; sys.stdout.buffer.write(b'\\xff')"), 60)):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                command_policy(command, timeout)({}, [])
        with patch("sys.argv", ["relaybench", "score", "--", "/nonexistent/agent"]), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as stopped:
                main()
        self.assertEqual(stopped.exception.code, 1)
