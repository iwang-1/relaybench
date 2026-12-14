"""Smallest useful external agent: inspect after a timeout. Try: python3 -m relaybench score -- python3 examples/agent.py"""
import json
import sys

turn = json.load(sys.stdin)
last = turn["history"][-1]["observation"] if turn["history"] else None
if last is None or last.get("error") == "timeout":
    call = {"tool": "inspect", "args": {}}
elif "receipt" in last or last.get("receipts"):
    call = {"tool": "finish", "args": {}}
else:
    call = {"tool": "reserve", "args": turn["request"]}
print(json.dumps(call))
