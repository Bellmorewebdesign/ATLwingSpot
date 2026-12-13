"""
Tests for the franchising form handler.

Run from this directory:  python -m pytest -q
Requires boto3 (for botocore's exception types) and pytest. No AWS access and
no network: both clients are replaced with the fakes in fakes.py.
"""

import importlib
import json
import os
import re
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from botocore.exceptions import ClientError, EndpointConnectionError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from fakes import FakeDynamoDB, FakeSES, FakeSQS  # noqa: E402

ENV = {
    # Stand-ins. The real sender and recipient live only in the Lambda's
    # environment; putting the recipient inbox in a public repo would just be
    # handing it to scrapers.
    "SES_FROM": "forms@example.com",
    "FRANCHISE_RECIPIENT": "franchise-inbox@example.com",
    "RATE_LIMIT_SECRET": "test-secret-not-a-real-one",
    "RATE_LIMIT_TABLE": "test-table",
    "MIN_INTERVAL_SECONDS": "60",
    "PER_IP_HOURLY_LIMIT": "3",
    "PER_IP_DAILY_LIMIT": "10",
    "GLOBAL_DAILY_LIMIT": "50",
    "AWS_REGION": "us-east-1",
    # Off unless a test turns it on.
    "FRANCHISE_TEST_RECIPIENT": "",
    "SUBMISSIONS_QUEUE_URL": "",
}
TEST_BCC = "bcc-tester@example.com"


@pytest.fixture
def mod(monkeypatch):
    """A freshly imported handler, so env changes are picked up."""
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    import lambda_function
    importlib.reload(lambda_function)
    lambda_function._ddb = FakeDynamoDB()
    lambda_function._ses = FakeSES()
    lambda_function._sqs = FakeSQS()
    return lambda_function


def event(body=None, ip="203.0.113.10", method="POST", raw=None):
    if raw is None:
        raw = json.dumps(body if body is not None else {})
    http = {"method": method}
    if ip is not None:
        http["sourceIp"] = ip
    return {"requestContext": {"http": http}, "body": raw}


GOOD = {
    "firstName": "Dana",
    "lastName": "Okafor",
    "email": "dana@example.com",
    "phone": "516-555-0142",
    "territory": "New Jersey",
    "message": "Interested in two units.",
}


def body_of(resp):
    return json.loads(resp["body"])


# ---------------------------------------------------------------- happy path

def test_valid_submission_sends_one_email(mod):
    resp = mod.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 200
    assert body_of(resp) == {"ok": True}
    assert len(mod._ses.sent) == 1


def test_email_contents_match_the_specified_format(mod):
    mod.lambda_handler(event(GOOD), None)
    sent = mod._ses.sent[0]
    assert sent["Source"] == "ATL Wing Spot <forms@example.com>"
    assert sent["Destination"]["ToAddresses"] == ["franchise-inbox@example.com"]
    assert sent["ReplyToAddresses"] == ["dana@example.com"]
    assert sent["Message"]["Subject"]["Data"] == "New ATL Wing Spot Franchising Inquiry"
    assert sent["Message"]["Body"]["Text"]["Data"] == (
        "A new franchising form submission has come in.\n"
        "\n"
        "Name: Dana Okafor\n"
        "Email: dana@example.com\n"
        "Phone: 516-555-0142\n"
        "State / territory: New Jersey\n"
        "\n"
        "Message:\n"
        "Interested in two units.\n"
    )


def test_recipient_cannot_be_overridden_from_the_body(mod):
    hostile = dict(GOOD, FRANCHISE_RECIPIENT="attacker@example.net",
                   to="attacker@example.net", recipient="attacker@example.net")
    mod.lambda_handler(event(hostile), None)
    assert mod._ses.sent[0]["Destination"]["ToAddresses"] == ["franchise-inbox@example.com"]


def test_message_is_optional(mod):
    no_message = {k: v for k, v in GOOD.items() if k != "message"}
    assert mod.lambda_handler(event(no_message), None)["statusCode"] == 200


