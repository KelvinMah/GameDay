#!/usr/bin/env bash
# Time a from-scratch environment build: terraform apply + instance first
# boot until the service answers /health. Writes a result file report.py
# understands. Run against an empty stack (after `terraform destroy`).
#
#   scripts/bench/time-terraform-apply.sh results/auto-setup-1.json
set -euo pipefail
OUT="$(realpath -m "${1:?usage: time-terraform-apply.sh <out.json>}")"
cd "$(dirname "$0")/../../infra/terraform"

start=$(date +%s)
terraform apply -auto-approve -input=false
url=$(terraform output -raw app_url)
applied=$(date +%s)

echo "waiting for first boot to finish and serve $url/health ..."
until curl -fsS -m 3 -o /dev/null "$url/health"; do
  (( $(date +%s) - start > 1800 )) && { echo "timed out" >&2; exit 1; }
  sleep 5
done
end=$(date +%s)

mkdir -p "$(dirname "$OUT")"
cat > "$OUT" <<JSON
{
  "kind": "setup",
  "scenario": "setup",
  "mode": "automated",
  "value_s": $(( end - start )),
  "terraform_apply_s": $(( applied - start )),
  "first_boot_s": $(( end - applied )),
  "ts": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}
JSON
echo "environment ready in $(( end - start ))s -> $OUT"
