"""Model adapters fail with RuntimeError, which the server and CLI report."""
import subprocess
import unittest
from http.client import IncompleteRead
from io import BytesIO
from unittest.mock import patch
from urllib.error import URLError

from relaybench import claude_policy
from relaybench.model import local_policy


class LocalModelTests(unittest.TestCase):
    def test_transport_and_payload_failures(self):
        for name, behavior in (
                ("refused", {"side_effect": URLError("refused")}),
                ("timeout", {"side_effect": TimeoutError()}),
                ("cut off", {"side_effect": IncompleteRead(b"{")}),
                ("not json", {"return_value": BytesIO(b"<html>")}),
                ("no message", {"return_value": BytesIO(b"{}")}),
                ("list body", {"return_value": BytesIO(b"[]")}),
                ("null content", {"return_value": BytesIO(b'{"message":{"content":null}}')}),
                ("oversized", {"return_value": BytesIO(b"x" * 70000)})):
            with self.subTest(name=name), patch("relaybench.model.urlopen", **behavior):
                with self.assertRaises(RuntimeError):
                    local_policy("m")({}, [])


def finished(stdout):
    return subprocess.CompletedProcess([], 0, stdout=stdout, stderr="")


@patch("relaybench.claude_policy.claude_bin", lambda: "claude")
class ClaudeAdapterTests(unittest.TestCase):
    def test_process_failures(self):
        for name, behavior in (
                ("timeout", {"side_effect": subprocess.TimeoutExpired("claude", 300)}),
                ("missing binary", {"side_effect": FileNotFoundError("claude")}),
                ("not json", {"return_value": finished("oops")}),
                ("not an object", {"return_value": finished("[1]")}),
                ("error result", {"return_value": finished('{"is_error":true,"result":"limit"}')}),
                ("no result", {"return_value": finished("{}")}),
                ("null result", {"return_value": finished('{"result":null}')})):
            with self.subTest(name=name), patch("relaybench.claude_policy.subprocess.run", **behavior):
                with self.assertRaises(RuntimeError):
                    claude_policy.ask("m", "s", "u")

    def test_reply_parsing(self):
        good = {"tool": "inspect", "args": {}}
        for text in ('{"tool":"inspect","args":{}}', '```json\n{"tool":"inspect","args":{}}\n```'):
            self.assertEqual(claude_policy.parse(text), good)
        for text in ("", "I will inspect.", "[" * 100_000):
            self.assertIn("invalid_model_output", claude_policy.parse(text))

    def test_budget_is_checked_before_calling(self):
        log = ["used"]
        with patch("relaybench.claude_policy.ask") as ask, self.assertRaises(RuntimeError):
            claude_policy.claude_policy("m", 1, log)({}, [])
        ask.assert_not_called()


class ClaudeBinaryTests(unittest.TestCase):
    def test_no_binary_anywhere(self):
        with patch.dict("os.environ", {}, clear=True), patch("shutil.which", return_value=None), \
                patch("pathlib.Path.glob", return_value=[]):
            with self.assertRaises(RuntimeError):
                claude_policy.claude_bin()
