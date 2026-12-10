# RelayBench

[![CI](https://github.com/iwang-1/relaybench/actions/workflows/test.yml/badge.svg)](https://github.com/iwang-1/relaybench/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/) [![dependencies: standard library only](https://img.shields.io/badge/dependencies-stdlib_only-brightgreen)](#)

An execution and evaluation lab for tool-using agents. A reservation tool times out. Did the write happen? Give two agents the same inventory, the same request and the same timeout, then inspect the first decision that changes the outcome.

## At a glance

- **Shows the bug that kills agent reliability.** When a tool times out after its write already committed, a blind-retry policy double-books the reservation in **12 of 12** seeds; a reconcile-first policy passes **12 of 12**.
- **Deterministic replay.** All **72** recorded trajectories reproduce exactly from their saved actions, so any failure can be re-inspected offline.
- **Local LLM study.** On Qwen2.5-Coder-14B, two prompt changes took catalog-conflict recovery from fail to pass; the model still blind-retried after timeouts. 15 trajectories, one seed.
- Browser run inspector, HTTP API and SQLite run store, built with the Python standard library only.

## See the failure on GitHub

The request is for **one unit from delta**. On step 2 the tool records the reservation, then returns a timeout. Both policies see the same error. Their next action determines the outcome.

| After the timeout | Next tool call | Receipts at completion | Task verdict |
| --- | --- | --- | --- |
| Reconcile on timeout | Inspect the ledger, find receipt 1 | 1 | Pass |
| Blind retry | Reserve one more unit, receive receipt 2 | 2 | Fail |

[Inspect the recorded actions, receipts and replay digests](examples/lost_ack.json). To regenerate this pair, run `python3 -m examples.lost_ack` from the repository root.

![Run inspector showing a lost acknowledgment, four tool calls, one committed write and a verified replay](docs/demo.png)

## Run the demo

Requires Python 3.11+ with SQLite JSON support. The baseline demo uses the Python standard library and runs offline.

```sh
python3 -m relaybench serve
```

Open [the local execution lab](http://127.0.0.1:8765). Leave **Reconcile on timeout**, **Lost acknowledgment** and seed **42** selected. Click **Run experiment**, then **Compare policies**. Expand the second event to inspect the timeout and the before/after state hashes. Select the failed blind-retry run in history and click **Verify replay**. Its two reservations reproduce exactly. The evaluator still marks it failed.

### Change the fault and keep the decisions fixed

Select the reconciled lost-acknowledgment run. Under **Replay with another fault**, choose **Timeout before commit** and click **Compare outcomes**. Both worlds return the same timeout on step 2, but only the original world has a receipt. The agent can first observe the difference when it inspects the ledger on step 3. Replaying its recorded finish action leaves the alternate world with zero reservations. A fresh policy run can choose to retry after inspecting that empty ledger.

## Reproduce the results

```sh
python3 -m unittest discover -v
python3 -m relaybench matrix --seeds 12
```

Task success across seeds 0–11 in the committed [result file](docs/baseline-results.json):

| Deterministic policy | Healthy tool | Timeout before commit | Lost acknowledgment |
| --- | ---: | ---: | ---: |
| Blind retry | 12/12 | 12/12 | 0/12 |
| Reconcile on timeout | 12/12 | 12/12 | 12/12 |

All 72 recorded trajectories verified on replay. Seeds vary the pool and quantity within one synthetic task family. These counts describe reference-policy behavior under the specified fault schedule. They do not estimate model accuracy or production fault rates.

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
| POST | /api/runs/{id}/replay | Verified digest or first divergence |

```sh
curl -s http://127.0.0.1:8765/api/runs -H 'Content-Type: application/json' \
  -d '{"seed":42,"policy":"blind_retry","fault":"lost_ack"}'
```

Runs are stored in `.relaybench/runs.sqlite3`. Use `--db PATH` to isolate a session. See [architecture and operational boundaries](docs/architecture.md) for trace semantics, persistence and coverage.

## Local model recovery study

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
