"""Health, readiness, version and chaos endpoints - the pipeline's contract."""

from unittest import mock


def test_health_ok(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok", "version": "1.2.3"}
    assert resp.headers["X-App-Version"] == "1.2.3"


def test_broken_build_fails_health(make_client):
    client = make_client(fail_healthcheck=True)
    resp = client.get("/health")
    assert resp.status_code == 503
    assert resp.get_json()["status"] == "unhealthy"


def test_delayed_failure_build(make_client):
    client = make_client(fail_after_seconds=60)
    assert client.get("/health").status_code == 200
    # Pretend the process started an hour ago instead of relying on clock resolution.
    runtime = client.application.extensions["gameday.runtime"]
    runtime.started_monotonic -= 3600
    assert client.get("/health").status_code == 503


def test_ready_waits_for_startup_delay(make_client):
    client = make_client(startup_delay=3600)
    assert client.get("/ready").status_code == 503


def test_ready_when_warm(client):
    assert client.get("/ready").get_json() == {"ready": True}


def test_version_reports_build_metadata(client):
    body = client.get("/version").get_json()
    assert body["version"] == "1.2.3"
    assert body["git_sha"] == "abc1234"
    assert body["environment"] == "test"
    assert body["uptime_s"] >= 0


def test_chaos_hidden_when_disabled(client):
    assert client.post("/chaos/unhealthy").status_code == 404


def test_chaos_requires_token(make_client):
    client = make_client(chaos_enabled=True, chaos_token="s3cret")
    assert client.post("/chaos/unhealthy").status_code == 404
    assert client.post("/chaos/unhealthy", headers={"X-Chaos-Token": "nope"}).status_code == 404


def test_chaos_unhealthy_then_recover(make_client):
    client = make_client(chaos_enabled=True, chaos_token="s3cret")
    h = {"X-Chaos-Token": "s3cret"}
    assert client.post("/chaos/unhealthy", headers=h).status_code == 200
    assert client.get("/health").status_code == 503
    assert client.post("/chaos/recover", headers=h).status_code == 200
    assert client.get("/health").status_code == 200


def test_chaos_latency_is_clamped(make_client):
    client = make_client(chaos_enabled=True, chaos_token="t")
    resp = client.post("/chaos/latency?ms=999999", headers={"X-Chaos-Token": "t"})
    assert resp.get_json()["ms"] == 10_000
    client.post("/chaos/recover", headers={"X-Chaos-Token": "t"})


def test_chaos_crash_schedules_kill(make_client):
    client = make_client(chaos_enabled=True, chaos_token="t")
    with mock.patch("gameday.app._crash_process") as crash:
        resp = client.post("/chaos/crash", headers={"X-Chaos-Token": "t"})
    assert resp.status_code == 202
    crash.assert_called_once()


def test_unknown_chaos_action(make_client):
    client = make_client(chaos_enabled=True, chaos_token="t")
    assert client.post("/chaos/meteor", headers={"X-Chaos-Token": "t"}).status_code == 400
