# How the before/after numbers are measured

The project claims three reductions: **deployment time**, **environment setup
time**, and **service recovery time**. Every figure comes from
`tools/report.py`, which compares the **median** of manual runs with the
median of automated runs:

```
reduction = 1 − automated_median / manual_median
```

A row only appears when both sides have data, and the sample count is shown
next to each median. Collect at least 3 runs per side (5 is better), and
quote the numbers `report.py` prints, not round targets.

```bash
python tools/report.py results/
```

| Metric | Scenario | Manual (median, n) | Automated (median, n) | Reduction |
|---|---|---|---|---|
| Deployment time (commit → live) | deploy | _measure_ | _measure_ | _computed_ |
| Environment setup time | setup | _measure_ | _measure_ | _computed_ |
| Service recovery time | crash / unhealthy / degraded-deploy | _measure_ | _measure_ | _computed_ |

---

## 1. Deployment time

**Span:** a commit on `main` until the new version is serving on EC2 and
verified (`/version` reports the new SHA).

| Side | How | Output |
|---|---|---|
| Manual | `tools/stopwatch.py docs/runbooks/manual-deploy.md --kind deploy --out results/manual-deploy-N.json`, done by a person following the 12-step runbook | `results/manual-deploy-*.json` |
| Automated | `tools/pipeline_durations.py --workflow deploy.yml --kind deploy --out-dir results/` reads real `deploy.yml` runs from GitHub | `results/auto-deploy-*.json` |

To be fair to the manual side, the pipeline time includes **everything it
does**: CI (lint, unit tests, script tests, image smoke test), build, ECR
push and scan, canary, cutover **and the 3-minute bake**. If you'd rather
compare without the bake, rerun deploys with `bake_seconds=0` and say so.

## 2. Environment setup time

**Span:** an empty AWS account/region until the instance is serving
`/health` with logging, metrics, alarms and the watchdog in place.

| Side | How |
|---|---|
| Manual | `tools/stopwatch.py docs/runbooks/manual-environment-setup.md --kind setup --out results/manual-setup-N.json` (18 console/CLI steps) |
| Automated | `terraform destroy`, then `scripts/bench/time-terraform-apply.sh results/auto-setup-N.json` (apply + first boot until `/health` answers) |

The bootstrap stack (state bucket, lock table, OIDC provider) is a one-time
step on both sides and is excluded from both.

## 3. Service recovery time

**Span:** fault injected → service healthy for 3 consecutive checks,
measured **from outside the host** by `tools/measure.py watch` polling
`/health` every 0.5 s. Detection time is included on both sides: the
automation has to notice the fault too.

Run with the `gameday` workflow (Actions → gameday → Run workflow):

| Scenario | Fault | Automated recovery path |
|---|---|---|
| `crash` | `kill -9` of the container's init process | Docker restart policy (`--restart unless-stopped`); watchdog as a backstop |
| `unhealthy` | `/chaos/unhealthy` makes `/health` return 503 | Watchdog sees failed probes → `docker restart` |
| `degraded-deploy` | Release passes the deploy gate, fails 45 s later | Watchdog restarts, detects flapping, **rolls back** to the previous release (measured until the previous version is serving) |
| `bad-deploy` | Release whose `/health` always fails | Canary rejects it; reported as **availability** (should be 100%), not recovery time |

| Side | How |
|---|---|
| Automated | `automation=on` |
| Manual | `automation=off`: the workflow disables the restart policy and the watchdog, and an on-call person recovers using `docs/runbooks/manual-recovery.md` while the job keeps measuring. Self-healing is restored at the end. |

Use the same `repetitions` on both sides. Report the scenarios separately
or as one combined row, and say which.

## Where the evidence lives

* `results/*.json`: one file per run (uploaded as workflow artifacts by `gameday.yml`)
* Job summaries of `deploy.yml`, `terraform.yml` and `gameday.yml`
* CloudWatch metrics in the `GameDay` namespace: `DeployDurationSeconds`,
  `PipelineDurationSeconds`, `RecoveryTimeSeconds`, `ContainerRestart`,
  `Rollback`, `HealthCheckFailed`, plus the dashboard
