# Contact Us form backend and archive

The Contact Us form on `/contact/` posts to `POST /contact` on the same HTTP
API as the franchising form (`jva4k2azf7`). Everything for it is one
CloudFormation stack, **`atl-contact-form`**, defined in `template.yaml` and
deployed by `deploy.sh`.

```
browser ──POST JSON──▶ API Gateway HTTP API jva4k2azf7        (EXISTING: one route added)
                       route POST /contact                     (new)
                              │
                              ▼
                       Lambda atl-contact-form                 (new)
                         ├─▶ DynamoDB atl-contact-form-ratelimit   (new, expiring counters only)
                         ├─▶ SES ─▶ To:  contactus@atlwingspot.com (fixed in code)
                         │          Bcc: CONTACT_TEST_RECIPIENT    (optional, for testing)
                         └─▶ SQS atl-contact-submissions        (new, after the email is sent)
                                     │      └─ DLQ atl-contact-submissions-dlq (new)
                                     ▼
                       Lambda atl-contact-archive               (new)
                                     │
                                     ▼
                       DynamoDB atl-contact-submissions         (new, PERMANENT)
                                     │
                                     ▼
                       Admin Portal, Contact Submissions tab    (EXISTING dashboard, updated)
```

It is the franchise archive's design (aws/franchise-dashboard), with its own
queue, worker and table, so contact and franchise submissions never mix.

**Not touched by anything here:** the franchising form (`POST /franchise`,
Lambda `atl-franchise-form`, its recipient, its Cloudflare check, its tables),
the franchise archive stack, and every franchise record.

| File | What it is |
| --- | --- |
| `src/form/lambda_function.py` | The form handler (Lambda `atl-contact-form`). |
| `src/worker/worker.py` | The archive worker (Lambda `atl-contact-archive`). |
| `template.yaml` | The whole stack. |
| `deploy.sh` | Checks, then deploys the stack. The only command you run. |
| `tests/` | 86 tests for both Lambdas. No AWS, no network. |

## What it does

- **Fields:** `topic` (required; one of General, Catering, Franchise, A
  location), `name` (required), `email` (required), `phone` (optional),
  `location` (optional, which shop). **No Message field.** A `message` sent by
  an older cached page is ignored and never stored.
- **Recipients:** To `contactus@atlwingspot.com`, a constant in the code that
  nothing in the request or the environment can change or remove. One
  optional BCC from the `CONTACT_TEST_RECIPIENT` environment variable (set it
  to `bellmorewebdesign@gmail.com` while testing). Empty or absent means
  contactus@ only. It is never read from the request, holds at most one
  address, and an invalid value is ignored (and logged), never sent to. It is
  one email either way, so the Gmail copy is identical to contactus@'s.
- **Reply-To** is the visitor's email, so hitting Reply answers them.
- **Subject:** `New ATL Wing Spot Contact Form: <topic>`.
- **Storage:** after the email is sent, a copy goes on the queue and the
  worker writes it to `atl-contact-submissions`, permanently: no expiry,
  deletion protection on, kept if the stack is ever deleted, point-in-time
  recovery (35 days) and daily backups kept 90 days. Spam caught by the
  honeypot, invalid or rate-limited submissions, and sends SES refused are
  never stored (the archive only ever holds what reached the inbox).
- **The archive cannot break the form.** If the queue is down, the visitor
  still gets "sent" (the email went), and an alarm fires.
- **Spam and abuse:** hidden honeypot field (`contactReason2`); per IP one
  message a minute, 3 an hour, 10 a day; per email address 3 a day; 50 a day
  across everyone. No CAPTCHA.
- **Fails closed:** if `SES_FROM` or `RATE_LIMIT_SECRET` is missing, or
  DynamoDB is unreachable, it refuses with 503 and sends nothing.
- **Privacy:** nothing about the person is logged by either Lambda.
- **Least privilege:** the form Lambda can only add to the queue; it cannot
  read the submissions table. The worker can only add rows. The admin portal
  can read rows and change notes and the archive flag, nothing else, and
  only after sign-in.

A stored row:

