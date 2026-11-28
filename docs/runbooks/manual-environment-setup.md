# Manual environment setup runbook (baseline)

Builds by hand, in the AWS console and CLI, the same environment that
`terraform apply` creates. Time it with
`python tools/stopwatch.py docs/runbooks/manual-environment-setup.md --kind setup --out results/manual-setup-<n>.json`.

The automated counterpart is the `apply` job of `terraform.yml` on an
empty account (or `scripts/bench/time-terraform-apply.sh`), plus the
instance's first boot.

1. Create the VPC (10.40.0.0/16) with DNS hostnames enabled.
2. Create two public subnets in different AZs.
3. Create and attach an internet gateway; create a route table with 0.0.0.0/0 → IGW and associate both subnets.
4. Create the app security group: HTTP 80 in, all egress, no SSH.
5. Create the ECR repository with scan-on-push, immutable tags, and a lifecycle policy.
6. Create the S3 artifacts bucket (versioning, encryption, public access blocked) and upload the host scripts.
7. Create the chaos-token SecureString parameter in SSM Parameter Store.
8. Create the two CloudWatch log groups with 14-day retention and the 5xx / chaos metric filters.
9. Create the EC2 IAM role with SSM core, CloudWatch agent, ECR pull, logs, metrics, S3 and SSM-parameter permissions, and its instance profile.
10. Create the GitHub OIDC deploy role with its trust policy and permissions.
11. Launch an Amazon Linux 2023 instance (t3.micro, IMDSv2 only, encrypted gp3, detailed monitoring) with the role attached.
12. Allocate and associate an Elastic IP.
13. On the instance: install Docker, jq and the CloudWatch agent; write /etc/gameday/gameday.env; write and start the agent config.
14. On the instance: copy the host scripts into /opt/gameday/bin and install and enable the watchdog systemd timer.
15. Create the SNS topic and email subscription.
16. Create the CloudWatch alarms: health-check failed, rollback performed, 5xx, system status (recover), instance status (reboot), CPU.
17. Create the CloudWatch dashboard.
18. Verify: instance shows as managed in SSM, the timer is running, and the dashboard shows the watchdog metric.
