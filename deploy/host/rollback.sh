#!/usr/bin/env bash
# Roll back to the previous release (or to an explicit tag).
#
#   rollback.sh            # previous_tag recorded by the last good deploy
#   rollback.sh <tag>      # any tag still in ECR
#
# Goes through deploy.sh so the target is canaried and verified like any
# other release; deploy.sh publishes the Rollback metric on success.
set -euo pipefail
export SCRIPT_NAME=rollback
source "$(dirname "$(readlink -f "$0")")/common.sh"

TARGET="${1:-$(read_state "$PREVIOUS_FILE")}"
[[ -n "$TARGET" ]] || die "no previous release recorded and no tag given"

log WARN "rolling back from $(read_state "$CURRENT_FILE") to $TARGET"
exec "$(dirname "$(readlink -f "$0")")/deploy.sh" "$TARGET" --rollback
