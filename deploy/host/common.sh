#!/usr/bin/env bash
# Shared helpers for the GameDay host scripts (deploy, rollback, watchdog).
# Sourced, not executed.

# shellcheck disable=SC1090
GAMEDAY_ENV_FILE="${GAMEDAY_ENV_FILE:-/etc/gameday/gameday.env}"
if [[ -f "$GAMEDAY_ENV_FILE" ]]; then
  set -a; source "$GAMEDAY_ENV_FILE"; set +a
fi

: "${AWS_REGION:=us-west-2}"
: "${PROJECT:=gameday}"
: "${APP_ENV:=production}"
: "${CONTAINER_NAME:=$PROJECT}"
: "${CONTAINER_PORT:=8080}"
: "${HOST_PORT:=80}"
: "${CANARY_PORT:=8081}"
: "${METRIC_NAMESPACE:=GameDay}"
: "${STATE_DIR:=/var/lib/gameday}"
: "${LOG_DIR:=/var/log/gameday}"
: "${IMAGE_REPO:=${ECR_REPOSITORY_URL:-}}"
: "${LOG_DRIVER:=awslogs}"
: "${CHAOS_ENABLED:=false}"
: "${HEALTH_TIMEOUT:=60}"     # seconds a new container gets to become healthy
: "${HEALTH_INTERVAL:=2}"     # seconds between probes
: "${CONTAINER_MEMORY:=400m}"
: "${KEEP_LOCAL_IMAGES:=3}"

mkdir -p "$STATE_DIR" "$LOG_DIR"

# Used by the scripts that source this file.
# shellcheck disable=SC2034
CURRENT_FILE="$STATE_DIR/current_tag"
# shellcheck disable=SC2034
PREVIOUS_FILE="$STATE_DIR/previous_tag"
HISTORY_FILE="$STATE_DIR/history.log"

log() {
  # One JSON object per line so CloudWatch Logs Insights can parse fields.
  local level="$1"; shift
  local msg="$*"
  msg="${msg//\\/\\\\}"; msg="${msg//\"/\\\"}"
  printf '{"ts":"%s","level":"%s","script":"%s","msg":"%s"}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$level" "${SCRIPT_NAME:-host}" "$msg" >&2
}

die() { log ERROR "$*"; exit 1; }

now_s() { date +%s; }

read_state() { [[ -s "$1" ]] && cat "$1" || true; }

write_state() { printf '%s\n' "$2" > "$1.tmp" && mv "$1.tmp" "$1"; }

# ------------------------------------------------------------- metrics
_instance_id=""
instance_id() {
  if [[ -z "$_instance_id" ]]; then
    if [[ -n "${INSTANCE_ID:-}" ]]; then
      _instance_id="$INSTANCE_ID"
    else
      local token
      token=$(curl -fsS -m 2 -X PUT "http://169.254.169.254/latest/api/token" \
        -H "X-aws-ec2-metadata-token-ttl-seconds: 300" 2>/dev/null || true)
      _instance_id=$(curl -fsS -m 2 -H "X-aws-ec2-metadata-token: $token" \
        "http://169.254.169.254/latest/meta-data/instance-id" 2>/dev/null || echo "local")
    fi
  fi
  printf '%s' "$_instance_id"
}

# put_metric NAME VALUE [UNIT]
put_metric() {
  local name="$1" value="$2" unit="${3:-Count}"
  if [[ "${METRICS_DISABLED:-0}" == "1" ]]; then
    [[ -n "${METRICS_FILE:-}" ]] && printf '%s %s %s\n' "$name" "$value" "$unit" >> "$METRICS_FILE"
    return 0
  fi
  aws cloudwatch put-metric-data --region "$AWS_REGION" --namespace "$METRIC_NAMESPACE" \
    --metric-data "MetricName=$name,Value=$value,Unit=$unit,Dimensions=[{Name=InstanceId,Value=$(instance_id)}]" \
    >/dev/null 2>&1 || log WARN "failed to publish metric $name"
}

# ------------------------------------------------------------- docker
image_ref() { printf '%s:%s' "$IMAGE_REPO" "$1"; }

ecr_login() {
  [[ "${SKIP_ECR_LOGIN:-0}" == "1" ]] && return 0
  local registry="${IMAGE_REPO%%/*}"
  aws ecr get-login-password --region "$AWS_REGION" \
    | docker login --username AWS --password-stdin "$registry" >/dev/null
}

chaos_token() {
  if [[ "$CHAOS_ENABLED" != "true" ]]; then return 0; fi
  if [[ -n "${CHAOS_TOKEN:-}" ]]; then printf '%s' "$CHAOS_TOKEN"; return 0; fi
  [[ -z "${CHAOS_TOKEN_PARAM:-}" ]] && return 0
  aws ssm get-parameter --region "$AWS_REGION" --name "$CHAOS_TOKEN_PARAM" \
    --with-decryption --query Parameter.Value --output text 2>/dev/null || true
}

container_exists()  { docker inspect "$1" >/dev/null 2>&1; }
container_running() { [[ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" == "true" ]]; }
container_tag()     { local img; img=$(docker inspect -f '{{.Config.Image}}' "$1" 2>/dev/null) && printf '%s' "${img##*:}"; }

# run_container NAME HOST_PORT TAG
run_container() {
  local name="$1" port="$2" tag="$3"
  local -a log_opts=(--log-driver "$LOG_DRIVER")
  if [[ "$LOG_DRIVER" == "awslogs" ]]; then
    log_opts+=(--log-opt "awslogs-region=$AWS_REGION"
               --log-opt "awslogs-group=$APP_LOG_GROUP"
               --log-opt "awslogs-stream=$(instance_id)/$name/$tag")
  fi
  docker run -d \
    --name "$name" \
    --init \
    --restart unless-stopped \
    --memory "$CONTAINER_MEMORY" \
    -p "$port:$CONTAINER_PORT" \
    "${log_opts[@]}" \
    -e "APP_VERSION=$tag" \
    -e "GIT_SHA=$tag" \
    -e "APP_ENV=$APP_ENV" \
    -e "CHAOS_ENABLED=$CHAOS_ENABLED" \
    -e "CHAOS_TOKEN=$(chaos_token)" \
    --label "gameday.tag=$tag" \
    "$(image_ref "$tag")" >/dev/null
}

# ------------------------------------------------------------- health
# probe PORT -> 0 if /health returns 200
probe() {
  curl -fsS -m 3 -o /dev/null "http://127.0.0.1:$1/health" 2>/dev/null
}

# probe_version PORT -> prints the version the service reports
probe_version() {
  curl -fsS -m 3 "http://127.0.0.1:$1/version" 2>/dev/null \
    | sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p'
}

# wait_healthy PORT EXPECTED_TAG [TIMEOUT] -> 0 once /health is 200 and
# /version reports EXPECTED_TAG (proves the *new* build is the one answering).
wait_healthy() {
  local port="$1" expected="$2" timeout="${3:-$HEALTH_TIMEOUT}"
  local deadline=$(( $(now_s) + timeout )) consecutive=0
  while (( $(now_s) < deadline )); do
    if probe "$port" && [[ "$(probe_version "$port")" == "$expected" ]]; then
      consecutive=$(( consecutive + 1 ))
      # Three passes in a row, so a container that answers once and then
      # crashes does not get promoted.
      (( consecutive >= 3 )) && return 0
    else
      consecutive=0
    fi
    sleep "$HEALTH_INTERVAL"
  done
  return 1
}

record_history() {
  printf '%s %s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$2" >> "$HISTORY_FILE"
}
