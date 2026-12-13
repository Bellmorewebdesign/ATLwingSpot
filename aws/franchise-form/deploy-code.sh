#!/usr/bin/env bash
#
# Code-only deploy for the franchising form Lambda.
#
# Replaces lambda_function.py on the live function and changes NOTHING else:
# no environment variables, no IAM, no CORS, no throttling, no timeout. The
# only AWS write is `lambda update-function-code`, which by design cannot touch
# the function's configuration.
#
#   ./deploy-code.sh             # back up, preflight, deploy, verify
#   ./deploy-code.sh --dry-run   # back up and preflight only, deploy nothing
#
# Before it deploys it:
#   1. downloads the code that is live right now to a backup ZIP, so any manual
#      change made in the console can be restored exactly;
#   2. saves a snapshot of the environment and configuration; the env file holds
#      secrets, so it is written 0600 to a directory outside the repository and
#      is never printed;
#   3. refuses to continue unless FRANCHISE_RECIPIENT is a valid address and
#      SES_FROM and RATE_LIMIT_SECRET are set, because the new handler fails
#      closed (503) without them.
# After it deploys it checks that the environment is byte-for-byte identical
# to the snapshot and prints the rollback command.
#
# Needs: awscli v2, python3, zip, curl.

set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
FUNCTION="${FUNCTION_NAME:-atl-franchise-form}"
BACKUP_ROOT="${BACKUP_DIR:-$HOME/atl-lambda-backups}"
DRY_RUN=0
[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=1

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
say() { printf '\n\033[1m==> %s\033[0m\n' "$1"; }
ok()  { printf '    %s\n' "$1"; }
die() { printf '\n\033[31m!! %s\033[0m\n' "$1" >&2; exit 1; }

for dep in aws python3 zip curl; do
  command -v "$dep" >/dev/null 2>&1 || die "missing dependency: $dep"
done

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP="${BACKUP_ROOT}/${FUNCTION}-${STAMP}"
umask 077
mkdir -p "$BACKUP"

say "Function ${FUNCTION} in ${REGION}"
ok "account $(aws sts get-caller-identity --query Account --output text)"

# ------------------------------------------------------------------ backup
say "Backing up the live code to ${BACKUP}"
aws lambda get-function --function-name "$FUNCTION" --region "$REGION" \
  --query 'Code.Location' --output text > "$BACKUP/.url"
curl -fsS -o "$BACKUP/live-code.zip" "$(cat "$BACKUP/.url")"
rm -f "$BACKUP/.url"
ok "live-code.zip ($(wc -c < "$BACKUP/live-code.zip" | tr -d ' ') bytes)"

aws lambda get-function-configuration --function-name "$FUNCTION" --region "$REGION" \
  --output json > "$BACKUP/config.json"
python3 - "$BACKUP/config.json" "$BACKUP/env-before.json" <<'PY'
import json, sys
cfg = json.load(open(sys.argv[1]))
env = (cfg.get("Environment") or {}).get("Variables") or {}
json.dump(env, open(sys.argv[2], "w"), sort_keys=True, indent=2)
# config.json also contains the variables; strip them so only one file holds secrets.
cfg.pop("Environment", None)
json.dump(cfg, open(sys.argv[1], "w"), sort_keys=True, indent=2)
PY
ok "config.json, env-before.json (mode 0600, values not printed)"
OLD_SHA="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["CodeSha256"])' "$BACKUP/config.json")"
ok "live CodeSha256 ${OLD_SHA}"

# ---------------------------------------------------------------- preflight
say "Preflight"
python3 - "$BACKUP/env-before.json" <<'PY'
import json, re, sys
env = json.load(open(sys.argv[1]))
email = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
problems = []
to = env.get("FRANCHISE_RECIPIENT", "").strip()
if not email.match(to):
    problems.append("FRANCHISE_RECIPIENT is missing or not an email address")
for k in ("SES_FROM", "RATE_LIMIT_SECRET"):
    if not env.get(k, "").strip():
        problems.append(f"{k} is not set")
bcc = env.get("FRANCHISE_TEST_RECIPIENT", "").strip()
print(f"    To  (FRANCHISE_RECIPIENT):      {to or '(missing)'}")
print(f"    Bcc (FRANCHISE_TEST_RECIPIENT): {bcc or '(none)'}")
print(f"    SES_FROM set: {bool(env.get('SES_FROM'))}   RATE_LIMIT_SECRET set: {bool(env.get('RATE_LIMIT_SECRET'))}")
print(f"    archive queue: {'on' if env.get('SUBMISSIONS_QUEUE_URL') else 'off'}")
print(f"    {len(env)} variables in total, none will be changed")
if problems:
    for p in problems:
        print(f"    !! {p}")
    sys.exit(1)
PY

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cp "$HERE/lambda_function.py" "$TMP/"
python3 -m py_compile "$TMP/lambda_function.py"
(cd "$TMP" && zip -q -X function.zip lambda_function.py)
cp "$TMP/function.zip" "$BACKUP/new-code.zip"
ok "new package built and compiles"

if [[ "$DRY_RUN" -eq 1 ]]; then
  say "Dry run: nothing deployed. Backup kept in ${BACKUP}"
  exit 0
fi

# ------------------------------------------------------------------- deploy
say "Deploying code (update-function-code only)"
aws lambda update-function-code --function-name "$FUNCTION" --region "$REGION" \
  --zip-file "fileb://$TMP/function.zip" --query CodeSha256 --output text > "$TMP/sha"
aws lambda wait function-updated-v2 --function-name "$FUNCTION" --region "$REGION"
ok "new CodeSha256 $(cat "$TMP/sha")"

# ------------------------------------------------------------------- verify
say "Verifying the environment is unchanged"
aws lambda get-function-configuration --function-name "$FUNCTION" --region "$REGION" \
  --query 'Environment.Variables' --output json > "$TMP/env-after-raw.json"
python3 - "$BACKUP/env-before.json" "$TMP/env-after-raw.json" <<'PY'
import json, sys
before = json.load(open(sys.argv[1]))
after = json.load(open(sys.argv[2])) or {}
if before != after:
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    print(f"    !! environment differs on: {changed}")
    sys.exit(1)
print(f"    identical ({len(after)} variables)")
PY

say "Done"
ok "Backup of the previous code: ${BACKUP}/live-code.zip"
ok "To roll back:"
ok "  aws lambda update-function-code --function-name ${FUNCTION} --region ${REGION} \\"
ok "    --zip-file fileb://${BACKUP}/live-code.zip"
