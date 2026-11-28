#!/usr/bin/env python3
"""Time a manual runbook step by step, to get an honest baseline.

    stopwatch.py docs/runbooks/manual-deploy.md --kind deploy --out results/manual-deploy-1.json

Reads the numbered steps ("1. ...") from a runbook, shows them one at a
time, and records how long each takes while the operator actually does it.
Run it several times (different people, if possible) and let report.py take
the median; that is the "manual" side of every before/after figure.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

STEP = re.compile(r"^\s*(\d+)\.\s+(.*\S)")


def parse_steps(text: str) -> list[str]:
    return [m.group(2) for line in text.splitlines() if (m := STEP.match(line))]


def run(steps: list[str], kind: str, scenario: str, operator: str, read=input, clock=time.monotonic) -> dict:
    timings = []
    read(f"{len(steps)} steps. Press Enter to START the clock...")
    t0 = clock()
    for i, step in enumerate(steps, 1):
        s = clock()
        read(f"\n[{i}/{len(steps)}] {step}\n    Enter when done > ")
        timings.append({"step": step, "seconds": round(clock() - s, 2)})
    total = round(clock() - t0, 2)
    return {
        "kind": kind,
        "scenario": scenario,
        "mode": "manual",
        "value_s": total,
        "operator": operator,
        "steps": timings,
        "ts": datetime.now(UTC).isoformat(),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("runbook")
    p.add_argument("--kind", choices=["deploy", "setup", "recovery"], required=True)
    p.add_argument("--scenario", default=None, help="defaults to --kind")
    p.add_argument("--operator", default="unknown")
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    steps = parse_steps(Path(a.runbook).read_text())
    if not steps:
        print("no numbered steps found in runbook", file=sys.stderr)
        return 1
    result = run(steps, a.kind, a.scenario or a.kind, a.operator)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(result, indent=2) + "\n")
    print(f"\nTotal: {result['value_s']}s -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
