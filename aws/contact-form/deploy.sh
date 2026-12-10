#!/usr/bin/env bash
#
# Deploy the Contact Us form backend: stack atl-contact-form (see README.md).
# Safe to run again any time; it is also how code or setting changes go out.
#
#   TEST_RECIPIENT=bellmorewebdesign@gmail.com ./deploy.sh
#                         first deploy, with the temporary testing BCC
#   ./deploy.sh           later deploys: keeps the current BCC setting
#   TEST_RECIPIENT= ./deploy.sh
#                         (empty) remove the BCC: contactus@ only
#
# What it does for you:
#   * reads the SES sender from the existing atl-franchise-form Lambda;
#   * generates the rate-limit secret on the first deploy, and reuses the
#     deployed one after that (it is never printed or written to a file);
#   * refuses to start if anything it would create already exists outside
#     the stack (for example from earlier manual steps), so nothing is
#     overwritten;
#   * publishes POST /contact on the API if its stage does not auto-deploy.
#
# Needs: awscli v2, the SAM CLI and python3 (all in AWS CloudShell), in the
# account and region of the franchise form (us-east-1).

set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
STACK="atl-contact-form"
API_ID="${API_ID:-jva4k2azf7}"
ALERT_TOPIC="atl-franchise-submissions-alerts"
VAULT="atl-franchise-vault"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

say()  { printf '\n\033[1m==> %s\033[0m\n' "$1"; }
ok()   { printf '    %s\n' "$1"; }
die()  { printf '\n\033[31mSTOPPED:\033[0m %s\n' "$1" >&2; exit 1; }

for dep in aws sam python3; do
  command -v "$dep" >/dev/null 2>&1 || die "missing dependency: $dep"
done

ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
stack_exists() {
  aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" >/dev/null 2>&1
}
lambda_env() {   # $1 function, $2 variable
  aws lambda get-function-configuration --function-name "$1" --region "$REGION" \
    --query "Environment.Variables.$2" --output text 2>/dev/null | sed 's/^None$//'
}

say "Checks (account ${ACCOUNT}, ${REGION})"

# --- what we reuse must exist
SES_FROM="$(lambda_env atl-franchise-form SES_FROM)"
[[ -n "$SES_FROM" ]] || die "could not read SES_FROM from the atl-franchise-form Lambda."
ok "SES sender (from atl-franchise-form): ${SES_FROM}"

aws apigatewayv2 get-api --api-id "$API_ID" --region "$REGION" >/dev/null 2>&1 \
  || die "the form API ${API_ID} was not found."
ok "form API: ${API_ID}"

aws sns get-topic-attributes --region "$REGION" \
  --topic-arn "arn:aws:sns:${REGION}:${ACCOUNT}:${ALERT_TOPIC}" >/dev/null 2>&1 \
  || die "alert topic ${ALERT_TOPIC} not found (it comes from the atl-franchise-archive stack)."
ok "alerts go to the existing topic: ${ALERT_TOPIC}"

aws backup describe-backup-vault --backup-vault-name "$VAULT" --region "$REGION" >/dev/null 2>&1 \
  || die "backup vault ${VAULT} not found (it comes from the atl-franchise-archive stack)."
ok "daily backups go to the existing vault: ${VAULT}"

