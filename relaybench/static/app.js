"use strict";
const el = id => document.getElementById(id);
const node = (tag, text, cls) => {
  const item = document.createElement(tag);
  item.textContent = text;
  if (cls) item.className = cls;
  return item;
};
const policies = {reconcile: "Reconcile on timeout", blind_retry: "Blind retry", verified: "Verified", stable_read: "Stable read", keyed: "Idempotency key", ollama: "Local model"};
const pairs = {reconcile: "blind_retry", blind_retry: "reconcile", verified: "stable_read", stable_read: "verified", keyed: "blind_retry"};
const faults = {lost_ack: "Lost acknowledgment", before_commit: "Timeout before commit", none: "No fault",
  duplicate_delivery: "Duplicate delivery", stale_read: "Stale read", late_success: "Late success",
  partial_write: "Partial write", second_lost_ack: "Second-step lost acknowledgment"};
const options = (map, skip) => Object.entries(map).filter(([key]) => !skip.includes(key)).map(([key, label]) => new Option(label, key));
const checks = {single_matching_receipt: "Exactly one matching receipt", inventory_conserved: "Expected inventory in every pool", agent_finished: "Agent signaled completion"};
let active, inspected, busy = false;

async function api(path, data) {
  const options = data === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)};
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) throw Error(value.error || response.statusText);
  return value;
}

const ledgerLabels = {empty: "Empty", exact: "Exact", multiple: "Multiple", mismatched: "Wrong"};
function timeline(report, trace) {
  const {cuts} = report;
  const exact = cuts.filter(cut => cut.settled.outcome === "exact").length;
  el("cut-count").textContent = exact + " / " + cuts.length + " exact";
  function select(index) {
    const cut = cuts[index];
    const tool = trace.events[index].action?.tool || "invalid call";
    const {outcome, receipts, units} = cut.settled;
    const duration = cut.ticks === 1 ? "1 tick" : cut.ticks + " ticks";
    const message = {
      empty: "No reservation remains.",
      exact: "One receipt matches the request.",
      multiple: receipts + " receipts remain for " + units + (units === 1 ? " unit." : " units."),
      mismatched: "One receipt remains, but it does not match the request and expected stock."
    }[outcome];
    const detail = el("cut-explanation");
    detail.replaceChildren(node("b", "Step " + cut.step + " · " + tool + "  "));
    if (cut.ticks) detail.append(ledgerLabels[cut.at_stop.outcome] + " at stop. After " + duration + " of settlement, ");
    detail.append(cut.ticks ? message[0].toLowerCase() + message.slice(1) : message);
    Array.from(el("timeline").children).forEach((button, i) =>
      button.setAttribute("aria-pressed", String(i === index)));
  }
  el("timeline").replaceChildren(...cuts.map((cut, index) => {
    const label = ledgerLabels[cut.settled.outcome];
    const button = node("button", "", "cut " + cut.settled.outcome);
    button.setAttribute("aria-label", "Stop after step " + cut.step + " · " + label);
    button.append(node("small", String(cut.step).padStart(2, "0")), node("span", label));
    button.onclick = () => select(index);
    return button;
  }));
  const interesting = cuts.find(c => ["multiple", "mismatched"].includes(c.settled.outcome))
    || cuts.find(c => c.ticks) || cuts.find(c => c.settled.outcome === "exact") || cuts[0];
  select(interesting.step - 1);
  el("interruptions").hidden = false;
}

async function show(id, trace, scroll = true) {
  el("interruptions").hidden = true;
  active = id;
  inspected = trace;
  el("outcomes").textContent = "";
  el("alternate").replaceChildren(...options(faults, [trace.fault]));
  el("alternate").value = trace.fault === "before_commit" ? "lost_ack" : "before_commit";
  el("comparison").textContent = "";
  const {metrics, initial, events} = trace;
  el("name").textContent = policies[trace.policy];
  el("status").textContent = metrics.passed ? "Passed" : "Failed";
  el("status").className = "pill " + (metrics.passed ? "pass" : "fail");
  el("context").textContent = faults[trace.fault] + " · Seed " + trace.seed + " · Reserve " + initial.request.units + " from " + initial.request.pool;
  for (const key of ["steps", "writes", "timeouts"]) el(key).textContent = metrics[key];
  el("cancels").textContent = events.filter(event => event.action?.tool === "cancel").length;
  el("events").replaceChildren(...events.map(event => {
    const detail = node("details", "");
    const summary = node("summary", "");
    const outcome = event.observation.error || (event.observation.finished ? "finished" : "ok");
    summary.append(node("small", String(event.step).padStart(2, "0")), node("span", event.action?.tool || "invalid action"),
      node("small", outcome, outcome === "timeout" ? "fail" : ""));
    detail.append(summary, node("pre", JSON.stringify(event, null, 2)));
    return detail;
  }));
  el("checks").replaceChildren(...Object.entries(metrics.checks).map(([k,v]) => node("p", (v ? "✓  " : "×  ") + checks[k], v ? "pass" : "fail")));
  el("result").textContent = "";
  const report = await api("/api/runs/" + id + "/interruptions", {});
  if (report.source_checksum === trace.checksum) timeline(report, trace);
  if (scroll && matchMedia("(max-width: 740px)").matches) el("name").scrollIntoView({block: "start"});
}