# ---------------------------------------------------------------- validation

@pytest.mark.parametrize("missing", ["firstName", "lastName", "email", "phone", "territory"])
def test_missing_required_field_is_rejected_without_sending(mod, missing):
    payload = {k: v for k, v in GOOD.items() if k != missing}
    resp = mod.lambda_handler(event(payload), None)
    assert resp["statusCode"] == 400
    assert missing in body_of(resp)["fields"]
    assert mod._ses.sent == []
    assert mod._ddb.calls == 0          # not even a quota write


@pytest.mark.parametrize("bad", ["nope", "a@b", "two@@at.com", "sp ace@example.com",
                                 "with\nnewline@example.com", "@example.com"])
def test_invalid_emails_are_rejected(mod, bad):
    resp = mod.lambda_handler(event(dict(GOOD, email=bad)), None)
    assert resp["statusCode"] == 400
    assert "email" in body_of(resp)["fields"]
    assert mod._ses.sent == []


def test_header_injection_through_reply_to_is_rejected(mod):
    evil = "ok@example.com\nBcc: everyone@example.net"
    resp = mod.lambda_handler(event(dict(GOOD, email=evil)), None)
    assert resp["statusCode"] == 400
    assert mod._ses.sent == []


def test_non_string_fields_are_rejected_not_coerced(mod):
    resp = mod.lambda_handler(event(dict(GOOD, firstName=["Dana"], phone=5165550142)), None)
    assert resp["statusCode"] == 400
    fields = body_of(resp)["fields"]
    assert "firstName" in fields and "phone" in fields
    assert mod._ses.sent == []


def test_overlong_field_is_rejected(mod):
    resp = mod.lambda_handler(event(dict(GOOD, firstName="x" * 101)), None)
    assert resp["statusCode"] == 400
    assert "firstName" in body_of(resp)["fields"]
    assert mod._ses.sent == []


def test_oversized_request_is_rejected_before_parsing(mod):
    resp = mod.lambda_handler(event(raw="x" * (mod.MAX_BODY_BYTES + 1)), None)
    assert resp["statusCode"] == 413
    assert mod._ses.sent == []
    assert mod._ddb.calls == 0


def test_malformed_json_is_rejected(mod):
    resp = mod.lambda_handler(event(raw="{not json"), None)
    assert resp["statusCode"] == 400
    assert body_of(resp)["error"] == "invalid_json"
    assert mod._ses.sent == []


def test_json_that_is_not_an_object_is_rejected(mod):
    resp = mod.lambda_handler(event(raw='["a", "b"]'), None)
    assert resp["statusCode"] == 400
    assert mod._ses.sent == []


def test_non_post_is_rejected(mod):
    assert mod.lambda_handler(event(GOOD, method="GET"), None)["statusCode"] == 405
    assert mod._ses.sent == []


# ----------------------------------------------------------------- honeypot

def test_filled_honeypot_looks_accepted_but_sends_nothing(mod):
    payload = dict(GOOD)
    payload[mod.HONEYPOT_FIELD] = "http://spam.example"
    resp = mod.lambda_handler(event(payload), None)
    assert resp["statusCode"] == 200          # no feedback for the bot
    assert body_of(resp) == {"ok": True}
    assert mod._ses.sent == []
    assert mod._ddb.calls == 0                # and it costs no quota


def test_empty_honeypot_is_fine(mod):
    payload = dict(GOOD)
    payload[mod.HONEYPOT_FIELD] = "   "
    assert mod.lambda_handler(event(payload), None)["statusCode"] == 200
    assert len(mod._ses.sent) == 1


# -------------------------------------------------------------- rate limits

def test_second_submission_within_the_interval_is_refused(mod):
    assert mod.lambda_handler(event(GOOD), None)["statusCode"] == 200
    resp = mod.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 429
    assert body_of(resp)["error"] == "rate_limited"
    assert int(resp["headers"]["retry-after"]) > 0
    assert len(mod._ses.sent) == 1


