import argparse
import json
from pathlib import Path

from .engine import ALL_FAULTS, FAULTS, execute, replay
from .external import score
from .interruptions import reference_traces, summarize
from .server import server
from .store import Store


def read_studies(paths):
    for path in paths:
        study = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(study["runs"], list) or not study["runs"]:
            raise ValueError(f"{path} needs a non-empty runs array")
        for run in study["runs"]:
            yield run["trace"]


def main():
    parser = argparse.ArgumentParser(description="RelayBench agent reliability lab")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--db", default=".relaybench/runs.sqlite3")
    serve.add_argument("--model", help="installed Ollama model tag")
    matrix = commands.add_parser("matrix")
    matrix.add_argument("--seeds", type=int, default=12)
    commands.add_parser("extended")
    cuts = commands.add_parser("interruptions", help="stop after each call and settle pending writes")
    inputs = cuts.add_mutually_exclusive_group()
    inputs.add_argument("--seeds", type=int, default=12, help="reference seeds per policy and fault")
    inputs.add_argument("--study", type=Path, nargs="+",
                        help="offline study JSON files containing runs with traces")
    scoring = commands.add_parser("score", help="score an external agent program")
    scoring.add_argument("agent", nargs="+", metavar="CMD", help="command to run once per turn, after --")
    scoring.add_argument("--seeds", type=int, default=3)
    scoring.add_argument("--faults", nargs="+", choices=ALL_FAULTS, default=ALL_FAULTS)
    scoring.add_argument("--timeout", type=float, default=60, help="seconds per turn")
    scoring.add_argument("--out", type=Path, help="save traces, readable by interruptions --study")
    args = parser.parse_args()
    if args.command == "score":
        if not 1 <= args.seeds <= 10000:
            parser.error("--seeds must be between 1 and 10000")
        try:
            rows, traces = score(args.agent, args.faults, args.seeds, args.timeout)
            if args.out:
                args.out.write_text(json.dumps({"runs": [{"trace": t} for t in traces]}), encoding="utf-8")
        except (RuntimeError, OSError) as exc:
            parser.exit(1, f"score failed: {exc}\n")
        print(json.dumps(rows, indent=2))
        return
    if args.command == "interruptions":
        if not 1 <= args.seeds <= 10000:
            parser.error("--seeds must be between 1 and 10000")
        try:
            traces = read_studies(args.study) if args.study else reference_traces(args.seeds)
            print(json.dumps(summarize(traces), indent=2))
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            parser.error(f"invalid study: {exc}")
        return
    if args.command == "extended":
        results = []
        for policy in ("blind_retry", "reconcile", "verified", "stable_read", "keyed"):
            for fault in ALL_FAULTS:
                traces = [execute(seed, policy, fault) for seed in range(12)]
                calls = lambda tool: sum(e["action"]["tool"] == tool for t in traces for e in t["events"])
                results.append(dict(policy=policy, fault=fault, runs=12,
                                    passed=sum(t["metrics"]["passed"] for t in traces),
                                    verified=sum(replay(t)["verified"] for t in traces),
                                    steps=sum(t["metrics"]["steps"] for t in traces),
                                    reserve_calls=calls("reserve"), cancel_calls=calls("cancel"),
                                    # one reserve per run is required; the rest, plus every cancel, is repair cost
                                    extra_reserve_calls=calls("reserve") - 12, repair_calls=calls("reserve") - 12 + calls("cancel")))
        print(json.dumps(results, indent=2))
        return
    if args.command == "matrix":
        if not 1 <= args.seeds <= 10000:
            parser.error("--seeds must be between 1 and 10000")
        results = []
        for policy in ("blind_retry", "reconcile"):
            for fault in FAULTS:
                passed = verified = 0
                for seed in range(args.seeds):
                    trace = execute(seed, policy, fault)
                    passed += trace["metrics"]["passed"]
                    verified += replay(trace)["verified"]
                results.append(dict(policy=policy, fault=fault, runs=args.seeds, passed=passed, verified=verified))
        print(json.dumps(results, indent=2))
    else:
        with server(args.port, Store(args.db), args.model) as http:
            print(f"RelayBench listening on http://127.0.0.1:{http.server_port}", flush=True)
            http.serve_forever()


if __name__ == "__main__":
    main()
