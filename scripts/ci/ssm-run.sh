#!/usr/bin/env bash
# Run a command on the EC2 host through SSM Run Command, stream its output
# into the job log, and exit with the remote command's exit code.
#
#   ssm-run.sh <instance-id> <timeout-seconds> <command...>
set -euo pipefail

INSTANCE_ID="$1"; TIMEOUT="$2"; shift 2
COMMAND="$*"
: "${AWS_REGION:?AWS_REGION must be set}"

params=$(jq -nc --arg c "$COMMAND" --arg t "$TIMEOUT" '{commands: [$c], executionTimeout: [$t]}')
CMD_ID=$(aws ssm send-command \
  --region "$AWS_REGION" \
  --instance-ids "$INSTANCE_ID" \
  --document-name AWS-RunShellScript \
  --comment "gameday ${GITHUB_WORKFLOW:-manual} ${GITHUB_RUN_ID:-}" \
  --parameters "$params" \
  --timeout-seconds 60 \
  --query Command.CommandId --output text)
echo "SSM command $CMD_ID on $INSTANCE_ID: $COMMAND"

deadline=$(( $(date +%s) + TIMEOUT + 60 ))
status=Pending
while (( $(date +%s) < deadline )); do
  sleep 3
  status=$(aws ssm get-command-invocation --region "$AWS_REGION" \
    --command-id "$CMD_ID" --instance-id "$INSTANCE_ID" \
    --query Status --output text 2>/dev/null || echo Pending)
  case "$status" in
    Success|Failed|Cancelled|TimedOut|Cancelling) break ;;
  esac
done

result=$(aws ssm get-command-invocation --region "$AWS_REGION" \
  --command-id "$CMD_ID" --instance-id "$INSTANCE_ID" --output json)
echo "::group::remote stdout"; jq -r '.StandardOutputContent' <<<"$result"; echo "::endgroup::"
echo "::group::remote stderr"; jq -r '.StandardErrorContent' <<<"$result"; echo "::endgroup::"

code=$(jq -r '.ResponseCode' <<<"$result")
echo "SSM status=$status exit=$code"
[[ "$status" == "Success" ]] && exit 0
# ResponseCode is -1 when the command never ran (timeout, agent offline).
(( code > 0 )) && exit "$code"
exit 1
