#!/usr/bin/env bash
# Zero-guesswork deploy of one image tag onto this host.
#
#   deploy.sh <tag> [--rollback]
#
# 1. Pull the image from ECR.
# 2. Canary: start it on CANARY_PORT and require /health=200 and
#    /version=<tag> three times in a row. A failing canary is discarded and
#    the running release is never touched (exit 2).
# 3. Cut over: stop the live container (kept, not deleted), start the new
#    one on HOST_PORT and verify again.
# 4. If verification fails, roll back automatically: remove the new
#    container and `docker start` the old one. No image pull is needed, so
#    rollback takes seconds (exit 3).
# 5. On success, record current/previous tags for rollback.sh and the
#    watchdog, publish DeployDurationSeconds, and prune old images.
set -euo pipefail
export SCRIPT_NAME=deploy
source "$(dirname "$(readlink -f "$0")")/common.sh"

TAG="${1:-}"
MODE="${2:-}"
[[ -n "$TAG" ]] || die "usage: deploy.sh <image-tag> [--rollback]"
[[ "$TAG" =~ ^[A-Za-z0-9._-]{1,128}$ ]] || die "invalid image tag: $TAG"

LIVE="$CONTAINER_NAME"
CANARY="$CONTAINER_NAME-canary"
OLD="$CONTAINER_NAME-previous"

# One deploy at a time. The watchdog holds this lock while it acts and sets
# GAMEDAY_LOCK_HELD=1 when it calls rollback.sh, so it does not deadlock.
if [[ "${GAMEDAY_LOCK_HELD:-0}" != "1" ]]; then
  exec 9>"$STATE_DIR/deploy.lock"
  flock -w 300 9 || die "another deploy is still running"
fi

START=$(now_s)
CURRENT_TAG="$(read_state "$CURRENT_FILE")"
log INFO "deploy start tag=$TAG current=${CURRENT_TAG:-none} mode=${MODE:-normal}"

finish() {  # finish RESULT EXIT_CODE
  local elapsed=$(( $(now_s) - START ))
  put_metric DeployDurationSeconds "$elapsed" Seconds
  put_metric DeploySuccess "$([[ "$1" == success ]] && echo 1 || echo 0)"
  record_history "$1" "$TAG"
  log INFO "deploy end result=$1 tag=$TAG duration_s=$elapsed"
  exit "$2"
}

if [[ "$TAG" == "$CURRENT_TAG" ]] && container_running "$LIVE" && probe "$HOST_PORT"; then
  log INFO "tag $TAG already live and healthy; nothing to do"
  finish noop 0
fi

# --------------------------------------------------------------- 1. pull
ecr_login
docker pull -q "$(image_ref "$TAG")" >/dev/null || { log ERROR "pull failed for $TAG"; finish pull_failed 1; }

# ------------------------------------------------------------- 2. canary
docker rm -f "$CANARY" >/dev/null 2>&1 || true
run_container "$CANARY" "$CANARY_PORT" "$TAG"
if ! wait_healthy "$CANARY_PORT" "$TAG"; then
  log ERROR "canary for $TAG never became healthy; live release left untouched"
  docker logs --tail 50 "$CANARY" 2>&1 | sed 's/^/  canary| /' >&2 || true
  docker rm -f "$CANARY" >/dev/null 2>&1 || true
  put_metric DeployRejected 1
  finish canary_failed 2
fi
docker rm -f "$CANARY" >/dev/null
log INFO "canary healthy"

# ----------------------------------------------------------- 3. cut over
docker rm -f "$OLD" >/dev/null 2>&1 || true
HAD_LIVE=0
if container_exists "$LIVE"; then
  HAD_LIVE=1
  docker stop -t 10 "$LIVE" >/dev/null || true
  docker rename "$LIVE" "$OLD"
fi
run_container "$LIVE" "$HOST_PORT" "$TAG"

if wait_healthy "$HOST_PORT" "$TAG"; then
  # ------------------------------------------------------- 5. success
  docker rm -f "$OLD" >/dev/null 2>&1 || true
  if [[ "$MODE" == "--rollback" ]]; then
    # The release we rolled away from is bad: never make it a rollback
    # target, so a second incident cannot bounce us back onto it.
    [[ -n "$CURRENT_TAG" ]] && printf '%s\n' "$CURRENT_TAG" >> "$STATE_DIR/bad_tags"
    rm -f "$PREVIOUS_FILE"
  elif [[ -n "$CURRENT_TAG" && "$CURRENT_TAG" != "$TAG" ]]; then
    write_state "$PREVIOUS_FILE" "$CURRENT_TAG"
  fi
  write_state "$CURRENT_FILE" "$TAG"
  # A deploy (usually the watchdog's rollback) that ends an open incident
  # closes it here, so its recovery time is still reported.
  if [[ -s "$STATE_DIR/incident_start" ]]; then
    put_metric RecoveryTimeSeconds "$(( $(now_s) - $(cat "$STATE_DIR/incident_start") ))" Seconds
  fi
  rm -f "$STATE_DIR/restart_count" "$STATE_DIR/incident_start"
  # Keep the newest few images locally so a rollback never waits on a pull.
  docker images "$IMAGE_REPO" --format '{{.Tag}}' 2>/dev/null \
    | tail -n +$(( KEEP_LOCAL_IMAGES + 1 )) \
    | while read -r old_tag; do
        [[ "$old_tag" == "$TAG" || "$old_tag" == "$CURRENT_TAG" ]] && continue
        docker rmi "$(image_ref "$old_tag")" >/dev/null 2>&1 || true
      done
  [[ "$MODE" == "--rollback" ]] && put_metric Rollback 1
  finish success 0
fi

# ---------------------------------------------------------- 4. rollback
log ERROR "$TAG failed verification after cutover; rolling back"
RB_START=$(now_s)
docker rm -f "$LIVE" >/dev/null 2>&1 || true
if (( HAD_LIVE )); then
  docker rename "$OLD" "$LIVE"
  docker start "$LIVE" >/dev/null
  if wait_healthy "$HOST_PORT" "$CURRENT_TAG" 30; then
    put_metric Rollback 1
    put_metric RecoveryTimeSeconds "$(( $(now_s) - RB_START ))" Seconds
    log INFO "rolled back to $CURRENT_TAG in $(( $(now_s) - RB_START ))s"
    finish rolled_back 3
  fi
  log ERROR "previous release $CURRENT_TAG also unhealthy after rollback"
  finish rollback_failed 4
fi
log ERROR "no previous container to roll back to"
finish failed_no_previous 4