async function guarded(fn) {
  if (busy) return;
  busy = true;
  el("error").textContent = "";
  el("alternate").disabled = true;
  el("run").disabled = el("replay").disabled = el("compare").disabled = el("branch").disabled = true;
  try { await fn(); } catch (error) { el("error").textContent = error.message; }
  finally { busy = false; el("alternate").disabled = false; el("run").disabled = false; el("branch").disabled = el("replay").disabled = !active; el("compare").disabled = !active || !pairs[inspected.policy]; }
}

async function historyList(selectLatest = false) {
  const runs = await api("/api/runs");
  if (selectLatest && runs.length) await show(runs[0].id, await api("/api/runs/" + runs[0].id), false);
  el("history").replaceChildren(...runs.map(run => {
    const button = node("button", (run.passed ? "✓ " : "× ") + policies[run.policy] + " · " + run.seed);
    button.title = faults[run.fault] + " · " + run.id;
    button.setAttribute("aria-current", String(active === run.id));
    button.onclick = () => guarded(async () => { await show(run.id, await api("/api/runs/" + run.id)); await historyList(); });
    return button;
  }));
  if (!runs.length) el("history").append(node("p", "No runs yet."));
}

el("config").onsubmit = event => {
  event.preventDefault();
  guarded(async () => {
    const run = await api("/api/runs", {seed: Number(el("seed").value), policy: el("policy").value, fault: el("fault").value});
    await show(run.id, run.trace);
    await historyList();
  });
};
el("compare").onclick = () => guarded(async () => {
  const policy = pairs[inspected.policy];
  const {trace} = await api("/api/runs", {seed: inspected.seed, fault: inspected.fault, policy});
  const count = Math.max(trace.events.length, inspected.events.length);
  let difference = "Identical tool decisions.";
  for (let i = 0; i < count; i++) {
    const left = inspected.events[i]?.action.tool || "stopped";
    const right = trace.events[i]?.action.tool || "stopped";
    if (left !== right) {
      difference = "First different decision at step " + (i + 1) + " (" + left + " / " + right + ").";
      break;
    }
  }
  el("comparison").textContent = policies[policy] + (trace.metrics.passed ? " passed" : " failed") +
    " with " + trace.metrics.writes + " final receipt(s). " + difference;
  await historyList();
});
el("branch").onclick = () => guarded(async () => {
  const result = await api("/api/runs/" + active + "/compare-fault", {fault: el("alternate").value});
  const difference = step => step === null ? "none" : "step " + step;
  el("outcomes").textContent = (result.metrics.passed ? "Passed" : "Failed") +
    " with " + result.metrics.writes + " final receipts. First state difference: " +
    difference(result.first_state_difference) + ". First visible difference: " +
    difference(result.first_observation_difference) + ".";
});
el("alternate").onchange = () => { el("outcomes").textContent = ""; };
el("replay").onclick = () => guarded(async () => {
  const result = await api("/api/runs/" + active + "/replay", {});
  el("result").textContent = result.verified ? "Verified all " + result.steps + " transitions · SHA-256 " + result.checksum.slice(0,12) : "First divergence at " + result.divergence;
});
el("policy").replaceChildren(...options(policies, ["ollama"]));
el("fault").replaceChildren(...options(faults, []));
guarded(async () => {
  const config = await api("/api/config");
  if (config.model) el("policy").add(new Option("Local · " + config.model, "ollama"));
  await historyList(true);
});
