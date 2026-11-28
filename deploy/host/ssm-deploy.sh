#!/usr/bin/env bash
# Entry point the CI pipeline runs on the instance through SSM Run Command.
#
#   ssm-deploy.sh deploy   <tag>
#   ssm-deploy.sh rollback [tag]
#   ssm-deploy.sh status
#
# Re-syncs the host scripts from S3 first, so script changes merged to main
# reach the host on the next deploy without replacing the instance.
set -euo pipefail
source /etc/gameday/gameday.env

BIN=/opt/gameday/bin
aws s3 sync "s3://$ARTIFACTS_BUCKET/host/" "$BIN/" --region "$AWS_REGION" --only-show-errors
chmod 0755 "$BIN"/*.sh
if ! cmp -s "$BIN/systemd/gameday-watchdog.timer" /etc/systemd/system/gameday-watchdog.timer \
   || ! cmp -s "$BIN/systemd/gameday-watchdog.service" /etc/systemd/system/gameday-watchdog.service; then
  install -m 0644 "$BIN"/systemd/*.service "$BIN"/systemd/*.timer /etc/systemd/system/
  systemctl daemon-reload
  systemctl restart gameday-watchdog.timer
fi

cmd="${1:-}"; shift || true
case "$cmd" in
  deploy)   "$BIN/deploy.sh" "$@" 2> >(tee -a "$LOG_DIR/deploy.log" >&2) ;;
  rollback) "$BIN/rollback.sh" "$@" 2> >(tee -a "$LOG_DIR/deploy.log" >&2) ;;
  status)
    echo "current:  $(cat "$STATE_DIR/current_tag" 2>/dev/null || echo none)"
    echo "previous: $(cat "$STATE_DIR/previous_tag" 2>/dev/null || echo none)"
    docker ps --filter "name=$CONTAINER_NAME" --format '{{.Names}}\t{{.Image}}\t{{.Status}}'
    tail -n 5 "$STATE_DIR/history.log" 2>/dev/null || true
    ;;
  *) echo "usage: ssm-deploy.sh deploy <tag> | rollback [tag] | status" >&2; exit 64 ;;
esac
