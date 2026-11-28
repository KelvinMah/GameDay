"""Behavioural tests for deploy.sh, rollback.sh and watchdog.sh.

The scripts run for real under bash; only `docker`, `curl` and `aws` are
replaced by fakes (see ./fakes) that keep container state in a temp dir.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOST = ROOT / "deploy" / "host"
FAKES = Path(__file__).parent / "fakes"
REPO = "123456789012.dkr.ecr.us-west-2.amazonaws.com/gameday"


class Host:
    def __init__(self, tmp: Path):
        self.dir = tmp
        self.state = tmp / "state"
        self.metrics = tmp / "metrics.log"
        self.env = {
            "PATH": f"{FAKES}:{os.environ['PATH']}",
            "FAKE_DIR": str(tmp),
            "GAMEDAY_ENV_FILE": str(tmp / "none.env"),
            "STATE_DIR": str(self.state),
            "LOG_DIR": str(tmp / "log"),
            "IMAGE_REPO": REPO,
            "LOG_DRIVER": "json-file",
            "METRICS_DISABLED": "1",
            "METRICS_FILE": str(self.metrics),
            "SKIP_ECR_LOGIN": "1",
            "INSTANCE_ID": "i-test",
            "HOST_PORT": "18080",
            "CANARY_PORT": "18081",
            "HEALTH_TIMEOUT": "2",
            "HEALTH_INTERVAL": "0.05",
            "CHAOS_ENABLED": "false",
            "WATCHDOG_GRACE_SECONDS": "0",
            "WATCHDOG_RESTART_LIMIT": "2",
        }

    def run(self, script: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(HOST / script), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    # --- helpers over the fake docker state -----------------------------
    def containers(self) -> dict:
        path = self.dir / "docker.json"
        return json.loads(path.read_text())["containers"] if path.exists() else {}

    def live_tag(self) -> str | None:
        c = self.containers().get("gameday")
        return c["image"].rsplit(":", 1)[1] if c and c["running"] else None

    def mutate(self, name: str, **fields) -> None:
        path = self.dir / "docker.json"
        data = json.loads(path.read_text())
        data["containers"][name].update(fields)
        path.write_text(json.dumps(data))

    def degrade(self, tag: str) -> None:
        with open(self.dir / "unhealthy_tags", "a") as f:
            f.write(tag + "\n")

    def read(self, name: str) -> str:
        p = self.state / name
        return p.read_text().strip() if p.exists() else ""

    def metric_values(self, name: str) -> list[float]:
        if not self.metrics.exists():
            return []
        return [
            float(line.split()[1])
            for line in self.metrics.read_text().splitlines()
            if line.split()[0] == name
        ]


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path)


def deploy_ok(host: Host, tag: str):
    r = host.run("deploy.sh", tag)
    assert r.returncode == 0, r.stderr
    return r


# ================================================================ deploy
def test_first_deploy(host):
    deploy_ok(host, "v1")
    assert host.live_tag() == "v1"
    assert host.read("current_tag") == "v1"
    assert host.read("previous_tag") == ""
    assert set(host.containers()) == {"gameday"}, "canary/previous containers must be cleaned up"
    assert host.metric_values("DeploySuccess") == [1]
    assert len(host.metric_values("DeployDurationSeconds")) == 1


def test_upgrade_records_previous(host):
    deploy_ok(host, "v1")
    deploy_ok(host, "v2")
    assert host.live_tag() == "v2"
    assert (host.read("current_tag"), host.read("previous_tag")) == ("v2", "v1")
    assert set(host.containers()) == {"gameday"}


def test_redeploying_live_tag_is_noop(host):
    deploy_ok(host, "v1")
    r = deploy_ok(host, "v1")
    assert "nothing to do" in r.stderr


def test_rejects_bad_tag_syntax(host):
    r = host.run("deploy.sh", "v1;rm -rf /")
    assert r.returncode == 1
    assert "invalid image tag" in r.stderr


def test_pull_failure_leaves_live_untouched(host):
    deploy_ok(host, "v1")
    r = host.run("deploy.sh", "missing-v2")
    assert r.returncode == 1
    assert host.live_tag() == "v1"


def test_broken_build_rejected_at_canary(host):
    deploy_ok(host, "v1")
    r = host.run("deploy.sh", "v2-broken")
    assert r.returncode == 2
    assert host.live_tag() == "v1", "a failed canary must never touch the live release"
    assert host.read("current_tag") == "v1"
    assert "gameday-canary" not in host.containers()
    assert host.metric_values("DeployRejected") == [1]


def test_failure_after_cutover_rolls_back(host):
    deploy_ok(host, "v1")
    r = host.run("deploy.sh", "v2-failslive")
    assert r.returncode == 3, r.stderr
    assert host.live_tag() == "v1"
    assert host.read("current_tag") == "v1"
    assert set(host.containers()) == {"gameday"}
    assert host.metric_values("Rollback") == [1]
    assert len(host.metric_values("RecoveryTimeSeconds")) == 1


def test_first_deploy_failing_after_cutover_has_nothing_to_roll_back(host):
    r = host.run("deploy.sh", "v1-failslive")
    assert r.returncode == 4
    assert "no previous container" in r.stderr


# ============================================================== rollback
def test_manual_rollback(host):
    deploy_ok(host, "v1")
    deploy_ok(host, "v2")
    r = host.run("rollback.sh")
    assert r.returncode == 0, r.stderr
    assert host.live_tag() == "v1"
    assert host.read("current_tag") == "v1"
    assert host.read("previous_tag") == "", "rolled-away release must not become a rollback target"
    assert "v2" in host.read("bad_tags")
    assert host.metric_values("Rollback") == [1]


def test_rollback_to_explicit_tag(host):
    for t in ("v1", "v2", "v3"):
        deploy_ok(host, t)
    assert host.run("rollback.sh", "v1").returncode == 0
    assert host.live_tag() == "v1"


def test_rollback_without_history_fails(host):
    deploy_ok(host, "v1")
    r = host.run("rollback.sh")
    assert r.returncode == 1
    assert "no previous release" in r.stderr


# ============================================================== watchdog
def test_watchdog_healthy(host):
    deploy_ok(host, "v1")
    assert host.run("watchdog.sh").returncode == 0
    assert host.metric_values("HealthCheckFailed") == [0]


def test_watchdog_before_first_deploy(host):
    assert host.run("watchdog.sh").returncode == 0
    assert host.metric_values("HealthCheckFailed") == [0]


def test_watchdog_restarts_crashed_container_and_reports_recovery(host):
    deploy_ok(host, "v1")
    host.mutate("gameday", running=False)  # simulated crash (exit 137)
    r = host.run("watchdog.sh")
    assert r.returncode == 0, r.stderr
    assert host.live_tag() == "v1"
    assert host.metric_values("HealthCheckFailed") == [1]
    assert host.metric_values("ContainerRestart") == [1]
    host.run("watchdog.sh")  # next tick sees it healthy
    assert host.metric_values("HealthCheckFailed") == [1, 0]
    assert len(host.metric_values("RecoveryTimeSeconds")) == 1
    assert host.read("incident_start") == ""


def test_watchdog_recreates_deleted_container(host):
    deploy_ok(host, "v1")
    subprocess.run(["docker", "rm", "-f", "gameday"], env=host.env, check=True, capture_output=True)
    host.run("watchdog.sh")
    assert host.live_tag() == "v1"


def test_watchdog_escalates_restart_then_rollback(host):
    deploy_ok(host, "v1")
    deploy_ok(host, "v2")
    host.degrade("v2")  # v2 passed the gate, then went bad in production
    host.run("watchdog.sh")
    host.run("watchdog.sh")
    assert host.metric_values("ContainerRestart") == [1, 1]
    assert host.live_tag() == "v2"
    r = host.run("watchdog.sh")  # restart budget spent -> roll back
    assert "rolling back v2 -> v1" in r.stderr
    assert host.live_tag() == "v1"
    assert host.read("current_tag") == "v1"
    assert host.metric_values("Rollback") == [1]
    host.run("watchdog.sh")
    assert len(host.metric_values("RecoveryTimeSeconds")) == 1


def test_watchdog_rolls_back_flapping_release(host):
    """Healthy after every restart, then degrades again: must still roll back."""
    deploy_ok(host, "v1")
    deploy_ok(host, "v2")
    for _ in range(2):
        host.degrade("v2")
        host.run("watchdog.sh")  # unhealthy -> restart
        (host.dir / "unhealthy_tags").write_text("")
        host.run("watchdog.sh")  # healthy again, incident closes
    assert host.live_tag() == "v2"
    host.degrade("v2")
    r = host.run("watchdog.sh")  # third failure inside the window -> rollback
    assert "rolling back v2 -> v1" in r.stderr
    assert host.live_tag() == "v1"


def test_restarts_outside_window_do_not_count(host):
    deploy_ok(host, "v1")
    deploy_ok(host, "v2")
    (host.state / "restart_count").write_text("1\n2\n")  # ancient restarts
    host.degrade("v2")
    host.run("watchdog.sh")
    assert host.live_tag() == "v2", "old restarts must not trigger a rollback"
    assert host.metric_values("ContainerRestart") == [1]


def test_watchdog_does_not_bounce_back_onto_bad_release(host):
    deploy_ok(host, "v1")
    deploy_ok(host, "v2")
    host.degrade("v2")
    for _ in range(3):
        host.run("watchdog.sh")
    assert host.live_tag() == "v1"
    host.degrade("v1")  # now v1 degrades too: restart, never roll "back" to v2
    for _ in range(4):
        host.run("watchdog.sh")
    assert host.live_tag() == "v1"
    assert host.metric_values("Rollback") == [1]


def test_watchdog_respects_grace_period(host):
    deploy_ok(host, "v1")
    host.degrade("v1")
    host.env["WATCHDOG_GRACE_SECONDS"] = "3600"
    r = host.run("watchdog.sh")
    assert "within grace period" in r.stderr
    assert host.metric_values("ContainerRestart") == []


def test_watchdog_skips_while_deploy_holds_lock(host):
    deploy_ok(host, "v1")
    lock = host.state / "deploy.lock"
    holder = subprocess.Popen(["flock", str(lock), "sleep", "3"])
    try:
        import time

        time.sleep(0.3)
        r = host.run("watchdog.sh")
    finally:
        holder.wait()
    assert "deploy in progress" in r.stderr
    assert host.metric_values("HealthCheckFailed") == []
