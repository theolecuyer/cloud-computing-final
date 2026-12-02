#!/usr/bin/env bash
# Pause (cost saving) or resume the stack. Data, Cognito users, DNS and S3 stay untouched.
#   scripts/pause.sh pause   → terraform paused=true (removes RDS Proxy, VPC endpoints, warmer) + stop RDS
#   scripts/pause.sh resume  → start RDS (waits until available) + terraform paused=false
# Note: AWS auto-starts a stopped RDS instance after 7 days.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TF="$ROOT/infra/envs/prod"
DB="formcoach-db"

set_paused() {
  python3 - "$1" "$TF/settings.auto.tfvars.json" <<'PY'
import json, sys
p = sys.argv[2]; d = json.load(open(p)); d["paused"] = sys.argv[1] == "true"
json.dump(d, open(p, "w"), indent=2); open(p, "a").write("\n")
PY
}

case "${1:-}" in
  pause)
    set_paused true
    (cd "$TF" && terraform apply -auto-approve -input=false)
    state=$(aws rds describe-db-instances --db-instance-identifier "$DB" --query 'DBInstances[0].DBInstanceStatus' --output text)
    [[ "$state" == "available" ]] && aws rds stop-db-instance --db-instance-identifier "$DB" >/dev/null
    echo "Paused. RDS: stopping (was $state)."
    ;;
  resume)
    state=$(aws rds describe-db-instances --db-instance-identifier "$DB" --query 'DBInstances[0].DBInstanceStatus' --output text)
    [[ "$state" == "stopped" ]] && aws rds start-db-instance --db-instance-identifier "$DB" >/dev/null
    echo "Waiting for RDS to become available…"
    aws rds wait db-instance-available --db-instance-identifier "$DB"
    set_paused false
    (cd "$TF" && terraform apply -auto-approve -input=false)
    echo "Resumed. Proxy + endpoints recreated; give the proxy a minute, then check /v1/status."
    ;;
  *) echo "usage: $0 pause|resume" >&2; exit 2 ;;
esac