| Attribute | Example |
| --- | --- |
| `submissionId` | `5b0e…` (random UUID) |
| `createdAt` | `2026-12-10T15:04:05Z` |
| `topic`, `name`, `email` | as submitted |
| `phone`, `location` | only if given |
| `entity` | `CONTACT` (lists newest first) |
| `notes`, `archivedAt`, `updatedAt`, `updatedBy` | set later in the portal |

### Responses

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

## Deploying

Nothing here has been run against the real account yet. Do it in **AWS
CloudShell** in **us-east-1** (it has the AWS CLI, SAM CLI, python3 and git),
signed in to the account that runs `atl-franchise-form`.

### What gets created, and what changes

| | Resource | |
| --- | --- | --- |
| **New** | Lambda `atl-contact-form` | the form handler |
| **New** | Lambda `atl-contact-archive` | the archive worker |
| **New** | DynamoDB `atl-contact-form-ratelimit` | rate-limit counters (expire on their own) |
| **New** | DynamoDB `atl-contact-submissions` | **the permanent contact archive** |
| **New** | SQS `atl-contact-submissions` and `atl-contact-submissions-dlq` | |
| **New** | 2 IAM roles (one per Lambda), 1 for AWS Backup | created by the stack |
| **New** | 5 CloudWatch alarms, 1 metric filter, 2 log groups (90 days) | |
| **New** | Backup plan `atl-contact-daily` | daily, kept 90 days |
| **Updated** | API `jva4k2azf7` | **adds** route `POST /contact` and its integration; `POST /franchise` is not touched |
| **Reused** | SNS topic `atl-franchise-submissions-alerts` | the contact alarms email the same people; no new confirmation |
| **Reused** | Backup vault `atl-franchise-vault` | the new plan stores its backups there |
| **Reused** | The SES sender of `atl-franchise-form` | read automatically |
| **Updated** (step 6) | Stack `atl-franchise-dashboard` | portal code, 3 new routes, 1 env var, read access to the new table |
| **Unchanged** | `atl-franchise-form`, `atl-franchise-archive` stack, `atl-franchise-submissions`, Cognito users | |

### 1. Get the code into CloudShell

If CloudShell already has the repo (from deploying the dashboard):

```bash
cd ~/ATLwingSpot
git fetch origin claude/contact-form-live
git checkout claude/contact-form-live
git pull
```

Otherwise `git clone` it first, or upload the `atl-admin-portal-deploy.zip`
bundle (CloudShell: **Actions → Upload file**), `unzip` it, and use the
`ATLwingSpot` folder it creates.

### 2. SES: make sure both addresses can receive

Check whether the account is still in the SES sandbox:

```bash
aws sesv2 get-account --region us-east-1 --query ProductionAccessEnabled
```

- `true`: nothing to do.
- `false` (sandbox): SES only delivers to verified addresses. Both
  `contactus@atlwingspot.com` and `bellmorewebdesign@gmail.com` must be
  verified identities. If the domain `atlwingspot.com` is verified, contactus@
  is covered. To verify the Gmail address:
  ```bash
  aws sesv2 create-email-identity --email-identity bellmorewebdesign@gmail.com --region us-east-1
  ```
  then click the link AWS emails to it. In the sandbox, one unverified
  recipient makes the whole send fail (502), so contactus@ would not get it
  either.

Also check neither address is on the account suppression list
(SES → Suppression list).

### 3. Deploy the contact stack

```bash
cd ~/ATLwingSpot/aws/contact-form
TEST_RECIPIENT=bellmorewebdesign@gmail.com ./deploy.sh
```

It checks first, and stops before changing anything if:

- it cannot read the SES sender from `atl-franchise-form`, or the API, alert
  topic or backup vault is missing;
- anything it is about to create already exists outside the stack (see
  *Leftovers from manual steps* below).

Then it generates the rate-limit secret (never printed or saved anywhere but
the Lambda), runs `sam deploy` (about 2-3 minutes) and makes sure the new
route is published. Expected ending:

```
==> Publishing the route
    the API's $default stage auto-deploys: POST /contact is live
    CORS allows https://atlwingspot.com
==> Done
    endpoint: https://jva4k2azf7.execute-api.us-east-1.amazonaws.com/contact
```

If it says **CHECK CORS**, the API's CORS settings must list
`https://atlwingspot.com` (it did when checked on 7 Dec 2026). Add it in the
console: API Gateway → `jva4k2azf7` → CORS.

