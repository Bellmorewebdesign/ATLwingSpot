# Contact form backend

The contact form on `/contact/` posts to `POST /contact` on the same HTTP API
as the franchising form (`jva4k2azf7`). A new Lambda, `atl-contact-form`,
validates the submission, rate limits it in its own DynamoDB table and emails
it through SES to **contactus@atlwingspot.com only**.

```
browser  ──POST JSON──▶  API Gateway HTTP API (jva4k2azf7)
                         route POST /contact   (new)
                              │
                              ▼
                         Lambda atl-contact-form   (new)
                              ├──▶ DynamoDB  atl-contact-form-ratelimit   (new)
                              └──▶ SES  → contactus@atlwingspot.com (fixed in code)
```

The franchising form (`POST /franchise`, Lambda `atl-franchise-form`, table
`atl-franchise-form-ratelimit`) is not touched by anything here.

| File | What it is |
| --- | --- |
| `lambda_function.py` | The whole handler. This is the file to deploy. |
| `tests/test_lambda_function.py` | 47 tests. No AWS, no network. |
| `tests/fakes.py` | DynamoDB and SES doubles (same as the franchise form's). |

## What it does

- **Fields:** `topic` (required; one of General, Catering, Franchise, A
  location), `name` (required), `email` (required), `phone` (optional),
  `location` (optional, which shop). **No Message field.** A `message` sent by
  an older cached page is ignored.
- **Recipient:** `contactus@atlwingspot.com`, a constant in the code, sent as
  the single To address with no CC or BCC. Nothing in the request or the
  environment can change it. Reply-To is the visitor's email, so hitting Reply
  answers them.
- **Subject:** `New ATL Wing Spot Contact Form: <topic>`.
- **Spam and abuse:** a hidden honeypot field (`contactReason2`); per IP one
  message a minute, 3 an hour, 10 a day; per email address 3 a day; 50 a day
  across everyone. No CAPTCHA.
- **Fails closed:** if `SES_FROM` or `RATE_LIMIT_SECRET` is missing, or
  DynamoDB is unreachable, it refuses with 503 and sends nothing.
- **Privacy:** nothing about the person is logged.

Example email:

```
Subject: New ATL Wing Spot Contact Form: Catering

A new contact form submission has come in.

Topic: Catering
Name: Test Person
Email: test@example.com
Phone: 516 555 0142
Location: Brooklyn, Brooklyn, NY

Reply to this email to answer them directly.
```

## Responses

| Status | When |
| --- | --- |
| 200 | Sent (also returned for a tripped honeypot, which sends nothing) |
| 400 | Bad JSON or a missing/invalid field; carries a `fields` map the form shows inline |
| 405 | Not a POST |
| 413 | Body over `MAX_BODY_BYTES` |
| 429 | A rate limit was hit; carries `Retry-After` |
| 502 | SES refused or failed |
| 503 | Misconfigured, or the rate-limit table is unavailable |

---

## Deploying (AWS, us-east-1)

These commands have not been run against the real account. Run them one at a
time and read each result. Every name below is new, so nothing that exists
today is changed except adding one route to the API.

```bash
REGION=us-east-1
API_ID=jva4k2azf7
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
```

### 1. Find the SES sender the franchise form already uses

Reuse it: it is already verified in SES.

```bash
aws lambda get-function-configuration --function-name atl-franchise-form \
  --region $REGION --query 'Environment.Variables.SES_FROM' --output text
```

Call the result `SES_FROM` below.

### 2. DynamoDB table for this form's rate limits

```bash
aws dynamodb create-table --table-name atl-contact-form-ratelimit \
  --attribute-definitions AttributeName=pk,AttributeType=S \
  --key-schema AttributeName=pk,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST --region $REGION
aws dynamodb wait table-exists --table-name atl-contact-form-ratelimit --region $REGION
aws dynamodb update-time-to-live --table-name atl-contact-form-ratelimit --region $REGION \
  --time-to-live-specification Enabled=true,AttributeName=expires_at
```

### 3. IAM role for the Lambda

```bash
aws iam create-role --role-name atl-contact-form-role \
  --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'

aws iam attach-role-policy --role-name atl-contact-form-role \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole

aws iam put-role-policy --role-name atl-contact-form-role --policy-name atl-contact-form \
  --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[
    {\"Effect\":\"Allow\",\"Action\":[\"dynamodb:PutItem\",\"dynamodb:UpdateItem\",\"dynamodb:ConditionCheckItem\"],
     \"Resource\":\"arn:aws:dynamodb:${REGION}:${ACCOUNT_ID}:table/atl-contact-form-ratelimit\"},
    {\"Effect\":\"Allow\",\"Action\":[\"ses:SendEmail\"],\"Resource\":\"*\"}]}"
```

Wait about ten seconds after creating the role before step 4; IAM takes a
moment to propagate and `create-function` fails with "cannot be assumed"
otherwise (just run it again if so).

### 4. The Lambda

Generate a random secret for the rate-limit hashing (keep it out of chat and
out of files; it is not needed anywhere else):

```bash
RL_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
```

From this directory (`aws/contact-form`):

```bash
zip -j function.zip lambda_function.py
aws lambda create-function --function-name atl-contact-form --region $REGION \
  --runtime python3.12 --handler lambda_function.lambda_handler \
  --role arn:aws:iam::${ACCOUNT_ID}:role/atl-contact-form-role \
  --timeout 15 --memory-size 128 \
  --zip-file fileb://function.zip \
  --environment "Variables={SES_FROM=<SES_FROM from step 1>,SES_FROM_NAME=ATL Wing Spot,RATE_LIMIT_TABLE=atl-contact-form-ratelimit,RATE_LIMIT_SECRET=${RL_SECRET}}"
aws lambda wait function-active-v2 --function-name atl-contact-form --region $REGION
```

### 5. The API route

```bash
INTEGRATION_ID=$(aws apigatewayv2 create-integration --api-id $API_ID --region $REGION \
  --integration-type AWS_PROXY --payload-format-version 2.0 \
  --integration-uri arn:aws:lambda:${REGION}:${ACCOUNT_ID}:function:atl-contact-form \
  --query IntegrationId --output text)

aws apigatewayv2 create-route --api-id $API_ID --region $REGION \
  --route-key 'POST /contact' --target integrations/$INTEGRATION_ID

aws lambda add-permission --function-name atl-contact-form --region $REGION \
  --statement-id apigw-contact --action lambda:InvokeFunction \
  --principal apigateway.amazonaws.com \
  --source-arn "arn:aws:execute-api:${REGION}:${ACCOUNT_ID}:${API_ID}/*/*/contact"
```

Check whether the `$default` stage deploys automatically:

```bash
aws apigatewayv2 get-stage --api-id $API_ID --stage-name '$default' --region $REGION \
  --query AutoDeploy
```

If that prints `false`, publish the new route:

```bash
aws apigatewayv2 create-deployment --api-id $API_ID --stage-name '$default' --region $REGION
```

CORS is set once for the whole API, so `/contact` inherits what `/franchise`
already allows. It must include the site's origin:

```bash
aws apigatewayv2 get-api --api-id $API_ID --region $REGION --query CorsConfiguration
```

`AllowOrigins` must contain `https://atlwingspot.com` (it did when checked on
7 Dec 2026), plus `https://www.atlwingspot.com` if the site is also served on
`www`.

### 6. Test it

This sends one real email to contactus@atlwingspot.com. Put your own email in
it so you can test the Reply button:

```bash
curl -i -X POST https://jva4k2azf7.execute-api.us-east-1.amazonaws.com/contact \
  -H 'content-type: application/json' -H 'origin: https://atlwingspot.com' \
  -d '{"topic":"General","name":"Deploy Test","email":"you@example.com","phone":"","location":"","contactReason2":""}'
```

| You get | It means |
| --- | --- |
| `200` `{"ok": true}` and an email arrives | Working. Tell Claude, and the frontend can be merged. |
| `200` but no email | Check SES (below) and the Lambda's CloudWatch logs for `ses_failed`. |
| `404 Not Found` | The route is not deployed yet: step 5, including `create-deployment`. |
| `500 Internal Server Error` | The API cannot invoke the Lambda: the `add-permission` in step 5. |
| `503` | `SES_FROM` or `RATE_LIMIT_SECRET` is missing, or the table/role is wrong: check CloudWatch logs. |
| `502` | SES refused the send. See below. |
| No `access-control-allow-origin` header in the reply | CORS (step 5): the browser will block it even if curl works. |

Logs: CloudWatch → Log groups → `/aws/lambda/atl-contact-form`.

### SES checks

- **Sandbox:** if the account is still in the SES sandbox, mail only goes to
  verified addresses, so `contactus@atlwingspot.com` must be verified (SES →
  Verified identities), or request production access.
- The `SES_FROM` identity (or its domain) must be verified in `us-east-1`.
- Make sure `contactus@atlwingspot.com` is not on the SES suppression list.

### Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| `SES_FROM` | none | **Required.** Verified sender; reuse the franchise form's. |
| `RATE_LIMIT_SECRET` | none | **Required.** 64 random hex characters; generated in step 4. |
| `SES_FROM_NAME` | `ATL Wing Spot` | Display name on From. |
| `RATE_LIMIT_TABLE` | `atl-contact-form-ratelimit` | |
| `MIN_INTERVAL_SECONDS` | `60` | Gap between messages from one IP. |
| `PER_IP_HOURLY_LIMIT` | `3` | |
| `PER_IP_DAILY_LIMIT` | `10` | |
| `PER_EMAIL_DAILY_LIMIT` | `3` | |
| `GLOBAL_DAILY_LIMIT` | `50` | Across everyone, per UTC day. |
| `MAX_BODY_BYTES` | `8192` | |

There is no recipient variable: the recipient is fixed in the code.

### Updating the code later

```bash
zip -j function.zip lambda_function.py
aws lambda update-function-code --function-name atl-contact-form --region us-east-1 \
  --zip-file fileb://function.zip
```

## Tests

```bash
pip install boto3 pytest
cd aws/contact-form && python3 -m pytest -q
```
