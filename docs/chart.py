"""Draw docs/results.svg from the committed result files. Usage: python3 docs/chart.py > docs/results.svg"""
import json
from pathlib import Path

DOCS = Path(__file__).resolve().parent
POLICIES = (("blind_retry", "Blind retry"), ("reconcile", "Reconcile"),
            ("verified", "Verified"), ("stable_read", "Stable read"), ("keyed", "Idempotency key"))
FAULTS = (("none", "Healthy tool"), ("before_commit", "Timeout before commit"), ("lost_ack", "Lost ack"),
          ("duplicate_delivery", "Duplicate delivery"), ("stale_read", "Stale read"),
          ("late_success", "Late success"), ("partial_write", "Partial write"),
          ("second_lost_ack", "Second-step lost ack"))
XS = (190, 320, 450, 580, 710, 860)  # column left edges; the model column is set apart


def load(name):
    return json.loads((DOCS / name).read_text())


def cell(x, y, passed, runs, note=""):
    ok = passed == runs
    out = [f'<rect class="cell" x="{x}" y="{y}" width="122" height="44" rx="4"/>',
           f'<rect class="{"ok" if ok else "bad"}" x="{x}" y="{y}" width="5" height="44" rx="2"/>',
           f'<text x="{x + 16}" y="{y + (20 if note else 27)}" class="v">{"✓" if ok else "✗"} {passed}/{runs}</text>']
    if note:
        out.append(f'<text x="{x + 16}" y="{y + 36}" class="s">{note}</text>')
    return out


def main():
    results = {(r["policy"], r["fault"]): r for r in load("extended-results.json")}
    model = [run for name in ("claude-study.json", "claude-study-extra.json") for run in load(name)["runs"]]
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="500" viewBox="0 0 1000 500" role="img" '
           'aria-label="Passing runs for each policy and fault. The same numbers are in the README table.">',
           "<style>text{font:13px system-ui,sans-serif;fill:#191919}.s{font-size:11px;fill:#666}.h{font-weight:600}"
           ".v{font-weight:600;font-size:14px}.bg{fill:#fff}.cell{fill:#f3f3f3}.ok{fill:#0aac23}.bad{fill:#dc3c3d}"
           "@media (prefers-color-scheme:dark){text{fill:#efefef}.s{fill:#9c9c9c}.bg{fill:#191919}"
           ".cell{fill:#262626}}</style>",
           '<rect class="bg" width="1000" height="500" rx="8"/>',
           '<text x="16" y="28" class="v">Runs that ended correctly, by fault</text>',
           '<text x="16" y="48" class="s">Extra calls: reserve calls beyond the first plus cancel calls, '
           'summed over 12 seeds.</text>',
           '<text x="190" y="72" class="s">Reference policies, 12 seeds each</text>',
           '<text x="860" y="72" class="s">Model, seeds 0 to 2</text>']
    for x, label in zip(XS, [name for _, name in POLICIES] + ["Claude Sonnet 5.5"]):
        out.append(f'<text x="{x}" y="94" class="h">{label}</text>')
    for row, (fault, label) in enumerate(FAULTS):
        y = 104 + row * 48
        out.append(f'<text x="16" y="{y + 27}">{label}</text>')
        for x, (policy, _) in zip(XS, POLICIES):
            r = results[policy, fault]
            out += cell(x, y, r["passed"], r["runs"], f'{r["repair_calls"]} extra calls')
        runs = [run for run in model if run["fault"] == fault]
        out += cell(XS[-1], y, sum(run["trace"]["metrics"]["passed"] for run in runs), len(runs))
    print("\n".join(out + ["</svg>"]))


if __name__ == "__main__":
    main()