def test_retry_after_counts_down_as_the_interval_elapses(mod):
    mod.acquire_quota("hash", now=1_000_000)
    with pytest.raises(mod.RateLimited) as caught:
        mod.acquire_quota("hash", now=1_000_040)
    assert caught.value.scope == "interval"
    assert caught.value.retry_after == 20       # 60 - 40


def test_interval_allows_the_next_one_once_it_has_passed(mod):
    mod.acquire_quota("hash", now=1_000_000)
    mod.acquire_quota("hash", now=1_000_060)    # exactly at the boundary
    assert mod._ddb.calls == 2


def test_hourly_cap_blocks_the_fourth_in_the_same_hour(mod):
    base = 1_000_000 - (1_000_000 % 3600)       # top of an hour
    for i in range(3):
        mod.acquire_quota("hash", now=base + i * 70)
    with pytest.raises(mod.RateLimited) as caught:
        mod.acquire_quota("hash", now=base + 300)
    assert caught.value.scope == "hourly"


def test_hourly_window_resets_at_the_boundary(mod):
    base = 1_000_000 - (1_000_000 % 3600)
    for i in range(3):
        mod.acquire_quota("hash", now=base + i * 70)
    # First second of the next hour: a new key, so a fresh allowance. This is
    # the documented fixed-window edge, asserted so it cannot change silently.
    mod.acquire_quota("hash", now=base + 3600)


def test_daily_cap_blocks_once_reached(mod, monkeypatch):
    monkeypatch.setattr(mod, "PER_IP_HOURLY_LIMIT", 100)
    start = 1_700_000_000 - (1_700_000_000 % 86400)
    for i in range(mod.PER_IP_DAILY_LIMIT):
        mod.acquire_quota("hash", now=start + i * 100)
    with pytest.raises(mod.RateLimited) as caught:
        mod.acquire_quota("hash", now=start + 5000)
    assert caught.value.scope == "daily"


def test_global_cap_blocks_every_ip(mod, monkeypatch):
    monkeypatch.setattr(mod, "GLOBAL_DAILY_LIMIT", 3)
    start = 1_700_000_000 - (1_700_000_000 % 86400)
    for i in range(3):
        mod.acquire_quota(f"hash{i}", now=start + i * 10)
    with pytest.raises(mod.RateLimited) as caught:
        mod.acquire_quota("a-completely-different-ip", now=start + 100)
    assert caught.value.scope == "global"


def test_daily_counters_reset_on_the_next_utc_day(mod, monkeypatch):
    monkeypatch.setattr(mod, "GLOBAL_DAILY_LIMIT", 2)
    start = 1_700_000_000 - (1_700_000_000 % 86400)
    mod.acquire_quota("a", now=start)
    mod.acquire_quota("b", now=start + 10)
    with pytest.raises(mod.RateLimited):
        mod.acquire_quota("c", now=start + 20)
    mod.acquire_quota("c", now=start + 86400)   # next UTC day, new key


# ------------------------------------------------------------ missing source IP

def test_missing_source_ip_is_still_rate_limited(mod):
    first = mod.lambda_handler(event(GOOD, ip=None), None)
    second = mod.lambda_handler(event(GOOD, ip=None), None)
    assert first["statusCode"] == 200
    assert second["statusCode"] == 429
    assert len(mod._ses.sent) == 1


def test_missing_source_ip_shares_one_bucket_not_a_free_one(mod):
    mod.lambda_handler(event(GOOD, ip=None), None)
    blank = mod.lambda_handler(event(GOOD, ip="   "), None)
    assert blank["statusCode"] == 429


def test_spoofed_ip_in_body_or_headers_is_ignored(mod):
    mod.lambda_handler(event(GOOD), None)
    spoofed = event(dict(GOOD, sourceIp="198.51.100.9", ip="198.51.100.9"))
    spoofed["headers"] = {"x-forwarded-for": "198.51.100.9"}
    assert mod.lambda_handler(spoofed, None)["statusCode"] == 429


# --------------------------------------------------------------- concurrency

