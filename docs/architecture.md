# Execution architecture

A run owns an inventory, one request and an initially empty receipt ledger. Version 1 seeds determine the target pool and quantity. The full initial fixture lives in the trace so a future reader can identify generator drift.

| Component | Owns |
| --- | --- |
| Policy | Selects the next action from the request and visible observations |
| Dispatcher | Validates capability, arguments, inventory and available stock |
| Fault injector | Alters the first eligible write, before mutation or after mutation and before acknowledgment |
| Recorder | Captures the proposed action, observation, injection marker, sequence and before/after state digests |
| Evaluator | Checks the receipt ledger, every pool's final stock and explicit termination |
| Replay verifier | Regenerates the world, executes the recorded decisions and compares every event and the final evaluation |

## Why the two faults matter

The first valid reservation attempt either returns a receipt, times out before inventory changes, or times out after the ledger changes. Both timeouts have identical agent-visible payloads. Injection markers and state hashes are inspector-only evidence. A retry is a new write, and the tool intentionally has no idempotency key. Inspecting the ledger resolves the ambiguity in this single-request world. Concurrent writers and eventually consistent reads would require a different task specification.

## Additional faults and the cancel tool

Five faults were added after the original two, each injected once on the first eligible call and recorded like the others. `duplicate_delivery` applies one reserve request twice and returns a single receipt. `stale_read` times out after the commit, and the next inspect returns the ledger from before the write. `late_success` times out without a commit and applies the write two calls later. Two more followed. `partial_write` commits a receipt one unit short of the request and then times out. `second_lost_ack` times out the first reserve without committing, then commits the second and times out. It counts reserve attempts in the world (an `attempts` key that appears only under this fault), so replay and fault comparison reproduce it. A `cancel` tool with `{id}` removes a receipt and returns its units, so a policy can repair a duplicate. `verified` and `stable_read` also cancel a receipt that does not match the request. `reserve` takes an optional `key` (a string of 1 to 32 characters). A repeated key returns the first live receipt and writes nothing, including for a duplicate delivery or a delayed write that lands later. Cancelling a receipt frees its key. The `keyed` policy uses it and never inspects. The original three faults and their committed results are unchanged. `python3 -m relaybench extended` writes `docs/extended-results.json` for all faults and four deterministic policies, with `extra_reserve_calls` and `repair_calls` per cell, and CI diffs it. The real-model studies in `docs/claude-study.json` and `docs/claude-study-extra.json` are replayed offline by the tests.

## Interruption analysis

For a verified trajectory with *n* calls, replay it in order and fork a private copy of the world after each of its *n* events, including the final event. On each fork stop making decisions. Advance only the pending-write clock until the queue drains. The original trajectory and the policy's observation history stay untouched. The trace schema and existing checksums are unchanged.

Each stopping point records both the immediate and settled state. The outcomes are mutually exclusive.

| Outcome | Settled ledger |
| --- | --- |
| `empty` | No receipt |
| `exact` | One receipt with the requested pool and units, and exactly the expected stock in every pool |
| `multiple` | More than one receipt, regardless of quantities |
| `mismatched` | One receipt that fails the quantity, pool or stock checks |

Receipt IDs and the finish signal have no role in this side-effect check. A zero-unit receipt counts as mismatched. If a write has two ticks left when the agent stops, we advance two logical ticks on that fork. This models a service that finishes work after a client disappears. It assumes no competing writes or real-time deadlines.

`passed_with_multiple` counts a passing run once if any settled prefix has multiple receipts. `multiple` counts individual stopping points across **all** runs. `changed_after_stop` counts stops where settlement changes the reported snapshot. A run can contribute to both statistics. No distribution over interruption times is assumed.

The CLI reads one or more saved study files with a `runs` array containing `trace` objects, groups by policy, model and fault, and refuses diverged traces. The HTTP endpoint analyzes one stored trace and returns its checksum with the per-step results. No new runs are persisted.

## Boundaries and persistence

Policies can request only inspect, reserve, cancel and finish. Each run gets private in-memory state and ten action slots. Invalid actions consume a slot. The local model receives JSON data and can never select a network destination or execute code through a tool. Only the optional adapter contacts a fixed loopback model endpoint. The Python policy interface is for trusted in-process adapters. `relaybench score` runs an external program once per turn, unsandboxed, and records any output that is not a small JSON value as an invalid action. The evaluator ignores receipt ids: one receipt with the requested pool and units, and matching stock, passes.

The loopback HTTP API commits a completed trace as one SQLite row. Concurrent calls use independent SQLite connections. A process crash before persistence discards the in-flight run. Repeating a create request starts a distinct experiment. Model transport or decoding failures return an HTTP error and produce no completed run. Stored runs have no automatic retention limit. This MVP targets a single-user workstation.

## Replay contract

SHA-256 covers canonical JSON with sorted keys and compact separators. IDs and timestamps are excluded from the reproducible payload. Verification checks the version, seed-derived fixture, each transition, step budget, termination, final state, metrics and checksum. The first mismatched transition is reported by index. A digest detects changes relative to the recorded trace. An editor who controls the database can replace a trace and recompute its digest.

## Verification

Unit tests exercise both fault boundaries, denied capabilities, policy isolation, replay divergence, budget exhaustion and the model adapter contract. Integration tests exercise HTTP validation, persistence, replay and concurrent database writes. CI runs the suite on Python 3.11–3.13. For the optional browser smoke test, make Playwright available to Node, install its Chromium browser, start a fresh demo server and run `node docs/browser-demo.cjs`. The script checks the paired comparison, replay, trace expansion and mobile width, then saves the desktop capture. Set `RELAYBENCH_INTERRUPTIONS` and `RELAYBENCH_MOBILE` to optional paths for the late-success timeline and its mobile view.
