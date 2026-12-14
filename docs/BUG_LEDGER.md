# Bug ledger

Bugs found by adding property sweeps, tamper cases and failure tests (December 2026). All are fixed and each has a regression test. None changed a committed result: the result files, the recorded model studies and the chart still regenerate identically.

| # | Bug | Effect | Fix | Test |
| --- | --- | --- | --- | --- |
| 1 | `duplicate_delivery` checked stock once for two writes | An agent asking for more than half a pool drove its stock negative | The second delivery is stock-checked | `tests/test_properties.py` |
| 2 | The evaluator required receipt id 1 | An agent that cancelled the first copy of a duplicate and kept the second was failed, although ledger and stock were correct | Compare pool and units only | `tests/test_properties.py` |
| 3 | Agent output that is not JSON (NaN, sets, bytes, very deep nesting) was not handled | The run crashed, or saved a trace that no longer replayed | Recorded as an invalid action | `tests/test_properties.py` |
| 4 | `replay` assumed a well-formed trace | A missing or mistyped field raised instead of reporting a divergence | Reports `malformed` | `tests/test_tamper.py` |
| 5 | GET requests did not check the `Host` header | A page using DNS rebinding could read stored runs from the local server | Same check as POST | `tests/test_api_errors.py` |
| 6 | A truncated HTTP response from the local model was not caught | The request handler died instead of answering 502 | Catch `HTTPException` | `tests/test_adapters.py` |
| 7 | The Claude adapter leaked raw exceptions (timeout, missing binary, unexpected JSON) | A study run ended with a traceback instead of one error type | Raise `RuntimeError` | `tests/test_adapters.py` |
| 8 | A deeply nested model reply raised `RecursionError` while parsing | The run crashed | Recorded as invalid output | `tests/test_adapters.py` |

A run database written before fix 2 could hold a model run that now replays as a divergence in `evaluation`, if that run had cancelled receipt 1 and kept another.