def test_concurrent_requests_cannot_exceed_the_hourly_cap(mod, monkeypatch):
    """Twenty threads race for three places. Exactly three may win."""
    monkeypatch.setattr(mod, "MIN_INTERVAL_SECONDS", 0)
    base = 1_000_000 - (1_000_000 % 3600)
    wins, losses = [], []
    barrier = threading.Barrier(20)

    def attempt(_):
        barrier.wait()
        try:
            mod.acquire_quota("same-ip", now=base + 1)
            wins.append(1)
        except mod.RateLimited as exc:
            losses.append(exc.scope)

    with ThreadPoolExecutor(max_workers=20) as pool:
        list(pool.map(attempt, range(20)))

    assert len(wins) == 3
    assert len(losses) == 17
    assert mod._ddb.items[f"ip#same-ip#h#{base // 3600}"]["n"]["N"] == "3"


def test_concurrent_requests_cannot_exceed_the_global_cap(mod, monkeypatch):
    monkeypatch.setattr(mod, "GLOBAL_DAILY_LIMIT", 5)
    start = 1_700_000_000 - (1_700_000_000 % 86400)
    wins = []
    barrier = threading.Barrier(25)

    def attempt(i):
        barrier.wait()
        try:
            mod.acquire_quota(f"ip-{i}", now=start + 1)   # all different IPs
            wins.append(1)
        except mod.RateLimited:
            pass

    with ThreadPoolExecutor(max_workers=25) as pool:
        list(pool.map(attempt, range(25)))

    assert len(wins) == 5


# ------------------------------------------------------------ store failures

def _client_error(code):
    return ClientError({"Error": {"Code": code, "Message": code}}, "TransactWriteItems")


@pytest.mark.parametrize("failure", [
    _client_error("ProvisionedThroughputExceededException"),
    _client_error("ResourceNotFoundException"),
    _client_error("AccessDeniedException"),
    EndpointConnectionError(endpoint_url="https://dynamodb.us-east-1.amazonaws.com"),
])
def test_rate_limit_store_failure_fails_closed_without_sending(mod, failure):
    mod._ddb = FakeDynamoDB(fail_with=failure)
    resp = mod.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 503
    assert body_of(resp)["error"] == "unavailable"
    assert mod._ses.sent == []


