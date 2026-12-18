"""Versioned reservation world, capability dispatcher, and replay verifier."""
import hashlib
import json
from copy import deepcopy

VERSION = 1
LIMIT = 10
FAULTS = ("none", "before_commit", "lost_ack")
POLICIES = ("reconcile", "blind_retry", "ollama")
# Added after the original three faults; the committed baseline matrix still covers only FAULTS.
EXTRA_FAULTS = ("duplicate_delivery", "stale_read", "late_success")
# partial_write commits a receipt one unit short; second_lost_ack fails the first write cleanly, then loses the second ack.
MORE_FAULTS = ("partial_write", "second_lost_ack")
ALL_FAULTS = FAULTS + EXTRA_FAULTS + MORE_FAULTS
EXTRA_POLICIES = ("verified", "stable_read", "keyed")
MODEL_POLICIES = ("ollama", "external", "claude")


def digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def fixture(seed):
    if type(seed) is not int or not 0 <= seed <= 999999:
        raise ValueError("seed must be an integer from 0 to 999999")
    pool = ["atlas", "cedar", "delta"]
    offset = int(digest(seed)[:8], 16) % len(pool)
    units = 1 + seed % 3
    return {"request": {"pool": pool[offset], "units": units},
            "stock": {name: 3 * units for name in pool}, "receipts": []}


def action(tool, **args):
    return {"tool": tool, "args": args}


def dispatch(world, call, fault, injected):
    """Only validated data capabilities touch the run-private world."""
    mature(world)
    if not isinstance(call, dict) or set(call) != {"tool", "args"}:
        return {"error": "invalid_action"}, False
    name, args = call["tool"], call["args"]
    if not isinstance(args, dict):
        return {"error": "invalid_arguments"}, False
    if name in ("inspect", "finish") and not args:
        if name == "inspect":
            view = world.pop("stale", None)  # stale_read: one inspect sees the pre-write ledger
            if view:
                return view, False
            return {"stock": world["stock"].copy(), "receipts": deepcopy(world["receipts"])}, False
        return {"finished": True}, False
    if name == "cancel" and set(args) == {"id"}:
        found = [r for r in world["receipts"] if r["id"] == args["id"]]
        if type(args["id"]) is not int or not found:
            return {"error": "not_found"}, False
        world["receipts"].remove(found[0])
        if "keys" in world:  # a cancelled receipt frees its key
            world["keys"] = {k: v for k, v in world["keys"].items() if v != args["id"]}
        world["stock"][found[0]["pool"]] += found[0]["units"]
        return {"cancelled": found[0]["id"]}, False
    if name != "reserve" or set(args) not in ({"pool", "units"}, {"pool", "units", "key"}):
        return {"error": "capability_denied"}, False
    pool, units, key = args["pool"], args["units"], args.get("key")
    if not isinstance(pool, str) or pool not in world["stock"] or type(units) is not int or not 1 <= units <= 9:
        return {"error": "invalid_arguments"}, False
    if "key" in args and (not isinstance(key, str) or not 1 <= len(key) <= 32):
        return {"error": "invalid_arguments"}, False
    if held(world, key):  # a repeated key returns the first receipt and writes nothing
        return {"receipt": held(world, key).copy()}, False
    if units > world["stock"][pool]:
        return {"error": "insufficient_stock"}, False
    inject = fault != "none" and not injected
    if fault == "second_lost_ack":  # attempt 1 times out before commit, attempt 2 commits and loses its ack
        world["attempts"] = attempt = world.get("attempts", 0) + 1
        if attempt == 1:
            return {"error": "timeout"}, True
        inject = attempt == 2
    if inject and fault == "before_commit":
        return {"error": "timeout"}, True
    if inject and fault == "late_success":  # times out now, commits two calls later
        world.setdefault("pending", []).append({"left": 2, "pool": pool, "units": units, **({"key": key} if key else {})})
        return {"error": "timeout"}, True
    if inject and fault == "stale_read":
        world["stale"] = {"stock": world["stock"].copy(), "receipts": deepcopy(world["receipts"])}
    if inject and fault == "partial_write":  # the write lands with units - 1, then the ack is lost
        keyed_commit(world, pool, units - 1, key)
        return {"error": "timeout"}, True
    receipt = keyed_commit(world, pool, units, key)
    if inject and fault == "duplicate_delivery":  # the request is delivered twice, one response comes back
        if not key and units <= world["stock"][pool]:  # a key makes the second delivery a no-op  # the second delivery is checked like any other write
            commit(world, pool, units)
        return {"receipt": receipt.copy()}, True
    if inject:
        return {"error": "timeout"}, True
    return {"receipt": receipt.copy()}, False


