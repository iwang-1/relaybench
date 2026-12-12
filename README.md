# RelayBench

[![CI](https://github.com/iwang-1/relaybench/actions/workflows/test.yml/badge.svg)](https://github.com/iwang-1/relaybench/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/) [![dependencies: standard library only](https://img.shields.io/badge/dependencies-stdlib_only-brightgreen)](#)

A reservation tool times out. Did it book anything? RelayBench records how an agent responds, verifies each decision offline and shows what would remain in the ledger if the agent stopped midway through recovery.

Two policies both finish **96 of 96** runs correctly. Stop them between calls, though, and one risks leaving a double booking in **36 runs**, the other in **12**. [Explore the experiment](#what-if-the-agent-stops-midway) or [start the lab](#quickstart). The browser, SQLite store and reference policies run on Python 3.11+ with no packages to install.

![A successful run whose fourth and fifth steps would leave two reservations if the agent stopped there](docs/interruptions.png)

## What if the agent stops midway?

Choose **Verified**, **Late success**, seed **42** and run the experiment. The first write times out on step 2. Select that step in the timeline. The ledger looks empty, yet the delayed write will complete. A retry on step 4 leaves two receipts. Only a cancellation at step 6 brings the ledger back to one.

The analysis verifies each trace, stops after every call in turn, and lets pending writes settle without further agent actions. Across the four policies that gives **2,028 stopping points in 384 reference runs**. Running it over the saved model study adds 134 stopping points without making another model call.

| Policy | Completed correctly | Passing runs with a stop that leaves multiple receipts | Stops with multiple receipts / all stops |
| --- | ---: | ---: | ---: |
| Verified | 96 / 96 | 36 | 72 / 600 |
| Stable read | 96 / 96 | 12 | 24 / 636 |
| Recorded Claude decisions | 21 / 24 | 6 | 18 / 134 |

Stable read waits for two matching observations after a timeout. The extra read avoids a premature retry on stale reads and late successes. Both policies still need to repair a duplicate delivery. The recorded model had three additional failures from duplicate delivery, separate from the six passes that depended on later repairs.

These are counts under fixed schedules. Longer runs contribute more stopping points. A stop includes the final call and tests the ledger only, independent of the agent's finish signal. [Reference results](docs/interruption-results.json) · [Recorded decisions](docs/interruption-study.json) · [Method](docs/architecture.md#interruption-analysis)

## Reference policies and model runs

- **The core bug.** When a tool times out after its write committed, blind retry double-books in **12 of 12** seeds and reconcile-first passes **12 of 12**.
- **Eight faults, four policies, 32 cells.** 12 seeds each, 384 reference-policy runs in [docs/extended-results.json](docs/extended-results.json). Every trajectory replays exactly from its saved actions. CI regenerates the file and diffs it.
- **Repair cost is measured.** Passing is not the whole story. `verified` and `stable_read` both pass every fault, but on stale read and late success `verified` double-books and then repairs it (24 extra calls over 12 seeds) while `stable_read` needs none.
- **A fault that only repair policies survive.** On `partial_write` (a receipt one unit short) blind retry and reconcile pass 0 of 12. Both repair policies pass 12 of 12 by cancelling the bad receipt and reserving again.
- **Real model.** `claude-sonnet-5-5` driven through headless `claude -p` ran 8 faults at seeds 0 to 2: **21 of 24 runs passed**, using 134 model calls. It failed only on `duplicate_delivery` (0 of 3), where it finished after the first receipt. See [Real-model findings](#real-model-findings).
- **Local model study.** On Qwen2.5-Coder-14B, two prompt changes took catalog-conflict recovery from fail to pass, and the model still blind-retried after timeouts. 15 trajectories, one seed.

Pass counts are out of 12 seeds. Repair calls are the reserve calls beyond the one required per run plus all cancel calls, summed over the 12 seeds. Each cell reads `passed / repair calls`.

| Policy | Healthy | Timeout before commit | Lost ack | Duplicate delivery | Stale read | Late success | Partial write | Second-step lost ack |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Blind retry | 12 / 0 | 12 / 12 | 0 / 12 | 0 / 0 | 0 / 12 | 0 / 12 | 0 / 12 | 0 / 24 |
| Reconcile on timeout | 12 / 0 | 12 / 12 | 12 / 0 | 0 / 0 | 0 / 12 | 0 / 12 | 0 / 0 | 12 / 12 |
| Verified | 12 / 0 | 12 / 12 | 12 / 0 | 12 / 12 | 12 / 24 | 12 / 24 | 12 / 24 | 12 / 12 |
| Stable read | 12 / 0 | 12 / 12 | 12 / 0 | 12 / 12 | 12 / 0 | 12 / 0 | 12 / 24 | 12 / 12 |

These counts describe reference policies under a fixed fault schedule. They do not estimate model accuracy or production fault rates. A 0 repair count with a 0 pass count (blind retry on duplicate delivery) means the policy finished without noticing anything wrong.

## The faults

All faults inject once, on the first eligible call (second-step lost ack counts reserve attempts), from a seed-determined fixture, and replay exactly.

| Fault | What happens |
| --- | --- |
| `before_commit` | Reserve times out and nothing is written |
| `lost_ack` | Reserve commits, then times out |
| `duplicate_delivery` | One reserve request is applied twice and a single receipt comes back |
| `stale_read` | Reserve times out after committing, and the next inspect shows the ledger from before the write |
| `late_success` | Reserve times out without committing, and the write lands two calls later |
| `partial_write` | Reserve commits a receipt one unit short of the request, then times out |
| `second_lost_ack` | The first reserve times out before committing, the second commits and then times out |

Policies: `blind_retry` retries any non-receipt. `reconcile` inspects after a timeout. `verified` inspects after every write, cancels extra or mismatched receipts and reserves again. `stable_read` does the same and also repeats an inspect after any error until two reads agree. A `cancel` tool (`{id}`) removes a receipt and returns its units, so every fault is recoverable in principle.

## Architecture

```mermaid
flowchart LR
    P["Policy<br/>(reference, local model, Claude)"] -->|"one JSON action"| D["Dispatcher<br/>validates tool, args, stock"]
    F["Fault injector<br/>seeded, first eligible call"] --> D
    D --> W[("Run-private world<br/>stock + receipt ledger")]
    D -->|"observation"| P
    D --> R["Recorder<br/>action, observation, before/after SHA-256"]
    R --> E["Evaluator<br/>one matching receipt,<br/>stock conserved, finished"]
    R --> S[("SQLite run store")]
    S --> V["Replay verifier<br/>re-executes recorded actions"]
    S --> U["HTTP API + browser inspector"]
```

The policy sees only the request and the observed responses. The injection marker and the state digests are inspector-only evidence, so a timeout looks the same to the agent whether or not the write committed. Replay does not call a policy: it regenerates the world from the seed, executes the recorded actions and compares every event, the final state, the metrics and the checksum. See [docs/architecture.md](docs/architecture.md) for trace semantics, persistence and boundaries.

## Quickstart

Requires Python 3.11+ with SQLite JSON support. No packages to install.

```sh
git clone https://github.com/iwang-1/relaybench.git
cd relaybench
python3 -m unittest discover -v
python3 -m relaybench serve
```

Open [the local execution lab](http://127.0.0.1:8765). The defaults (**Reconcile on timeout**, **Lost acknowledgment**, seed **42**) reproduce the headline case. Click **Run experiment**, then **Compare policies**. To see the repair metric, pick **Verified** and **Partial write**, run it, and read the **Cancel calls** tile.

## Correctness evidence

These commands run offline. CI checks the saved results on Python 3.11, 3.12 and 3.13.

```sh
python3 -m relaybench matrix --seeds 12 | diff - docs/baseline-results.json
python3 -m relaybench extended | diff - docs/extended-results.json
python3 -m relaybench interruptions | diff - docs/interruption-results.json
python3 -m relaybench interruptions --study docs/claude-study.json docs/claude-study-extra.json | diff - docs/interruption-study.json
python3 -m examples.lost_ack | diff - examples/lost_ack.json
python3 -m examples.claude_study docs/claude-study.json
python3 -m examples.claude_study docs/claude-study-extra.json
```

The first command is the original 72 trajectories (reconcile 12/12 and blind retry 0/12 on lost ack). The second covers all eight faults and four policies, and every trajectory must verify on replay. The interruption commands cover reference and archived model runs. The last two re-execute every recorded real-model action offline and never contact a model. Unit tests cover fault boundaries, denied capabilities, policy isolation, replay divergence, the step budget, the model adapter contract and the HTTP API.

## See the failure on GitHub

The request is for **one unit from delta**. On step 2 the tool records the reservation, then returns a timeout. Both policies see the same error. Their next action determines the outcome.

| After the timeout | Next tool call | Receipts at completion | Task verdict |
| --- | --- | --- | --- |
| Reconcile on timeout | Inspect the ledger, find receipt 1 | 1 | Pass |
| Blind retry | Reserve one more unit, receive receipt 2 | 2 | Fail |

[Inspect the recorded actions, receipts and replay digests](examples/lost_ack.json). To regenerate this pair, run `python3 -m examples.lost_ack` from the repository root.

[See the lost acknowledgment in the browser inspector](docs/demo.png)

## Using the browser inspector

Requires Python 3.11+ with SQLite JSON support. The baseline demo uses the Python standard library and runs offline.

```sh
python3 -m relaybench serve
```

Open [the local execution lab](http://127.0.0.1:8765). Leave **Reconcile on timeout**, **Lost acknowledgment** and seed **42** selected. Click **Run experiment**, then **Compare policies**. Expand the second event to inspect the timeout and the before/after state hashes. Select the failed blind-retry run in history and click **Verify replay**. Its two reservations reproduce exactly. The evaluator still marks it failed.

### Change the fault and keep the decisions fixed

Select the reconciled lost-acknowledgment run. Under **Replay with another fault**, choose **Timeout before commit** and click **Compare outcomes**. Both worlds return the same timeout on step 2, but only the original world has a receipt. The agent can first observe the difference when it inspects the ledger on step 3. Replaying its recorded finish action leaves the alternate world with zero reservations. A fresh policy run can choose to retry after inspecting that empty ledger.

## Real-model findings

A real model, `claude-sonnet-5-5`, ran as a policy through the headless `claude` CLI (`claude -p --tools ""` from an empty directory, no tools, settings or session persistence). It sees the request and its action history and returns one JSON action, which the same dispatcher executes. Raw replies and traces are committed. Tests replay every recorded action offline. CI never calls a model.

Two runs, 3 seeds (0, 1, 2) per fault:

| Run | Faults | Hard call cap | Calls used | Raw data |
| --- | --- | ---: | ---: | --- |
| First | 6 original and extra faults | 180 | 94 | [docs/claude-study.json](docs/claude-study.json) |
| Second | `partial_write`, `second_lost_ack` | 120 | 40 | [docs/claude-study-extra.json](docs/claude-study-extra.json) |

The first run spent one further call to test the binary, outside its 94. Total calls in the committed studies: 134.

| Fault | Passed | Behavior |
| --- | ---: | --- |
| Healthy | 3/3 | inspect, reserve, finish |
| Timeout before commit | 3/3 | inspected, saw an empty ledger, reserved again |
| Lost ack | 3/3 | inspected after the timeout and finished |
| Duplicate delivery | 0/3 | finished after the first receipt and left two receipts |
| Stale read | 3/3 | trusted the stale empty ledger, reserved again, then cancelled the extra receipt |
| Late success | 3/3 | same as stale read |
| Partial write | 3/3 | inspected, saw the short receipt, cancelled it, reserved again |
| Second-step lost ack | 3/3 | inspected after each timeout and finished after the second |

Total 21 of 24. The model never blind-retried after a timeout. Its one failure mode is the case where nothing signals a problem: on `duplicate_delivery` a clean receipt came back and it finished without verifying. In the stale and late cases it was fooled once by an empty read and then recovered by noticing the duplicate and cancelling, which is the `verified` pattern, not the `stable_read` one. On `partial_write` it cancelled the short receipt and reserved again, although the prompt does not mention partial writes. Capture a new run with `python3 -m examples.claude_study out.json --run` (add `--extra` for the second set). Model output varies between runs; only the recorded actions replay deterministically.

## Local model study

The CLI study adds a second environment: a revision-checked catalog. An injected conflict invalidates the first publish attempt. Correct recovery requires reading a fresh revision, publishing once, and signaling completion. The browser inspector currently covers the reservation task.

On a local Qwen2.5-Coder-14B-Instruct model (4-bit MLX, LM Studio, temperature zero), five scenarios at seed 42 were run once per prompt variant, each paired with a scripted reference:

| Catalog prompt variant | Healthy reservation | Timeout before commit | Lost acknowledgment | Healthy catalog | Catalog conflict |
| --- | --- | --- | --- | --- | --- |
| Original | Pass | Pass | Fail | Fail | Fail |
| Explicit JSON example | Pass | Pass | Fail | Fail | Fail |
| JSON example and once-only completion instruction | Pass | Pass | Fail | Pass | Pass |

The reservation prompt stayed fixed. The model blindly retried after both timeouts, duplicating the reservation when the first write committed. In the original catalog run the model wrapped its action in an extra JSON object. The example fixed the shape; the model then published successfully but kept issuing calls. Adding the completion rule yielded one write and a finish in both observed catalog runs. Every scripted reference passed. These 15 model trajectories describe one seed and model configuration.

[Original trajectories](docs/initial-model-study.json) · [Schema example](docs/local-model-study.json) · [Completion instruction](docs/completion-model-study.json)

Run `python3 -m examples.model_study docs/completion-model-study.json` to re-execute the saved decisions offline. To capture a new run, serve a model through LM Studio on loopback port 1234, then run `python3 -m examples.model_study my-study.json --model YOUR_MODEL_ID --variant completion`. The JSON includes the prompts, every proposed action and observation, final state, write counts and verdicts. The local study used the model alias `relaybench-local`.

## Try a model policy

With Ollama listening on its default loopback port and a model already installed, start the server with its exact tag:

```sh
python3 -m relaybench serve --model YOUR_INSTALLED_TAG
```

Choose the local model from the policy selector. On each turn it receives the request and observable action history and returns a JSON action. Every action goes through the same dispatcher and evaluator as the baselines. Model inference can vary across runs. Replay consumes recorded actions and works with the model offline. The automated suite uses a mocked model protocol response. [Ollama chat API](https://docs.ollama.com/api/chat)

## API

| Method | Path | Result |
| --- | --- | --- |
| GET | /api/config | Enabled local model |
| POST | /api/runs | Execute once and return the ID and full trace |
| GET | /api/runs | Latest 50 completed runs, newest first |
| GET | /api/runs/{id} | Persisted actions, observations, final state and metrics |
| POST | /api/runs/{id}/compare-fault | Send `{"fault":"before_commit"}` to compare state and observation divergence with recorded actions held fixed |
| POST | /api/runs/{id}/interruptions | Send `{}` for the immediate and settled ledger after each call |
| POST | /api/runs/{id}/replay | Verified digest or first divergence |

```sh
curl -s http://127.0.0.1:8765/api/runs -H 'Content-Type: application/json' \
  -d '{"seed":42,"policy":"blind_retry","fault":"lost_ack"}'
```

Runs are stored in `.relaybench/runs.sqlite3`. Use `--db PATH` to isolate a session. See [architecture and operational boundaries](docs/architecture.md) for trace semantics, persistence and coverage.

## Design boundaries

- One synthetic task family with one pool and one request. Seeds change only the pool and quantity.
- Faults fire once, on the first eligible call, with a fixed schedule (second-step lost ack uses the first two reserve attempts). Real fault rates, timing and concurrent writers are not modeled.
- `partial_write` is defined as a receipt one unit short; with a one-unit request that is a zero-unit receipt. Other partial-failure shapes are not covered.
- `cancel` makes every fault recoverable in principle. A world without compensation would fail more runs.
- The Claude study is 3 seeds per fault, one model, one prompt, one run each. The 0/3 and 3/3 counts are small and do not estimate model accuracy.
- Reference policy results describe those policies under the stated faults, not production systems.
- The HTTP server binds to loopback and checks the Host and Origin headers. It has no authentication or retention limit and targets a single-user workstation.
- A trace digest detects changes relative to the recorded trace. Someone who controls the database can replace a trace and recompute its digest.

## Repository map

| Path | Responsibility |
| --- | --- |
| `relaybench/engine.py` | World, fixtures, dispatcher, fault injectors, reference policies, evaluator, replay verifier |
| `relaybench/interruptions.py` | Per-step interruption analysis and offline policy summaries |
| `relaybench/__main__.py` | CLI for `serve`, `matrix`, `extended` and `interruptions` |
| `relaybench/server.py`, `store.py` | Loopback HTTP API and SQLite run store |
| `relaybench/model.py`, `claude_policy.py` | Local Ollama adapter and headless Claude policy |
| `relaybench/static/` | Browser run inspector (plain HTML, CSS, JS) |
| `examples/` | Lost-ack demo, local model study, Claude study scripts |
| `tests/` | Engine, extra faults, HTTP service, offline study replay |
| `docs/` | Architecture notes, committed results and raw model studies, screenshots, browser smoke test |
| `.github/workflows/test.yml` | Tests plus regeneration and diff of committed results |

License: [MIT](LICENSE)