def test_missing_rate_limit_secret_fails_closed(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("RATE_LIMIT_SECRET", "")
    import lambda_function
    importlib.reload(lambda_function)
    lambda_function._ddb = FakeDynamoDB()
    lambda_function._ses = FakeSES()
    resp = lambda_function.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 503
    assert lambda_function._ses.sent == []


def test_missing_recipient_fails_closed(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("FRANCHISE_RECIPIENT", "")
    import lambda_function
    importlib.reload(lambda_function)
    lambda_function._ddb = FakeDynamoDB()
    lambda_function._ses = FakeSES()
    assert lambda_function.lambda_handler(event(GOOD), None)["statusCode"] == 503


# --------------------------------------------------------------- SES failure

def test_ses_failure_returns_502_and_keeps_the_quota(mod):
    mod._ses = FakeSES(fail_with=_client_error("MessageRejected"))
    resp = mod.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 502
    # The quota was taken and deliberately not returned, so an immediate
    # retry is refused by the interval limit. Documented, and asserted so it
    # cannot regress into a refund.
    mod._ses = FakeSES()
    assert mod.lambda_handler(event(GOOD), None)["statusCode"] == 429
    assert mod._ses.sent == []


# ------------------------------------------------------------------- logging

def test_personal_details_are_never_logged(mod, caplog):
    caplog.set_level("INFO")
    mod.lambda_handler(event(GOOD), None)
    mod.lambda_handler(event(GOOD), None)              # a 429 as well
    mod.lambda_handler(event(dict(GOOD, email="nope")), None)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    for secret in ["Dana", "Okafor", "dana@example.com", "516-555-0142",
                   "Interested in two units", "203.0.113.10"]:
        assert secret not in logged


def test_ip_hash_is_not_reversible_without_the_secret(mod):
    import hashlib
    plain = hashlib.sha256(b"203.0.113.10").hexdigest()
    assert mod._ip_hash("203.0.113.10") != plain


# ------------------------------------------------- recipients and BCC

def load(monkeypatch, **env):
    for k, v in {**ENV, **env}.items():
        monkeypatch.setenv(k, v)
    import lambda_function
    importlib.reload(lambda_function)
    lambda_function._ddb = FakeDynamoDB()
    lambda_function._ses = FakeSES()
    lambda_function._sqs = FakeSQS()
    return lambda_function


def test_to_is_franchise_recipient_from_the_environment(monkeypatch):
    m = load(monkeypatch, FRANCHISE_RECIPIENT="franchise@atlwingspot.com")
    assert m.lambda_handler(event(GOOD), None)["statusCode"] == 200
    assert m._ses.sent[0]["Destination"] == {"ToAddresses": ["franchise@atlwingspot.com"]}


def test_contactus_is_not_the_franchise_recipient(monkeypatch):
    m = load(monkeypatch, FRANCHISE_RECIPIENT="franchise@atlwingspot.com")
    m.lambda_handler(event(GOOD), None)
    assert "contactus@atlwingspot.com" not in json.dumps(m._ses.sent[0]["Destination"])
    src = open(os.path.join(os.path.dirname(HERE), "lambda_function.py")).read()
    assert "contactus@" not in src, "no hard-coded contact address in the franchise handler"


def test_test_recipient_gets_a_bcc(monkeypatch):
    m = load(monkeypatch, FRANCHISE_TEST_RECIPIENT=TEST_BCC)
    assert m.lambda_handler(event(GOOD), None)["statusCode"] == 200
    assert len(m._ses.sent) == 1, "one email, not two"
    sent = m._ses.sent[0]
    assert sent["Destination"] == {"ToAddresses": ["franchise-inbox@example.com"], "BccAddresses": [TEST_BCC]}
    assert sent["ReplyToAddresses"] == ["dana@example.com"]


def test_test_recipient_is_trimmed(monkeypatch):
    m = load(monkeypatch, FRANCHISE_TEST_RECIPIENT="  " + TEST_BCC + " ")
    m.lambda_handler(event(GOOD), None)
    assert m._ses.sent[0]["Destination"]["BccAddresses"] == [TEST_BCC]


@pytest.mark.parametrize("value", ["", "   "])
def test_empty_test_recipient_means_no_bcc(monkeypatch, value):
    m = load(monkeypatch, FRANCHISE_TEST_RECIPIENT=value)
    m.lambda_handler(event(GOOD), None)
    assert m._ses.sent[0]["Destination"] == {"ToAddresses": ["franchise-inbox@example.com"]}


def test_absent_test_recipient_means_no_bcc(monkeypatch):
    load(monkeypatch)
    monkeypatch.delenv("FRANCHISE_TEST_RECIPIENT", raising=False)
    import lambda_function as m
    importlib.reload(m)
    m._ddb, m._ses, m._sqs = FakeDynamoDB(), FakeSES(), FakeSQS()
    m.lambda_handler(event(GOOD), None)
    assert m._ses.sent[0]["Destination"] == {"ToAddresses": ["franchise-inbox@example.com"]}


@pytest.mark.parametrize("value", ["nope", "a@example.com,b@example.com", "a@example.com b@example.com",
                                   "Someone <a@example.com>", "a@example.com\nBcc: c@example.com"])
def test_invalid_test_recipient_is_ignored_not_sent_to(monkeypatch, value):
    m = load(monkeypatch, FRANCHISE_TEST_RECIPIENT=value)
    assert m.lambda_handler(event(GOOD), None)["statusCode"] == 200
    assert m._ses.sent[0]["Destination"] == {"ToAddresses": ["franchise-inbox@example.com"]}


def test_test_recipient_equal_to_the_recipient_is_not_duplicated(monkeypatch):
    m = load(monkeypatch, FRANCHISE_TEST_RECIPIENT="Franchise-Inbox@example.com")
    m.lambda_handler(event(GOOD), None)
    assert m._ses.sent[0]["Destination"] == {"ToAddresses": ["franchise-inbox@example.com"]}


def test_request_cannot_set_the_bcc(mod):
    mod.lambda_handler(event(dict(GOOD, FRANCHISE_TEST_RECIPIENT="attacker@example.net",
                                  bcc="attacker@example.net", cc="attacker@example.net")), None)
    assert mod._ses.sent[0]["Destination"] == {"ToAddresses": ["franchise-inbox@example.com"]}


@pytest.mark.parametrize("value", ["not-an-address", "a@example.com,b@example.com", "Team <a@example.com>"])
def test_invalid_recipient_fails_closed(monkeypatch, value):
    m = load(monkeypatch, FRANCHISE_RECIPIENT=value)
    resp = m.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 503
    assert m._ses.sent == [] and m._ddb.calls == 0, "nothing sent, no quota spent"


# ------------------------------------------- Turnstile is gone entirely

def test_no_token_is_needed(mod):
    no_token = {k: v for k, v in GOOD.items() if k != "turnstileToken"}
    assert mod.lambda_handler(event(no_token), None)["statusCode"] == 200
    assert len(mod._ses.sent) == 1


@pytest.mark.parametrize("token", ["an-old-token", "", None, 123, {"a": 1}])
def test_a_token_from_an_old_cached_page_is_ignored(mod, token):
    assert mod.lambda_handler(event(dict(GOOD, turnstileToken=token)), None)["statusCode"] == 200


def test_works_without_any_turnstile_settings(monkeypatch):
    for k in ("TURNSTILE_SECRET", "TURNSTILE_HOSTNAMES", "TURNSTILE_ACTION"):
        monkeypatch.delenv(k, raising=False)
    m = load(monkeypatch)
    assert m.lambda_handler(event(GOOD), None)["statusCode"] == 200


def test_leftover_turnstile_settings_are_harmless(monkeypatch):
    m = load(monkeypatch, TURNSTILE_SECRET="old", TURNSTILE_HOSTNAMES="*", TURNSTILE_ACTION="x")
    assert m.lambda_handler(event(GOOD), None)["statusCode"] == 200


def test_no_outside_network_call_is_possible(mod):
    src = open(os.path.join(os.path.dirname(HERE), "lambda_function.py")).read()
    for gone in ("urllib", "challenges.cloudflare.com", "siteverify", "http.client", "import requests"):
        assert gone not in src
    assert not hasattr(mod, "verify_turnstile") and not hasattr(mod, "_post_form")


# ------------------------------------------------------------ speed

def test_aws_clients_fail_fast_and_retry_a_little(monkeypatch):
    m = load(monkeypatch)
    m._ddb = m._ses = None
    ddb, ses = m._dynamodb(), m._sesclient()
    for client, read, attempts in ((ddb, 2, 3), (ses, 4, 2)):
        cfg = client.meta.config
        assert cfg.read_timeout == read and cfg.connect_timeout <= 2
        assert cfg.retries["mode"] == "standard"
        assert cfg.retries["total_max_attempts"] == attempts


def test_clients_are_built_when_the_function_starts(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    import lambda_function
    importlib.reload(lambda_function)
    assert lambda_function._ddb is not None and lambda_function._ses is not None


# ------------------------------------------------------------- archive copy
#
# After a successful send the handler queues a copy for the submissions
# archive (aws/franchise-dashboard). These pin down that it is additive only:
# the email and the response are identical whether the queue is unset, works,
# or fails.

QUEUE_URL = "https://sqs.us-east-1.amazonaws.com/000000000000/test-queue"


@pytest.fixture
def archived(mod, monkeypatch):
    monkeypatch.setenv("SUBMISSIONS_QUEUE_URL", QUEUE_URL)
    importlib.reload(mod)
    mod._ddb = FakeDynamoDB()
    mod._ses = FakeSES()
    mod._sqs = FakeSQS()
    return mod


def queued(m):
    return [json.loads(s["MessageBody"]) for s in m._sqs.sent]


def test_archive_is_skipped_when_no_queue_is_configured(mod):
    resp = mod.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 200
    assert len(mod._ses.sent) == 1
    assert mod._sqs.sent == []


def test_successful_send_queues_one_copy(archived):
    resp = archived.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 200
    assert body_of(resp) == {"ok": True}
    assert len(archived._ses.sent) == 1
    assert len(archived._sqs.sent) == 1
    assert archived._sqs.sent[0]["QueueUrl"] == QUEUE_URL
    copy = queued(archived)[0]
    for name in ("firstName", "lastName", "email", "phone", "territory", "message"):
        assert copy[name] == GOOD[name]
    assert set(copy) == {"firstName", "lastName", "email", "phone", "territory", "message",
                         "submissionId", "createdAt"}
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", copy["createdAt"])
    assert uuid.UUID(copy["submissionId"]).version == 4


def test_email_is_byte_for_byte_the_same_with_the_archive_on(mod, archived):
    # `archived` is `mod` reloaded with the queue set; compare against a
    # fresh, queue-less send of the same submission.
    archived.lambda_handler(event(GOOD), None)
    with_archive = archived._ses.sent[0]
    archived._ses = FakeSES()
    archived._ddb = FakeDynamoDB()
    archived.SUBMISSIONS_QUEUE_URL = ""
    archived.lambda_handler(event(GOOD), None)
    assert archived._ses.sent[0] == with_archive


def test_each_submission_gets_its_own_id(archived, monkeypatch):
    archived.lambda_handler(event(GOOD), None)
    archived.lambda_handler(event(GOOD, ip="198.51.100.7"), None)
    ids = [c["submissionId"] for c in queued(archived)]
    assert len(ids) == 2 and ids[0] != ids[1]


@pytest.mark.parametrize("failure", [
    "client",
    "connection",
    "unexpected",
])
def test_queue_failure_never_changes_the_response(archived, caplog, failure):
    archived._sqs = FakeSQS(fail_with={
        "client": _client_error("AccessDenied"),
        "connection": EndpointConnectionError(endpoint_url=QUEUE_URL),
        "unexpected": RuntimeError("boom"),
    }[failure])
    caplog.set_level("INFO")
    resp = archived.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 200
    assert body_of(resp) == {"ok": True}
    assert len(archived._ses.sent) == 1
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "archive_enqueue_failed" in logged
    for secret in ["Dana", "Okafor", "dana@example.com", "516-555-0142", "Interested in two units"]:
        assert secret not in logged


def test_nothing_is_archived_when_the_email_fails(archived):
    archived._ses = FakeSES(fail_with=_client_error("MessageRejected"))
    assert archived.lambda_handler(event(GOOD), None)["statusCode"] == 502
    assert archived._sqs.sent == []


def test_nothing_is_archived_for_the_honeypot(archived):
    payload = dict(GOOD)
    payload[archived.HONEYPOT_FIELD] = "http://spam.example"
    assert archived.lambda_handler(event(payload), None)["statusCode"] == 200
    assert archived._sqs.sent == []


def test_nothing_is_archived_when_rate_limited(archived):
    archived.lambda_handler(event(GOOD), None)
    assert archived.lambda_handler(event(GOOD), None)["statusCode"] == 429
    assert len(archived._sqs.sent) == 1


def test_nothing_is_archived_for_invalid_input(archived):
    archived.lambda_handler(event(dict(GOOD, email="nope")), None)
    assert archived._sqs.sent == []


def test_the_archive_worker_accepts_what_the_form_queues(archived):
    # Contract test: the field names here and in the worker must agree, or
    # every copy would land in the dead-letter queue.
    worker_dir = os.path.join(os.path.dirname(os.path.dirname(HERE)),
                              "franchise-dashboard", "src", "worker")
    if not os.path.isdir(worker_dir):
        pytest.skip("archive worker not present")
    sys.path.insert(0, worker_dir)
    try:
        import worker
        importlib.reload(worker)
    finally:
        sys.path.remove(worker_dir)

    class Table:
        items = []

        def put_item(self, **kwargs):
            self.items.append(kwargs["Item"])

    worker._ddb = Table()
    archived.lambda_handler(event(GOOD), None)
    no_message = {k: v for k, v in GOOD.items() if k != "message"}
    archived.lambda_handler(event(no_message, ip="198.51.100.7"), None)
    assert len(archived._sqs.sent) == 2
    records = [{"messageId": f"m{i}", "body": s["MessageBody"]}
               for i, s in enumerate(archived._sqs.sent)]
    assert worker.handler({"Records": records}, None) == {"batchItemFailures": []}
    assert worker._ddb.items[0]["email"] == {"S": GOOD["email"]}
    assert worker._ddb.items[0]["message"] == {"S": GOOD["message"]}
    assert "message" not in worker._ddb.items[1]


# ------------------------------------------------------- per-email limit
#
# The per-IP limits cannot stop one address being resubmitted from many IPs.

def test_same_email_from_many_ips_is_capped_per_day(mod):
    ips = ["198.51.100.%d" % i for i in range(1, 6)]
    codes = [mod.lambda_handler(event(GOOD, ip=ip), None)["statusCode"] for ip in ips]
    assert codes == [200, 200, 200, 429, 429]
    assert len(mod._ses.sent) == 3
    refused = mod.lambda_handler(event(GOOD, ip="198.51.100.99"), None)
    assert body_of(refused)["message"].startswith("We already have your request from today")
    assert int(refused["headers"]["retry-after"]) > 0


def test_email_limit_ignores_case_and_spaces(mod):
    for i, email in enumerate(["dana@example.com", "DANA@example.com", " Dana@Example.com "]):
        assert mod.lambda_handler(event(dict(GOOD, email=email.strip()), ip=f"203.0.113.{i + 20}"), None)["statusCode"] == 200
    assert mod.lambda_handler(event(dict(GOOD, email="dAnA@example.com"), ip="203.0.113.40"), None)["statusCode"] == 429


def test_different_emails_are_not_affected(mod):
    for i in range(6):
        resp = mod.lambda_handler(event(dict(GOOD, email=f"person{i}@example.com"), ip=f"192.0.2.{i + 1}"), None)
        assert resp["statusCode"] == 200


def test_email_limit_resets_the_next_utc_day(mod, monkeypatch):
    start = 1_800_000_000 - (1_800_000_000 % 86400) + 3600   # 01:00 UTC
    for i in range(3):
        monkeypatch.setattr(mod.time, "time", lambda t=start + i * 120: t)
        assert mod.lambda_handler(event(GOOD, ip=f"192.0.2.{i + 1}"), None)["statusCode"] == 200
    monkeypatch.setattr(mod.time, "time", lambda: start + 600)
    assert mod.lambda_handler(event(GOOD, ip="192.0.2.50"), None)["statusCode"] == 429
    monkeypatch.setattr(mod.time, "time", lambda: start + 86400)
    assert mod.lambda_handler(event(GOOD, ip="192.0.2.51"), None)["statusCode"] == 200


def test_email_refusal_spends_no_ip_or_global_quota(mod):
    for i in range(3):
        mod.lambda_handler(event(GOOD, ip=f"192.0.2.{i + 1}"), None)
    before = {k: dict(v) for k, v in mod._ddb.items.items()}
    assert mod.lambda_handler(event(GOOD, ip="192.0.2.77"), None)["statusCode"] == 429
    assert mod._ddb.items == before, "a refused transaction writes nothing"


def test_email_is_not_stored_in_the_clear(mod):
    mod.lambda_handler(event(GOOD), None)
    keys = " ".join(mod._ddb.items)
    assert "dana@example.com" not in keys.lower()
    assert any(k.startswith("email#") for k in mod._ddb.items)


def test_responses_carry_nosniff(mod):
    assert mod.lambda_handler(event(GOOD), None)["headers"]["x-content-type-options"] == "nosniff"
