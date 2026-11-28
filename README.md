# GameDay
[![ci](https://github.com/KelvinMah/GameDay/actions/workflows/ci.yml/badge.svg)](https://github.com/KelvinMah/GameDay/actions/workflows/ci.yml)
[![deploy](https://github.com/KelvinMah/GameDay/actions/workflows/deploy.yml/badge.svg)](https://github.com/KelvinMah/GameDay/actions/workflows/deploy.yml)

A small scoreboard API wrapped in a production-style delivery and reliability
setup on AWS. The service is deliberately simple; the project is everything
around it:

* **CI/CD**: GitHub Actions builds, tests and scans a Docker image, pushes it
  to **Amazon ECR**, and deploys it to **EC2** through SSM. No SSH and no
  stored AWS keys (GitHub OIDC).
* **Infrastructure as code**: **Terraform** provisions the VPC, networking,
  security groups, IAM (instance role and GitHub OIDC roles), ECR, EC2, S3,
  SSM parameters and all monitoring, with remote state in S3 and DynamoDB.
* **Monitoring and self-healing**: **CloudWatch** logs, metrics, alarms and a
  dashboard; health checks at four layers; **automated rollback** at deploy
  time, during the post-deploy bake, and at runtime.
* **GameDay drills**: chaos experiments (crashes, hung app, bad and degrading
  releases) that measure recovery from the outside, plus tooling that turns
  manual-vs-automated runs into before/after numbers.

## Architecture

```mermaid
flowchart LR
  dev[git push main] --> ci[GitHub Actions<br/>lint · tests · script tests<br/>image smoke test]
  ci --> build[build image<br/>tag = git SHA]
  build --> ecr[(Amazon ECR<br/>immutable tags<br/>scan on push)]
  build -->|OIDC| ssm[SSM Run Command]
  ssm --> host
  subgraph vpc[VPC · public subnet]
    host[EC2 · Amazon Linux 2023<br/>deploy.sh: canary → cutover → verify<br/>watchdog.timer every 10s]
    host --> c[(gameday container<br/>--restart unless-stopped<br/>HEALTHCHECK)]
  end
  ecr --> host
  c -->|awslogs| logs[CloudWatch Logs]
  host -->|PutMetricData| cw[CloudWatch metrics<br/>& alarms]
  cw --> sns[SNS email]
  cw -->|ec2:recover / reboot| host
  ci -. bake: /health + alarm .-> cw
  ci -. bake failed .-> rb[rollback via SSM]
  tf[Terraform] --> vpc & ecr & cw & iam[IAM + OIDC]
```

### Layers of health checking and rollback

| Layer | What checks | What happens on failure |
|---|---|---|
| Docker `HEALTHCHECK` + `--restart unless-stopped` | Container process and `/health` | Crashed container restarted in seconds |
| Deploy gate (`deploy.sh`) | Canary on :8081 must pass `/health` **and** report the new SHA on `/version` 3× in a row; checked again after cutover | Canary fails: release rejected, live untouched (exit 2). Fails after cutover: old container `docker start`ed (no pull), so rollback takes seconds (exit 3) |
| Watchdog (`watchdog.sh`, systemd timer, 10 s) | `/health` from the host | Restart, then rollback to the previous release once it exceeds N restarts in a 15-min window (catches releases that flap). Publishes `HealthCheckFailed`, `ContainerRestart`, `Rollback`, `RecoveryTimeSeconds` |
| Pipeline bake (`bake.sh`) | `/health` and `/version` from the internet, plus the CloudWatch alarm, for 3 min | `deploy.yml` rolls back through SSM |
| CloudWatch / EC2 | System and instance status checks | Auto-recover to new hardware / reboot |

A release that has been rolled away from is recorded in `bad_tags` and is
never chosen as a rollback target again.

## Repository layout

```
app/                    Flask service, Dockerfile (multi-stage, non-root), unit tests
deploy/host/            deploy.sh, rollback.sh, watchdog.sh, ssm-deploy.sh, systemd units
infra/bootstrap/        one-time: state bucket, lock table, GitHub OIDC provider, Terraform CI role
infra/terraform/        VPC, SG, IAM, ECR, S3, EC2 (+user data), CloudWatch, SNS, dashboard
.github/workflows/      ci, deploy, terraform, rollback, gameday
scripts/ci/             ssm-run.sh (run + await SSM commands), bake.sh
scripts/bench/          time-terraform-apply.sh
tools/                  measure.py, stopwatch.py, pipeline_durations.py, report.py
tests/host/             behaviour tests for the host scripts (fake docker/curl)
tests/tools/            tests for the measurement tooling
docs/                   METRICS.md (methodology) and the manual baseline runbooks
```

## Setup

Prerequisites: an AWS account, Terraform ≥ 1.6, AWS CLI v2, and a GitHub repo.

**1. Bootstrap (once, with admin credentials)**

```bash
cd infra/bootstrap
terraform init && terraform apply -var github_repo=<owner>/<repo>
terraform output -raw backend_config > ../terraform/backend.hcl
```

**2. GitHub configuration**

Create environments `production` and `infrastructure` (add yourself as a
required reviewer on `infrastructure`). Then add:

| Kind | Name | Value |
|---|---|---|
| secret | `AWS_TERRAFORM_ROLE_ARN` | bootstrap output `terraform_role_arn` |
| secret | `TF_BACKEND_CONFIG` | contents of `backend.hcl` |
| variable | `AWS_REGION` | e.g. `us-west-2` |
| variable | `ALARM_EMAIL` | where alarms go (optional) |

**3. Provision**: push a change under `infra/`, or run locally:

```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars   # edit github_repo, alarm_email
terraform init -backend-config=backend.hcl && terraform apply
terraform output github_variables
```

Copy each `github_variables` entry into a GitHub **variable**, and
`deploy_role_arn` into the `AWS_DEPLOY_ROLE_ARN` **secret**. Confirm the SNS
subscription email.

**4. Deploy**: push to `main`. `deploy.yml` runs CI, pushes `:<sha>` to
ECR, deploys and bakes. Open `APP_URL`:

```bash
curl $APP_URL/version
curl -X POST $APP_URL/api/games -H 'content-type: application/json' -d '{"home":"Canucks","away":"Oilers"}'
curl -X POST $APP_URL/api/games/1/score -H 'content-type: application/json' -d '{"team":"home","points":1}'
```

**Rollback by hand**: Actions → *rollback* → optional tag (empty = previous).

## GameDay drills

Actions → *gameday* → choose `scenario`, `automation` (`on` / `off` for the
manual baseline) and `repetitions`. Each run uploads `results/*.json` and
writes a summary table. See [docs/METRICS.md](docs/METRICS.md) for exactly
what is measured.

## Local development

```bash
make install && make test     # app + host-script + tooling tests
make run                      # container on :8080 with chaos enabled
make chaos-crash              # kill it, measure Docker's restart
make lint                     # ruff + shellcheck
```

## Cost and teardown

Runs on a single `t3.micro` (free-tier eligible) with an EIP, a few
CloudWatch alarms and custom metrics, and ECR storage: a few dollars a month
outside the free tier. `terraform destroy` in `infra/terraform` removes
everything except the bootstrap stack.

## Design notes

* **Single instance, on purpose.** Canary-then-cutover on one host has a
  brief gap (container stop → start, typically about 1–2 s). The `public`
  subnets span two AZs so an ALB with two instances (true blue/green) can
  be added without re-networking.
* **Immutable image tags** mean "roll back to SHA X" always runs exactly the
  bits that ran before. The ECR lifecycle policy keeps 30 images: that is
  the rollback window.
* **SSM instead of SSH**: no port 22, no keys; every deploy is an
  auditable SSM command.
* **Host scripts are versioned with the app**, synced to S3 on each deploy,
  and tested in CI against a fake Docker, so the rollback logic is tested
  before it runs in production.