# --- on the first deploy, nothing the stack creates may already exist
if ! stack_exists; then
  found=()
  aws lambda get-function --function-name atl-contact-form --region "$REGION" >/dev/null 2>&1 && found+=("Lambda atl-contact-form")
  aws lambda get-function --function-name atl-contact-archive --region "$REGION" >/dev/null 2>&1 && found+=("Lambda atl-contact-archive")
  for t in atl-contact-form-ratelimit atl-contact-submissions; do
    aws dynamodb describe-table --table-name "$t" --region "$REGION" >/dev/null 2>&1 && found+=("DynamoDB table $t")
  done
  for q in atl-contact-submissions atl-contact-submissions-dlq; do
    aws sqs get-queue-url --queue-name "$q" --region "$REGION" >/dev/null 2>&1 && found+=("SQS queue $q")
  done
  for g in /aws/lambda/atl-contact-form /aws/lambda/atl-contact-archive; do
    [[ "$(aws logs describe-log-groups --log-group-name-prefix "$g" --region "$REGION" \
      --query "logGroups[?logGroupName=='$g'] | length(@)" --output text)" != "0" ]] && found+=("log group $g")
  done
  aws apigatewayv2 get-routes --api-id "$API_ID" --region "$REGION" --query 'Items[].RouteKey' --output text \
    | tr '\t' '\n' | grep -qx 'POST /contact' && found+=("route POST /contact on API ${API_ID}")
  if (( ${#found[@]} )); then
    printf '\n    Already exists, outside this stack:\n' >&2
    printf '      - %s\n' "${found[@]}" >&2
    die "these were probably made by earlier manual steps. See 'Leftovers from manual steps' in README.md."
  fi
  ok "nothing in the way of a first deploy"
fi

# --- settings
if stack_exists; then
  RL_SECRET="$(lambda_env atl-contact-form RATE_LIMIT_SECRET)"
  [[ -n "$RL_SECRET" ]] || die "could not read the current RATE_LIMIT_SECRET from atl-contact-form."
  ok "rate-limit secret: reusing the deployed one"
  # ${VAR-…} (no colon): an explicitly empty TEST_RECIPIENT= clears it; unset keeps it.
  TEST_RECIPIENT="${TEST_RECIPIENT-$(lambda_env atl-contact-form CONTACT_TEST_RECIPIENT)}"
else
  RL_SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  ok "rate-limit secret: generated (not shown, not saved anywhere but the Lambda)"
  TEST_RECIPIENT="${TEST_RECIPIENT-}"
fi
ok "emails go To: contactus@atlwingspot.com"
ok "testing BCC:  ${TEST_RECIPIENT:-(none)}"

# --- SES sandbox: every recipient must then be verified
if [[ "$(aws sesv2 get-account --region "$REGION" --query ProductionAccessEnabled --output text 2>/dev/null)" == "False" ]]; then
  printf '\n    SES is in the sandbox: contactus@atlwingspot.com%s must be verified\n' \
    "${TEST_RECIPIENT:+ and $TEST_RECIPIENT}"
  printf '    identities, or sends will fail with 502. See README.md, step 2.\n'
fi

say "Deploying stack ${STACK}"
# Always passed: left out, sam deploy would reuse the previous value, so the
# BCC could never be removed. "none" means no BCC.
OVERRIDES=("SesFrom=${SES_FROM}" "RateLimitSecret=${RL_SECRET}" "HttpApiId=${API_ID}"
  "ContactTestRecipient=${TEST_RECIPIENT:-none}")

# No `sam build`: neither function has dependencies beyond boto3, which Lambda provides.
sam deploy \
  --template-file template.yaml \
  --stack-name "$STACK" \
  --region "$REGION" \
  --capabilities CAPABILITY_IAM \
  --resolve-s3 \
  --no-fail-on-empty-changeset \
  --parameter-overrides "${OVERRIDES[@]}"
unset RL_SECRET

say "Publishing the route"
AUTO="$(aws apigatewayv2 get-stage --api-id "$API_ID" --stage-name '$default' --region "$REGION" \
  --query AutoDeploy --output text 2>/dev/null || echo unknown)"
if [[ "$AUTO" == "True" ]]; then
  ok "the API's \$default stage auto-deploys: POST /contact is live"
elif [[ "$AUTO" == "False" ]]; then
  aws apigatewayv2 create-deployment --api-id "$API_ID" --stage-name '$default' --region "$REGION" \
    --description "POST /contact (atl-contact-form)" >/dev/null
  ok "deployed the \$default stage: POST /contact is live"
else
  ok "could not read the \$default stage; see README.md step 4 to check it by hand"
fi

ORIGINS="$(aws apigatewayv2 get-api --api-id "$API_ID" --region "$REGION" \
  --query 'CorsConfiguration.AllowOrigins' --output text 2>/dev/null || true)"
if [[ "$ORIGINS" == *"https://atlwingspot.com"* || "$ORIGINS" == "*" ]]; then
  ok "CORS allows https://atlwingspot.com"
else
  ok "CHECK CORS: the API allows '${ORIGINS:-nothing}', which must include https://atlwingspot.com"
fi

say "Done"
ok "endpoint: https://${API_ID}.execute-api.${REGION}.amazonaws.com/contact"
ok "next: test it (README.md step 5), then redeploy the admin portal (step 6)"
