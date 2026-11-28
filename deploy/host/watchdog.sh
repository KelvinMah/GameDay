#!/usr/bin/env bash
# One health-check pass, run every 10s by gameday-watchdog.timer.
#
# Escalation ladder for the live container:
#   healthy                      -> HealthCheckFailed=0 (and close any incident,
#                                   publishing RecoveryTimeSeconds)
#   missing / exited             -> start it again           (ContainerRestart)
#   running, unhealthy, in grace -> wait (Docker may have just restarted it)
#   running, unhealthy           -> docker restart, up to WATCHDOG_RESTART_LIMIT
#                                   restarts per WATCHDOG_RESTART_WINDOW seconds
#   still unhealthy / flapping   -> rollback.sh to the previous release (Rollback)
#
# Restarts are counted over a sliding window rather than per incident: a
# release that recovers after each restart and then degrades again (memory
# leak, poisoned cache) would otherwise flap forever and never be rolled back.
#
# Every pass publishes HealthCheckFailed, which drives the CloudWatch alarm
# and the deploy workflow's bake-period check.
set -euo pipefail
export SCRIPT_NAME=watchdog
source "$(dirname "$(readlink -f "$0")")/common.sh"

: "${WATCHDOG_RESTART_LIMIT:=2}"
: "${WATCHDOG_GRACE_SECONDS:=20}"
: "${WATCHDOG_RESTART_WINDOW:=900}"

LIVE="$CONTAINER_NAME"
INCIDENT_FILE="$STATE_DIR/incident_start"
RESTARTS_FILE="$STATE_DIR/restart_count"   # one epoch per restart

# Never act while a deploy is mid-flight; that deploy owns the container.
exec 9>"$STATE_DIR/deploy.lock"
if ! flock -n 9; then
  log INFO "deploy in progress; skipping check"
  exit 0
fi

CURRENT="$(read_state "$CURRENT_FILE")"
if [[ -z "$CURRENT" ]]; then
  log INFO "no release deployed yet"
  put_metric HealthCheckFailed 0
  exit 0
fi

# --------------------------------------------------------------- healthy
if probe "$HOST_PORT"; then
  put_metric HealthCheckFailed 0
  if [[ -s "$INCIDENT_FILE" ]]; then
    started="$(cat "$INCIDENT_FILE")"
    recovery=$(( $(now_s) - started ))
    put_metric RecoveryTimeSeconds "$recovery" Seconds
    log INFO "recovered after ${recovery}s"
    rm -f "$INCIDENT_FILE"
  fi
  exit 0
fi

# ------------------------------------------------------------- unhealthy
put_metric HealthCheckFailed 1
[[ -s "$INCIDENT_FILE" ]] || now_s > "$INCIDENT_FILE"
cutoff=$(( $(now_s) - WATCHDOG_RESTART_WINDOW ))
restarts=0
if [[ -s "$RESTARTS_FILE" ]]; then
  restarts=$(awk -v c="$cutoff" '$1 >= c' "$RESTARTS_FILE" | wc -l)
fi
bump_restarts() { now_s >> "$RESTARTS_FILE"; put_metric ContainerRestart 1; }

if ! container_exists "$LIVE"; then
  log ERROR "live container missing; recreating $CURRENT"
  run_container "$LIVE" "$HOST_PORT" "$CURRENT"
  bump_restarts
  exit 0
fi

if ! container_running "$LIVE"; then
  log ERROR "live container not running; starting it"
  docker start "$LIVE" >/dev/null
  bump_restarts
  exit 0
fi

started_at="$(docker inspect -f '{{.State.StartedAt}}' "$LIVE" 2>/dev/null || true)"
if [[ -n "$started_at" ]]; then
  up=$(( $(now_s) - $(date -d "$started_at" +%s 2>/dev/null || echo 0) ))
  if (( up < WATCHDOG_GRACE_SECONDS )); then
    log WARN "unhealthy but container only ${up}s old; within grace period"
    exit 0
  fi
fi

if (( restarts < WATCHDOG_RESTART_LIMIT )); then
  log WARN "unhealthy; restart $(( restarts + 1 ))/$WATCHDOG_RESTART_LIMIT"
  docker restart -t 5 "$LIVE" >/dev/null
  bump_restarts
  exit 0
fi

PREVIOUS="$(read_state "$PREVIOUS_FILE")"
if [[ -n "$PREVIOUS" ]]; then
  log ERROR "unhealthy after $restarts restarts in ${WATCHDOG_RESTART_WINDOW}s; rolling back $CURRENT -> $PREVIOUS"
  GAMEDAY_LOCK_HELD=1 "$(dirname "$(readlink -f "$0")")/rollback.sh" "$PREVIOUS" \
    || log ERROR "automated rollback failed"
  exit 0
fi

log ERROR "still unhealthy and no previous release to roll back to; restarting again"
docker restart -t 5 "$LIVE" >/dev/null
bump_restarts
