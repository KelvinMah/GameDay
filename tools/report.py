#!/usr/bin/env python3
"""Turn measured results into the before/after numbers for the README.

    report.py results/            # markdown table to stdout
    report.py results/ --json     # machine-readable

Groups every result file by (kind, scenario) and compares the median of the
manual runs with the median of the automated runs:

    reduction = 1 - automated_median / manual_median

Nothing here is estimated: a row only appears when both sides have data,
and the sample counts are printed next to each median so the numbers can
be defended.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

LABELS = {
    "deploy": "Deployment time (commit → live)",
    "setup": "Environment setup time",
    "recovery": "Service recovery time",
}


def load(paths: list[Path]) -> list[dict]:
    rows = []
    for base in paths:
        files = sorted(base.rglob("*.json")) if base.is_dir() else [base]
        for f in files:
            try:
                data = json.loads(f.read_text())
            except (json.JSONDecodeError, OSError):
                continue
            if (
                data.get("kind") in LABELS
                and data.get("mode") in ("manual", "automated")
                and data.get("value_s")
            ):
                rows.append(data)
    return rows


def summarize(rows: list[dict]) -> list[dict]:
    groups: dict[tuple[str, str], dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        groups[(r["kind"], r.get("scenario") or r["kind"])][r["mode"]].append(float(r["value_s"]))
    out = []
    for (kind, scenario), modes in sorted(groups.items()):
        manual, auto = modes.get("manual", []), modes.get("automated", [])
        entry = {
            "kind": kind,
            "scenario": scenario,
            "manual_median_s": round(statistics.median(manual), 1) if manual else None,
            "manual_n": len(manual),
            "automated_median_s": round(statistics.median(auto), 1) if auto else None,
            "automated_n": len(auto),
            "reduction_pct": None,
        }
        if manual and auto:
            entry["reduction_pct"] = round((1 - statistics.median(auto) / statistics.median(manual)) * 100, 1)
        out.append(entry)
    return out


def fmt_s(v):
    return "—" if v is None else f"{v:.1f}s"


def markdown(summary: list[dict]) -> str:
    lines = [
        "| Metric | Scenario | Manual (median, n) | Automated (median, n) | Reduction |",
        "|---|---|---|---|---|",
    ]
    for s in summary:
        red = "—" if s["reduction_pct"] is None else f"**{s['reduction_pct']:.0f}%**"
        lines.append(
            f"| {LABELS[s['kind']]} | {s['scenario']} | {fmt_s(s['manual_median_s'])} ({s['manual_n']}) "
            f"| {fmt_s(s['automated_median_s'])} ({s['automated_n']}) | {red} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("paths", nargs="+", type=Path)
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    summary = summarize(load(a.paths))
    if not summary:
        print("no results found", file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2) if a.json else markdown(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
