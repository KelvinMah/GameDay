#!/usr/bin/env python3
"""Pull automated deploy / terraform durations from GitHub Actions history.

    pipeline_durations.py --workflow deploy.yml --kind deploy --out-dir results/
    pipeline_durations.py --workflow terraform.yml --kind setup --job apply --out-dir results/

Uses the `gh` CLI (already authenticated in Actions and on most laptops).
Writes one result file per successful run, in the same schema as
stopwatch.py and measure.py, so report.py can compare them directly.

For deploys, the measured span is the whole workflow run: commit pushed ->
CI -> image built and pushed to ECR -> canary -> cutover -> bake. That is
the like-for-like counterpart of the manual-deploy runbook.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path


def gh_json(*args: str):
    out = subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout  # noqa: S603,S607
    return json.loads(out)


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def run_durations(runs: list[dict]) -> list[dict]:
    rows = []
    for r in runs:
        if r.get("conclusion") != "success" or not r.get("updatedAt"):
            continue
        start = r.get("startedAt") or r["createdAt"]
        rows.append(
            {
                "id": r["databaseId"],
                "seconds": (parse_ts(r["updatedAt"]) - parse_ts(start)).total_seconds(),
                "sha": r.get("headSha"),
                "ts": start,
            }
        )
    return rows


def job_duration(run_id: int, job_name: str) -> float | None:
    jobs = gh_json("run", "view", str(run_id), "--json", "jobs")["jobs"]
    for j in jobs:
        if j["name"] == job_name and j.get("conclusion") == "success":
            return (parse_ts(j["completedAt"]) - parse_ts(j["startedAt"])).total_seconds()
    return None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--workflow", required=True)
    p.add_argument("--kind", choices=["deploy", "setup"], required=True)
    p.add_argument("--job", help="time one job instead of the whole run (e.g. apply)")
    p.add_argument("--limit", type=int, default=30)
    p.add_argument("--out-dir", default="results")
    a = p.parse_args(argv)

    runs = gh_json(
        "run",
        "list",
        "--workflow",
        a.workflow,
        "--limit",
        str(a.limit),
        "--json",
        "databaseId,conclusion,createdAt,startedAt,updatedAt,headSha",
    )
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for row in run_durations(runs):
        seconds = job_duration(row["id"], a.job) if a.job else row["seconds"]
        if seconds is None:
            continue
        result = {
            "kind": a.kind,
            "scenario": a.kind,
            "mode": "automated",
            "value_s": round(seconds, 2),
            "source": f"gh:{a.workflow}#{row['id']}",
            "sha": row["sha"],
            "ts": row["ts"],
        }
        (out / f"auto-{a.kind}-{row['id']}.json").write_text(json.dumps(result, indent=2) + "\n")
        n += 1
    print(f"wrote {n} result files to {out}")
    return 0 if n else 1


if __name__ == "__main__":
    sys.exit(main())
