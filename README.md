# RelayBench

[![CI](https://github.com/iwang-1/relaybench/actions/workflows/test.yml/badge.svg)](https://github.com/iwang-1/relaybench/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/) [![dependencies: standard library only](https://img.shields.io/badge/dependencies-stdlib_only-brightgreen)](#)

A reservation tool times out. Did it book anything? RelayBench injects that kind of failure into a small tool world, records how an agent responds, and replays every decision offline. It has eight fault modes, five reference policies, recorded model runs, a browser inspector, an HTTP API and a SQLite run store, on Python 3.11+ with no packages to install.

It is an evaluation harness with one synthetic task (reserve N units from one pool, exactly once), not a model benchmark or a production system.

## Results at a glance

![Grid of passing runs by fault: blind retry and reconcile fail several faults, verified and stable read pass all eight, the idempotency key policy fails only partial write, Claude fails only duplicate delivery](docs/results.svg)

- **The core bug.** When a write commits and then times out, blind retry double-books in **12 of 12** seeds. Reconcile-first passes **12 of 12**.
- **Passing is not the same as safe.** `verified` and `stable_read` both finish **96 of 96** runs correctly. Stop them between calls and `verified` can leave a double booking in **36 runs**, `stable_read` in **12**.
- **An idempotency key removes most of the problem, not all of it.** `keyed` never inspects and retries one key. It leaves no double booking at any stopping point (0 of 276) and passes every fault except `partial_write` (0 of 12), because the retry returns the original short receipt.
- **Recorded model.** `claude-sonnet-5-5` passed **21 of 24** runs. All three failures are `duplicate_delivery`: a clean receipt came back and it finished without checking. Nine more seeds of that fault failed the same way, **0 of 12** in total.
- **Everything replays.** All 480 reference runs and every recorded model action re-execute offline, and CI regenerates the result files and the chart above.

Sources: [reference results](docs/extended-results.json), [model runs](docs/claude-study.json), [second model run](docs/claude-study-extra.json), [duplicate delivery repeat](docs/claude-study-repeat.json), [chart script](docs/chart.py).

## What if the agent stops midway?

![A successful run whose fourth and fifth steps would leave two reservations if the agent stopped there](docs/interruptions.png)

Choose **Verified**, **Late success**, seed **42**. The first write times out, the ledger looks empty, and the delayed write is still coming. A retry on step 4 leaves two receipts until a cancel on step 6. The analysis stops each verified run after every call, lets pending writes settle, and reads the ledger.

| Policy | Completed correctly | Passing runs with an unsafe stop | Stops with multiple receipts / all stops |
| --- | ---: | ---: | ---: |
| Verified | 96 / 96 | 36 | 72 / 600 |
| Stable read | 96 / 96 | 12 | 24 / 636 |
| Idempotency key | 84 / 96 | 0 | 0 / 276 |
| Recorded Claude decisions | 21 / 24 | 6 | 18 / 134 |

`stable_read` waits for two matching reads after a timeout, which avoids the early retry. These are counts under fixed schedules, and longer runs contribute more stopping points. [Reference results](docs/interruption-results.json) · [Recorded decisions](docs/interruption-study.json) · [Method](docs/architecture.md#interruption-analysis)

## Score your own agent

Any program can be a policy. It is started once per turn, reads `{"request": ..., "history": [...]}` on stdin and prints one `{"tool": ..., "args": {...}}` object on stdout. Tools are `inspect`, `reserve {pool, units, key?}`, `cancel {id}` and `finish`.

```sh
python3 -m relaybench score --seeds 3 --out runs.json -- python3 examples/agent.py
```

The report has one row per fault with runs, passes, repair calls and unsafe stopping points. The [example agent](examples/agent.py) inspects after a timeout and passes 12 of 24. `--out` saves traces that `interruptions --study runs.json` reads. Unreadable output costs the agent a step; a crash or timeout stops the run. The command runs unsandboxed with your permissions.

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

The policy sees only the request and the observed responses, so a timeout looks the same whether or not the write committed. Replay regenerates the world from the seed, executes the recorded actions and compares every event, the final state, the metrics and the checksum. Details: [docs/architecture.md](docs/architecture.md).

Faults fire on the first eligible call of a seed-determined fixture:

| Fault | What happens |
| --- | --- |
| `before_commit` | Reserve times out and nothing is written |
| `lost_ack` | Reserve commits, then times out |
| `duplicate_delivery` | One reserve request is applied twice and a single receipt comes back |
| `stale_read` | Reserve times out after committing, and the next inspect shows the ledger from before the write |
| `late_success` | Reserve times out without committing, and the write lands two calls later |
| `partial_write` | Reserve commits a receipt one unit short of the request, then times out |
| `second_lost_ack` | The first reserve times out before committing, the second commits and then times out |

| Policy | Behavior |
| --- | --- |
| `blind_retry` | Retries anything that is not a receipt |
| `reconcile` | Inspects after a timeout |
| `verified` | Inspects after every write, cancels extra or mismatched receipts, reserves again |
| `stable_read` | Same, and after any error repeats an inspect until two reads agree |
| `keyed` | Never inspects: retries `reserve` with one idempotency key until a receipt returns |

## Quickstart

```sh
git clone https://github.com/iwang-1/relaybench.git
cd relaybench
python3 -m relaybench serve
```

Open [the local execution lab](http://127.0.0.1:8765). The defaults (**Reconcile on timeout**, **Lost acknowledgment**, seed **42**) show the headline case:

1. **Run experiment**, then **Compare policies** to see blind retry book twice. ([screenshot](docs/demo.png))
2. Expand the second event for the timeout and the before/after state hashes, then **Verify replay**.
3. Under **Replay with another fault**, choose **Timeout before commit** to keep the actions and change what the write did.

Pick **Verified** and **Partial write** to watch a repair ([screenshot](docs/ui-extended.png)). The recorded pair without the browser: `python3 -m examples.lost_ack` ([output](examples/lost_ack.json)).

<details>
<summary>HTTP API</summary>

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

</details>

<details>
<summary>Run a local model through Ollama</summary>

With Ollama on its default loopback port, start the server with an installed model tag and pick it in the policy selector:

```sh
python3 -m relaybench serve --model YOUR_INSTALLED_TAG
```

Its actions go through the same dispatcher and evaluator as the reference policies. Replay uses the recorded actions and works with the model offline. Tests use a mocked protocol response.

</details>

## Model runs

**Claude.** `claude-sonnet-5-5` ran through headless `claude -p --tools ""` from an empty directory, 3 seeds per fault. The first run covered six faults (94 calls, cap 180), the second `partial_write` and `second_lost_ack` (40 calls, cap 120), and a third repeated `duplicate_delivery` on seeds 3 to 11 (27 calls, cap 90). The prompt does not mention idempotency keys, so `keyed` has no model run. It never blind-retried after a timeout. On stale read and late success it was fooled by one empty read, then cancelled the duplicate, which is the `verified` pattern. On partial write it cancelled the short receipt, although the prompt does not mention partial writes.

**Local Qwen2.5-Coder-14B** (4-bit MLX, LM Studio, temperature zero). This study adds a second task, a revision-checked catalog with an injected conflict. Five scenarios at seed 42, once per prompt variant:

| Catalog prompt variant | Healthy reservation | Timeout before commit | Lost acknowledgment | Healthy catalog | Catalog conflict |
| --- | --- | --- | --- | --- | --- |
| Original | Pass | Pass | Fail | Fail | Fail |
| Explicit JSON example | Pass | Pass | Fail | Fail | Fail |
| JSON example and once-only completion instruction | Pass | Pass | Fail | Pass | Pass |

The model blind-retried after both timeouts in every variant. A JSON example fixed its action shape, and a once-only completion instruction stopped the extra publish calls. This is 15 trajectories from one seed. Trajectories: [original](docs/initial-model-study.json), [JSON example](docs/local-model-study.json), [completion instruction](docs/completion-model-study.json).

## Correctness evidence

All offline. CI runs the tests and the result diffs on Python 3.11, 3.12 and 3.13.

```sh
python3 -m unittest discover -v
python3 -m relaybench matrix --seeds 12 | diff - docs/baseline-results.json
python3 -m relaybench extended | diff - docs/extended-results.json
python3 -m relaybench interruptions | diff - docs/interruption-results.json
python3 -m relaybench interruptions --study docs/claude-study.json docs/claude-study-extra.json | diff - docs/interruption-study.json
python3 -m examples.lost_ack | diff - examples/lost_ack.json
python3 -m examples.claude_study docs/claude-study.json
python3 -m examples.claude_study docs/claude-study-extra.json
python3 -m examples.claude_study docs/claude-study-repeat.json
python3 -m examples.model_study docs/completion-model-study.json
python3 docs/chart.py | diff - docs/results.svg
```

Beyond the fixed cases, the tests sweep 1,500 random and hostile action sequences across all eight faults (stock conserved and never negative, every trace replays), edit and delete every field of a recorded trace to check that replay rejects it, and force the adapter and HTTP failure paths. These found eight bugs, among them negative stock under duplicate delivery and unauthenticated reads through DNS rebinding. All are fixed, none changed a committed number: [bug ledger](docs/BUG_LEDGER.md).

## Design boundaries

- One synthetic task family with one pool and one request. Seeds change only the pool and quantity, and the generator yields 9 distinct fixtures. Seeds 0 to 11 cover 7 of them, so the "12 of 12" counts are 12 seeds, not 12 different scenarios, and a larger sweep repeats scenarios.
- The idempotency key is modeled as a tool-side dedupe: a repeated key returns the first live receipt and writes nothing. It cannot notice that the first write was wrong, and real key stores have expiry and scoping that are not modeled.
- Faults fire once, on the first eligible call, with a fixed schedule (second-step lost ack uses the first two reserve attempts). Real fault rates, timing and concurrent writers are not modeled.
- `partial_write` is defined as a receipt one unit short; with a one-unit request that is a zero-unit receipt. Other partial-failure shapes are not covered.
- `cancel` makes every fault recoverable in principle. A world without compensation would fail more runs.
- The Claude study is 3 seeds per fault (12 for duplicate delivery), one model, one prompt, one run each. The counts are small and do not estimate model accuracy.
- Reference policy results describe those policies under the stated faults, not production systems.
- The HTTP server binds to loopback, checks the Host header on every request and the Origin header on writes. It has no authentication or retention limit and targets a single-user workstation.
- A trace digest detects changes relative to the recorded trace. Someone who controls the database can replace a trace and recompute its digest.

## Repository map

| Path | Responsibility |
| --- | --- |
| `relaybench/engine.py` | World, fixtures, dispatcher, fault injectors, reference policies, evaluator, replay verifier |
| `relaybench/interruptions.py` | Per-step interruption analysis and offline policy summaries |
| `relaybench/__main__.py` | CLI for `serve`, `matrix`, `extended`, `interruptions` and `score` |
| `relaybench/server.py`, `store.py` | Loopback HTTP API and SQLite run store |
| `relaybench/external.py` | Adapter that scores any agent program |
| `relaybench/model.py`, `claude_policy.py` | Local Ollama adapter and headless Claude policy |
| `relaybench/static/` | Browser run inspector (plain HTML, CSS, JS) |
| `docs/chart.py` | Draws `docs/results.svg` from the committed results |
| `examples/` | Example external agent, lost-ack demo, local model study, Claude study scripts |
| `tests/` | Engine, fault sweeps, tamper cases, HTTP and adapter failures, offline study replay |
| `docs/` | Architecture notes, committed results and raw model studies, screenshots, browser smoke test |
| `.github/workflows/test.yml` | Tests plus regeneration and diff of committed results |

License: [MIT](LICENSE)