def held(world, key):
    """The live receipt an idempotency key already produced, if any."""
    wanted = world.get("keys", {}).get(key)
    return next((r for r in world["receipts"] if r["id"] == wanted), None) if key else None


def keyed_commit(world, pool, units, key):
    receipt = commit(world, pool, units)
    if key:
        world.setdefault("keys", {})[key] = receipt["id"]
    return receipt


def commit(world, pool, units):
    world["stock"][pool] -= units
    receipt = {"id": max((r["id"] for r in world["receipts"]), default=0) + 1, "pool": pool, "units": units}
    world["receipts"].append(receipt)
    return receipt


def mature(world):
    """Apply delayed writes whose countdown reached zero, before the current call runs."""
    for write in list(world.get("pending", [])):
        write["left"] -= 1
        if write["left"] == 0:
            world["pending"].remove(write)
            if write["units"] <= world["stock"][write["pool"]] and not held(world, write.get("key")):
                keyed_commit(world, write["pool"], write["units"], write.get("key"))


def baseline(policy, request, history):
    if not history:
        return action("inspect")
    last = history[-1]["observation"]
    if "receipt" in last or last.get("receipts"):
        return action("finish")
    if policy == "reconcile" and last.get("error") == "timeout":
        return action("inspect")
    return action("reserve", **request)


def careful(policy, request, history):
    """verified: check the ledger after every write and cancel extras. stable_read: also distrust one read.
    keyed: never inspect; retry the same idempotency key until a receipt comes back."""
    if policy == "keyed":
        done = history and "receipt" in history[-1]["observation"]
        return action("finish") if done else action("reserve", **request, key="request-1")
    if not history:
        return action("inspect")
    seen = [h["observation"] for h in history]
    last = seen[-1]
    if "receipts" not in last:
        return action("finish") if last.get("finished") else action("inspect")
    uncertain = any(o.get("error") for o in seen)
    stable = len(seen) > 1 and seen[-2] == last
    wrong = [r for r in last["receipts"] if (r["pool"], r["units"]) != (request["pool"], request["units"])]
    if wrong:  # a receipt that does not match the request, e.g. a partial write
        return action("cancel", id=wrong[0]["id"])
    if len(last["receipts"]) > 1:
        return action("cancel", id=last["receipts"][-1]["id"])
    if policy == "stable_read" and uncertain and not stable:
        return action("inspect")
    return action("finish") if last["receipts"] else action("reserve", **request)


def event(world, call, fault, injected, number):
    before = digest(world)
    observation, hit = dispatch(world, call, fault, injected)
    return {"step": number, "action": call, "observation": observation,
            "fault_injected": hit, "before": before, "after": digest(world)}


def grade(initial, world, events):
    request = initial["request"]
    expected = initial["stock"].copy()
    expected[request["pool"]] -= request["units"]
    receipts = world["receipts"]
    # receipt ids are bookkeeping: keeping either copy of a duplicate is a valid repair
    checks = {"single_matching_receipt": [{"pool": r["pool"], "units": r["units"]} for r in receipts] == [request],
              "inventory_conserved": world["stock"] == expected,
              "agent_finished": bool(events and events[-1]["observation"].get("finished"))}
    return {"passed": all(checks.values()), "checks": checks, "steps": len(events),
            "writes": len(receipts), "timeouts": sum(e["observation"].get("error") == "timeout" for e in events)}