### 4. If the route is not reachable

`deploy.sh` handles this, but to check by hand:

```bash
aws apigatewayv2 get-routes --api-id jva4k2azf7 --region us-east-1 --query 'Items[].RouteKey'
aws apigatewayv2 get-stage --api-id jva4k2azf7 --stage-name '$default' --region us-east-1 --query AutoDeploy
```

`POST /contact` must be listed. If `AutoDeploy` is `false`:

```bash
aws apigatewayv2 create-deployment --api-id jva4k2azf7 --stage-name '$default' --region us-east-1
```

### 5. Test it

This sends one real email to contactus@atlwingspot.com (and a BCC to the
Gmail address). Put your own email in it so you can test the Reply button:

```bash
curl -i -X POST https://jva4k2azf7.execute-api.us-east-1.amazonaws.com/contact \
  -H 'content-type: application/json' -H 'origin: https://atlwingspot.com' \
  -d '{"topic":"General","name":"Deploy Test","email":"you@example.com","phone":"","location":"Brooklyn, Brooklyn, NY","contactReason2":""}'
```

Then check:

1. `200` and `{"ok": true}`, with an `access-control-allow-origin:
   https://atlwingspot.com` header.
2. The email arrives at contactus@atlwingspot.com **and** at
   bellmorewebdesign@gmail.com (check Gmail's spam folder the first time).
   Reply goes to `you@example.com`.
3. The row is stored (give it a few seconds):
   ```bash
   aws dynamodb scan --table-name atl-contact-submissions --region us-east-1 --max-items 5
   ```
4. Sending the same curl again straight away gives `429` (the one-a-minute
   limit): the rate limiting works.

| You get | It means |
| --- | --- |
| `200`, email arrives, row stored | Working. |
| `200`, no email | Check SES (step 2) and the logs for `ses_failed`. |
| `200`, email, no row after a minute | Logs of `atl-contact-archive`; the DLQ; an `archive_enqueue_failed` line in the form's logs. An alarm email also says which. |
| `404 Not Found` | The route is not published: step 4. |
| `500 Internal Server Error` | The API cannot invoke the Lambda. Run `./deploy.sh` again; check the stack's events in CloudFormation. |
| `502` | SES refused the send: step 2. |
| `503` | Misconfiguration: logs of `atl-contact-form`. |
| No `access-control-allow-origin` header | CORS (step 3): the browser will block it even though curl works. |

Logs: CloudWatch → Log groups → `/aws/lambda/atl-contact-form` and
`/aws/lambda/atl-contact-archive`.

### 6. Update the admin portal

The Contact Submissions tab ships with the dashboard. From the same branch:

```bash
cd ~/ATLwingSpot/aws/franchise-dashboard/dashboard
./deploy.sh
```

This is the usual dashboard deploy (it keeps your domain, MFA and firewall
settings). It updates the API code and the private portal files, adds three
routes behind the same login (`GET /api/contacts`, `GET /api/contacts/{id}`,
`PATCH /api/contacts/{id}`), sets `CONTACT_TABLE`, and gives the API read and
annotate access to `atl-contact-submissions`. It does not touch the Cognito
user pool, the admin login, the sign-in log, the audit history or any
franchise record. About 2-5 minutes.

Then sign in as usual. You should see **Franchise Submissions** (exactly as
before) and **Contact Submissions** with the test row from step 5.

Deploy the dashboard **from this branch** until it is merged: running the
dashboard's `deploy.sh` from `main` before the merge would take the Contact
tab away again (no data is lost; deploy from this branch again to bring it
back).

### 7. Put the form live on the website

Only now: merging this branch to `main` publishes the website change (the
Contact Us form without the Message box, posting to `/contact`). Then submit
the real form once on atlwingspot.com/contact/ and check the email, the Gmail
copy and the portal row.

### 8. Later: stop the Gmail copy

When contactus@ is confirmed working:

```bash
cd ~/ATLwingSpot/aws/contact-form
TEST_RECIPIENT= ./deploy.sh
```

(`TEST_RECIPIENT=` with nothing after it.) The output says `testing BCC: (none)`.
Do it this way rather than editing the Lambda's environment in the console:
the next deploy would put the console edit back.

---

## Leftovers from manual steps

An earlier version of this guide created things by hand (a Lambda
`atl-contact-form`, a table `atl-contact-form-ratelimit`, a role
`atl-contact-form-role`, and the `POST /contact` route). If any of those were
made, `deploy.sh` stops and lists them, because the stack cannot take over
resources it did not create. None of them hold anything worth keeping (the
form was never live, and the rate-limit table only holds counters that
expire). Remove the ones it lists, then run `deploy.sh` again:

```bash
REGION=us-east-1; API_ID=jva4k2azf7
# the route (and its integration)
ROUTE_ID=$(aws apigatewayv2 get-routes --api-id $API_ID --region $REGION \
  --query "Items[?RouteKey=='POST /contact'].RouteId" --output text)
INTEG=$(aws apigatewayv2 get-route --api-id $API_ID --route-id $ROUTE_ID --region $REGION \
  --query Target --output text | sed 's#integrations/##')
aws apigatewayv2 delete-route --api-id $API_ID --route-id $ROUTE_ID --region $REGION
aws apigatewayv2 delete-integration --api-id $API_ID --integration-id $INTEG --region $REGION
# the Lambda, its log group and the old table
aws lambda delete-function --function-name atl-contact-form --region $REGION
aws logs delete-log-group --log-group-name /aws/lambda/atl-contact-form --region $REGION
aws dynamodb delete-table --table-name atl-contact-form-ratelimit --region $REGION
```

Only run the lines for what `deploy.sh` listed. Every name above contains
`contact`; nothing of the franchise form's is touched. The old role
`atl-contact-form-role` does not block the deploy and can be deleted in IAM
afterwards.

## Updating later

Any code or setting change: run `./deploy.sh` again from this directory. It
keeps the rate-limit secret and the BCC setting unless you pass
`TEST_RECIPIENT`.

## Removing it

Deleting the stack (`aws cloudformation delete-stack --stack-name
atl-contact-form`) removes the form, worker, queues, alarms and route, but
**keeps** `atl-contact-submissions` and its backups (deletion protection and a
Retain policy). The website form would then fail, so take the frontend down
first.

## Alarms

All go to the existing `atl-franchise-submissions-alerts` topic:

| Alarm | Means |
| --- | --- |
| `atl-contact-submissions-dlq-not-empty` | A submission failed to archive five times. The email was sent. Redrive it: SQS → `atl-contact-submissions-dlq` → Start DLQ redrive. |
| `atl-contact-submissions-queue-backed-up` | A submission has waited 15+ minutes to be archived. |
| `atl-contact-archive-worker-errors` | The worker crashed. |
| `atl-contact-form-errors` | The form Lambda crashed. |
| `atl-contact-archive-enqueue-failed` | An email went out but its copy never reached the queue; it is only in the inbox. |

## Cost

At contact-form volume, about **$0.50 a month**, nearly all of it the five
CloudWatch alarms ($0.10 each). Lambda, SQS, DynamoDB on demand, point-in-time
recovery and backups of a table this small are fractions of a cent, and SES
is $0.10 per 1,000 emails. No new SNS topic, vault, user pool or firewall.

## Environment variables (set by the stack)

| Variable | Value | Meaning |
| --- | --- | --- |
| `SES_FROM` | from `atl-franchise-form` | Verified sender. |
| `SES_FROM_NAME` | `ATL Wing Spot` | Display name on From. |
| `RATE_LIMIT_TABLE` | `atl-contact-form-ratelimit` | |
| `RATE_LIMIT_SECRET` | generated | 64 random hex characters. |
| `CONTACT_TEST_RECIPIENT` | `bellmorewebdesign@gmail.com`, or unset | Optional BCC. |
| `SUBMISSIONS_QUEUE_URL` | the new queue | Unset means no archive copy. |

Limits keep the defaults in the code (`MIN_INTERVAL_SECONDS` 60,
`PER_IP_HOURLY_LIMIT` 3, `PER_IP_DAILY_LIMIT` 10, `PER_EMAIL_DAILY_LIMIT` 3,
`GLOBAL_DAILY_LIMIT` 50, `MAX_BODY_BYTES` 8192). There is no variable for the
To address: it is fixed in the code.

## Tests

```bash
pip install boto3 pytest
cd aws/contact-form && python3 -m pytest -q tests
```
