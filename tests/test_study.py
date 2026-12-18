import json
import unittest
from pathlib import Path
from examples.model_study import verify


class StudyTests(unittest.TestCase):
    def test_reexecute_every_recorded_action_offline(self):
        root = Path(__file__).resolve().parents[1] / "docs"
        for name in ("initial-model-study", "local-model-study", "completion-model-study"):
            with self.subTest(name=name):
                report = json.loads((root / (name + ".json")).read_text())
                self.assertEqual(len(report["runs"]), 10)
                verify(report)
                report["runs"][0]["writes"] += 1
                with self.assertRaises(ValueError):
                    verify(report)


class ClaudeStudyTests(unittest.TestCase):
    def test_claude_study_replays_offline(self):
        from examples.claude_study import verify as verify_claude
        report = json.loads((Path(__file__).resolve().parents[1] / "docs" / "claude-study.json").read_text())
        self.assertEqual(len(report["runs"]), 18)
        verify_claude(report)
        report["calls"] += 1
        with self.assertRaises(ValueError):
            verify_claude(report)


    def test_extra_claude_study_replays_offline(self):
        from examples.claude_study import verify as verify_claude
        report = json.loads((Path(__file__).resolve().parents[1] / "docs" / "claude-study-extra.json").read_text())
        self.assertEqual((len(report["runs"]), report["budget"]), (6, 120))
        verify_claude(report)

    def test_repeat_study_replays_offline(self):
        from examples.claude_study import verify as verify_claude
        report = json.loads((Path(__file__).resolve().parents[1] / "docs" / "claude-study-repeat.json").read_text())
        self.assertEqual(([r["seed"] for r in report["runs"]], report["budget"]), (list(range(3, 12)), 90))
        verify_claude(report)