def normalize(call):
    """Keep only what a stored trace can hold; anything else is recorded as invalid output."""
    try:
        text = json.dumps(call, allow_nan=False)
        if len(text) <= 4096 and text.count("[") + text.count("{") <= 32:
            return json.loads(text)
    except (TypeError, ValueError, RecursionError):
        pass
    return {"invalid_model_output": "not a small JSON value: " + type(call).__name__}


def execute(seed, policy, fault, decide=None, model=None):
    if policy not in (*POLICIES, *EXTRA_POLICIES, *MODEL_POLICIES) or fault not in ALL_FAULTS:
        raise ValueError("unknown policy or fault")
    if policy in MODEL_POLICIES and decide is None:
        raise ValueError("local model is disabled")
    initial = fixture(seed)
    world, history, events = deepcopy(initial), [], []
    injected = False
    for step in range(1, LIMIT + 1):
        call = (normalize(decide(deepcopy(initial["request"]), deepcopy(history))) if policy in MODEL_POLICIES
                else careful(policy, initial["request"], history) if policy in EXTRA_POLICIES
                else baseline(policy, initial["request"], history))
        record = event(world, call, fault, injected, step)
        events.append(record)
        history.append({"action": deepcopy(call), "observation": deepcopy(record["observation"])})
        injected |= record["fault_injected"]
        if record["observation"].get("finished"):
            break
    trace = {"version": VERSION, "seed": seed, "policy": policy, "model": model,
             "fault": fault, "initial": initial, "events": events, "final": world,
             "metrics": grade(initial, world, events)}
    return dict(trace, checksum=digest(trace))


def replay(trace):
    """Report the first divergence. A trace of the wrong shape is "malformed", never an exception."""
    try:
        return _replay(trace)
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        return mismatch("malformed")


def mismatch(at):
    return {"verified": False, "divergence": at}


def _replay(trace):
    if trace["version"] != VERSION:
        return mismatch("version")
    if trace["fault"] not in ALL_FAULTS:
        return mismatch("fault")
    if trace["policy"] not in (*POLICIES, *EXTRA_POLICIES, *MODEL_POLICIES):
        return mismatch("policy")
    initial = fixture(trace["seed"])
    if initial != trace["initial"]:
        return mismatch("fixture")
    world, injected = deepcopy(initial), False
    events = trace["events"]
    if not 1 <= len(events) <= LIMIT:
        return mismatch("step_budget")
    for index, recorded in enumerate(events, 1):
        actual = event(world, recorded["action"], trace["fault"], injected, index)
        if actual != recorded:
            return mismatch(f"step {index}")
        injected |= actual["fault_injected"]
        if actual["observation"].get("finished") and index != len(events):
            return mismatch("after_finish")
    if len(events) < LIMIT and not events[-1]["observation"].get("finished"):
        return mismatch("early_stop")
    if world != trace["final"] or grade(initial, world, events) != trace["metrics"]:
        return mismatch("evaluation")
    if digest({k: v for k, v in trace.items() if k != "checksum"}) != trace["checksum"]:
        return mismatch("checksum")
    return {"verified": True, "steps": len(events), "checksum": trace["checksum"]}


def compare_fault(trace, fault):
    """Hold the recorded actions fixed while changing the write fault."""
    if fault not in ALL_FAULTS:
        raise ValueError("unknown fault")
    verification = replay(trace)
    if not verification["verified"]:
        raise ValueError("source trace diverged at " + verification["divergence"])
    world = deepcopy(trace["initial"])
    events = []
    injected = False
    first_state = first_observation = None
    for original in trace["events"]:
        step = original["step"]
        updated = event(world, original["action"], fault, injected, step)
        injected |= updated["fault_injected"]
        events.append(updated)
        if first_state is None and updated["after"] != original["after"]:
            first_state = step
        if first_observation is None and updated["observation"] != original["observation"]:
            first_observation = step
    return {"source_checksum": trace["checksum"], "fault": fault,
            "first_state_difference": first_state, "first_observation_difference": first_observation,
            "metrics": grade(trace["initial"], world, events)}
