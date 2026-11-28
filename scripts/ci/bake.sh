#!/usr/bin/env bash
# Post-deploy bake: watch the new release from outside the host.
#
#   bake.sh <app-url> <expected-version> <bake-seconds> <alarm-name> <deploy-start-epoch>
#
# Fails (exit 1) if, during the bake window:
#   * /health fails 3 checks in a row, or
#   * /version stops reporting the expected version (the watchdog already
#     rolled back underneath us), or
#   * the HealthCheckFailed alarm transitions to ALARM after the deploy started.
# The deploy workflow rolls back when this fails.
set -euo pipefail

URL="${1%/}"; EXPECTED="$2"; BAKE="$3"; ALARM="$4"; DEPLOY_START="$5"
: "${AWS_REGION:?AWS_REGION must be set}"

end=$(( $(date +%s) + BAKE ))
fails=0 checks=0
while (( $(date +%s) < end )); do
  checks=$(( checks + 1 ))
  if curl -fsS -m 5 -o /dev/null "$URL/health"; then
    fails=0
    version=$(curl -fsS -m 5 "$URL/version" | jq -r .version 2>/dev/null || true)
    if [[ -n "$version" && "$version" != "$EXPECTED" ]]; then
      echo "::error::live version is $version, expected $EXPECTED (rolled back on host?)"
      exit 1
    fi
  else
    fails=$(( fails + 1 ))
    echo "::warning::health check failed ($fails consecutive)"
    (( fails >= 3 )) && { echo "::error::health failed 3 times in a row"; exit 1; }
  fi

  if (( checks % 3 == 0 )); then
    read -r state updated < <(aws cloudwatch describe-alarms --region "$AWS_REGION" \
      --alarm-names "$ALARM" \
      --query 'MetricAlarms[0].[StateValue,StateUpdatedTimestamp]' --output text)
    updated_epoch=$(date -d "$updated" +%s 2>/dev/null || echo 0)
    if [[ "$state" == "ALARM" ]] && (( updated_epoch >= DEPLOY_START )); then
      echo "::error::alarm $ALARM went into ALARM during bake"
      exit 1
    fi
  fi
  sleep 10
done
echo "bake passed: $checks checks over ${BAKE}s"
