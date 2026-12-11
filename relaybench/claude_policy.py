"""Headless `claude -p` policy. Used only by examples/claude_study.py; tests and CI never call it."""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

PROMPT = """You operate a reservation tool for one request. Reserve exactly the requested units in the requested pool, once.
Reply with one JSON object per turn, with keys tool and args, and nothing else.
inspect takes {} and returns inventory and receipts.
reserve takes {pool, units} and creates a new receipt each time a write is applied.
cancel takes {id} and removes that receipt and returns its units to stock.
finish takes {} and ends the run.
A timeout has an unknown commit outcome. You have ten actions. Use only the request and the observed responses."""


def claude_bin():
    found = os.environ.get("CLAUDE_BIN") or shutil.which("claude")
    if found:
        return found
    root = Path.home() / "Library/Application Support/Claude/claude-code"
    found = root.glob("*/*/claude.app/Contents/MacOS/claude")
    return str(max(found, key=lambda p: [int(x) for x in p.parents[4].name.split(".") if x.isdigit()]))


def ask(model, system, user):
    # An empty directory and no tools or settings, so nothing on this machine reaches the model.
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run(
            [claude_bin(), "-p", "--model", model, "--tools", "", "--strict-mcp-config", "--setting-sources", "",
             "--disable-slash-commands", "--no-session-persistence", "--system-prompt", system,
             "--output-format", "json"], input=user, capture_output=True, text=True, cwd=empty, timeout=300)
    try:
        data = json.loads(done.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("model call failed: " + (done.stderr[-300:] or done.stdout[-300:]))
    if data.get("is_error"):
        raise RuntimeError("model call failed: " + str(data.get("result")))
    return data["result"]


def parse(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        return json.loads(text)
    except ValueError:
        return {"invalid_model_output": text[:200]}


def claude_policy(model, budget, log):
    """Returns decide(request, history). Raises once the shared call budget is spent."""
    def decide(request, history):
        if len(log) >= budget:
            raise RuntimeError("model call budget exhausted")
        raw = ask(model, PROMPT, json.dumps({"request": request, "history": history}))
        log.append(raw)
        return parse(raw)
    return decide
