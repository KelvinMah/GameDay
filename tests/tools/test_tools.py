"""Unit tests for the measurement tooling (fake clock + fake probe)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import measure  # noqa: E402
import report  # noqa: E402
import stopwatch  # noqa: E402


class FakeClock:
    def __init__(self, start=1000.0):
        self.t = start

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def scripted_probe(clock, timeline):
    """timeline: list of (until_t, healthy, version)."""

    def probe(_url, _timeout):
        for until, ok, version in timeline:
            if clock.t < until:
                return ok, version
        return timeline[-1][1], timeline[-1][2]

    return probe


def args(cmd, **kw):
    argv = [cmd, "--url", "http://x", "--scenario", "s", "--interval", "1"]
    for k, v in kw.items():
        argv += [f"--{k.replace('_', '-')}", str(v)]
    return measure.build_parser().parse_args(argv)


def test_watch_measures_from_fault_to_stable_recovery():
    clock = FakeClock(1000)
    probe = scripted_probe(clock, [(1002, True, "v1"), (1010, False, None), (9999, True, "v1")])
    r = measure.cmd_watch(args("watch", fault_at=1000, stable=3), clock, clock.sleep, probe)
    assert r["status"] == "recovered"
    assert r["value_s"] == 10.0  # first healthy check of the stable streak
    assert r["downtime_s"] == 8.0
    assert r["first_failure_at"].startswith("1970-01-01T00:16:42")


def test_watch_flap_resets_streak():
    clock = FakeClock(0)
    timeline = [(2, False, None), (3, True, "v1"), (4, False, None), (99, True, "v1")]
    r = measure.cmd_watch(
        args("watch", fault_at=0, stable=3), clock, clock.sleep, scripted_probe(clock, timeline)
    )
    assert r["value_s"] == 4.0


def test_watch_until_version_requires_rollback():
    clock = FakeClock(0)
    # bad release comes back healthy after a restart, but only v1 counts
    timeline = [(5, False, None), (20, True, "bad"), (25, False, None), (99, True, "v1")]
    a = args("watch", fault_at=0, stable=2, until_version="v1")
    r = measure.cmd_watch(a, clock, clock.sleep, scripted_probe(clock, timeline))
    assert r["value_s"] == 25.0
    assert r["versions_seen"] == ["bad", "v1"]


def test_watch_no_outage():
    clock = FakeClock(0)
    a = args("watch", fault_at=0, expect_failure_within=5)
    r = measure.cmd_watch(a, clock, clock.sleep, scripted_probe(clock, [(99, True, "v1")]))
    assert r["status"] == "no_outage" and r["value_s"] is None


def test_watch_timeout():
    clock = FakeClock(0)
    a = args("watch", fault_at=0, timeout=10)
    r = measure.cmd_watch(a, clock, clock.sleep, scripted_probe(clock, [(99, False, None)]))
    assert r["status"] == "timeout"


def test_availability():
    clock = FakeClock(0)
    timeline = [(10, True, "v1"), (13, False, None), (20, True, "v2")]
    a = args("availability", duration=20)
    r = measure.cmd_availability(a, clock, clock.sleep, scripted_probe(clock, timeline))
    assert r["samples"] == 20
    assert r["success_rate"] == 0.85
    assert r["longest_outage_s"] == 2.0
    assert r["versions_seen"] == ["v1", "v2"]


def test_report_compares_medians(tmp_path):
    def put(name, **d):
        (tmp_path / f"{name}.json").write_text(json.dumps(d))

    for i, v in enumerate([600, 500, 700]):
        put(f"m{i}", kind="deploy", scenario="deploy", mode="manual", value_s=v)
    for i, v in enumerate([180, 200, 150]):
        put(f"a{i}", kind="deploy", scenario="deploy", mode="automated", value_s=v)
    put("lonely", kind="recovery", scenario="crash", mode="automated", value_s=12)
    put("junk", kind="other", mode="manual", value_s=1)
    (tmp_path / "broken.json").write_text("{not json")

    summary = {(s["kind"], s["scenario"]): s for s in report.summarize(report.load([tmp_path]))}
    dep = summary[("deploy", "deploy")]
    assert (dep["manual_median_s"], dep["automated_median_s"]) == (600, 180)
    assert dep["reduction_pct"] == 70.0
    assert summary[("recovery", "crash")]["reduction_pct"] is None
    md = report.markdown(list(summary.values()))
    assert "**70%**" in md and "Deployment time" in md


def test_stopwatch_parses_numbered_steps_and_times_them():
    steps = stopwatch.parse_steps("# Runbook\n\n1. Build\n2. Push\n   notes\n3. Verify\n- not a step\n")
    assert steps == ["Build", "Push", "Verify"]
    clock = FakeClock(0)

    def read(_prompt):
        clock.sleep(10)
        return ""

    r = stopwatch.run(steps, "deploy", "deploy", "kelvin", read=read, clock=clock)
    assert r["mode"] == "manual"
    assert [s["seconds"] for s in r["steps"]] == [10, 10, 10]
    assert r["value_s"] == 30


def test_runbooks_have_steps():
    for name in ("manual-deploy.md", "manual-environment-setup.md", "manual-recovery.md"):
        text = (ROOT / "docs" / "runbooks" / name).read_text()
        assert len(stopwatch.parse_steps(text)) >= 5, name
