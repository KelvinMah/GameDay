#!/usr/bin/env python3
"""Measure outages from the outside, the way a user would see them.

    measure.py watch        --url URL --scenario crash --mode automated --out results/x.json
    measure.py availability --url URL --duration 120 --scenario bad-deploy --out results/y.json

``watch`` polls /health until it sees the outage start and then waits for
the service to be healthy for --stable consecutive checks. The result's
``value_s`` is time-to-recover measured from the moment the fault was
injected (``--fault-at``, default: when watching started), which is the
number the recovery-time comparison in docs/METRICS.md uses.

``availability`` samples for a fixed window (e.g. across a deploy) and
reports the success rate and the longest continuous outage.

Standard library only, so it runs on a CI runner or a laptop as-is.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path


def check(url: str, timeout: float) -> tuple[bool, str | None]:
    """Return (healthy, version)."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/health", timeout=timeout) as resp:  # noqa: S310
            body = json.loads(resp.read() or b"{}")
            return resp.status == 200, body.get("version")
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError, OSError):
        return False, None


def iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, UTC).isoformat() if ts else None


def write(result: dict, out: str | None) -> None:
    text = json.dumps(result, indent=2)
    print(text)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text + "\n")


def cmd_watch(a: argparse.Namespace, clock=time.time, sleep=time.sleep, probe=check) -> dict:
    fault_at = a.fault_at or clock()
    deadline = fault_at + a.timeout
    first_failure = recovered = None
    streak = 0
    samples = failures = 0
    versions: list[str] = []

    while clock() < deadline:
        now = clock()
        ok, version = probe(a.url, a.request_timeout)
        samples += 1
        if version and (not versions or versions[-1] != version):
            versions.append(version)
        if ok and first_failure is not None and a.until_version and version != a.until_version:
            streak = 0  # healthy, but still the bad release
        if not ok:
            failures += 1
            streak = 0
            if first_failure is None:
                first_failure = now
                print(f"[{iso(now)}] outage detected", file=sys.stderr)
        elif first_failure is not None and (not a.until_version or version == a.until_version):
            streak += 1
            if streak == 1:
                candidate = now
            if streak >= a.stable:
                recovered = candidate
                print(f"[{iso(now)}] recovered", file=sys.stderr)
                break
        elif now - fault_at > a.expect_failure_within:
            print("no outage observed", file=sys.stderr)
            break
        sleep(a.interval)

    status = "recovered" if recovered else ("no_outage" if first_failure is None else "timeout")
    return {
        "kind": "recovery",
        "scenario": a.scenario,
        "mode": a.mode,
        "status": status,
        "value_s": round(recovered - fault_at, 2) if recovered else None,
        "downtime_s": round(recovered - first_failure, 2) if recovered and first_failure else None,
        "fault_at": iso(fault_at),
        "first_failure_at": iso(first_failure),
        "recovered_at": iso(recovered),
        "samples": samples,
        "failed_samples": failures,
        "versions_seen": versions,
        "url": a.url,
    }


def cmd_availability(a: argparse.Namespace, clock=time.time, sleep=time.sleep, probe=check) -> dict:
    start = clock()
    end = start + a.duration
    samples = ok_count = 0
    longest = current = 0.0
    outage_start = None
    versions: list[str] = []
    while clock() < end:
        now = clock()
        ok, version = probe(a.url, a.request_timeout)
        samples += 1
        if version and (not versions or versions[-1] != version):
            versions.append(version)
        if ok:
            ok_count += 1
            outage_start = None
        else:
            outage_start = outage_start or now
            current = now - outage_start
            longest = max(longest, current)
        sleep(a.interval)
    return {
        "kind": "availability",
        "scenario": a.scenario,
        "mode": a.mode,
        "duration_s": a.duration,
        "samples": samples,
        "success_rate": round(ok_count / samples, 4) if samples else None,
        "longest_outage_s": round(longest, 2),
        "versions_seen": versions,
        "started_at": iso(start),
        "url": a.url,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--url", required=True)
        sp.add_argument("--scenario", required=True)
        sp.add_argument("--mode", choices=["automated", "manual"], default="automated")
        sp.add_argument("--interval", type=float, default=0.5)
        sp.add_argument("--request-timeout", type=float, default=2.0)
        sp.add_argument("--out")

    w = sub.add_parser("watch", help="time-to-recover after a fault")
    common(w)
    w.add_argument("--fault-at", type=float, help="epoch seconds the fault was injected")
    w.add_argument("--timeout", type=float, default=900)
    w.add_argument("--stable", type=int, default=3, help="consecutive healthy checks = recovered")
    w.add_argument("--expect-failure-within", type=float, default=60)
    w.add_argument(
        "--until-version",
        help="only count as recovered once this version is serving (e.g. after a rollback)",
    )

    av = sub.add_parser("availability", help="success rate over a window")
    common(av)
    av.add_argument("--duration", type=float, required=True)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    result = cmd_watch(a) if a.cmd == "watch" else cmd_availability(a)
    write(result, a.out)
    if a.cmd == "watch" and result["status"] == "timeout":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
