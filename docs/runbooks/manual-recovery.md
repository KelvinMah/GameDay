# Manual recovery runbook (baseline)

Used during `gameday.yml` runs with `automation=off`: the Docker restart
policy and the watchdog are disabled, and a person recovers the service.
`tools/measure.py` measures from fault injection to stable recovery, so
noticing the problem counts too, exactly as it does for the automation.

The operator is watching the alarm email / dashboard, as an on-call
engineer would be.

1. Notice the alarm (SNS email or the CloudWatch dashboard) and acknowledge it.
2. Open a shell on the instance: `aws ssm start-session --target <instance-id>`.
3. Inspect state: `docker ps -a --filter name=gameday` and `curl -s localhost/health`.
4. Read the last log lines: `docker logs --tail 50 gameday`.
5. Recover: `docker start gameday` if it exited, `docker restart gameday` if it is running but unhealthy; for a bad release, re-run the previous tag (see `/var/lib/gameday/current_tag` and the release notes).
6. Verify `curl localhost/health` returns 200 three times in a row.
7. Confirm the alarm returns to OK and note the incident.
