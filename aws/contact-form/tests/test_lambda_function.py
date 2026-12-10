"""
Tests for the contact form handler.

Run from aws/contact-form:  python3 -m pytest -q tests
Needs boto3 (for botocore's exception types) and pytest. No AWS access and no
network: DynamoDB and SES are replaced with the fakes in fakes.py (shared
with the franchising form's tests). The DynamoDB fake evaluates the real
transaction conditions, so the rate-limit tests exercise the real logic.
"""

import importlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src", "form"))
sys.path.insert(0, HERE)

from fakes import FakeDynamoDB, FakeSES, FakeSQS  # noqa: E402

RECIPIENT = "contactus@atlwingspot.com"

ENV = {
    "SES_FROM": "forms@example.com",
    "RATE_LIMIT_SECRET": "test-secret-not-a-real-one",
    "RATE_LIMIT_TABLE": "test-table",
    "MIN_INTERVAL_SECONDS": "60",
    "PER_IP_HOURLY_LIMIT": "3",
    "PER_IP_DAILY_LIMIT": "10",
    "GLOBAL_DAILY_LIMIT": "50",
    "PER_EMAIL_DAILY_LIMIT": "3",
    "AWS_REGION": "us-east-1",
    # Off unless a test turns them on.
    "CONTACT_TEST_RECIPIENT": "",
    "SUBMISSIONS_QUEUE_URL": "",
}
TEST_BCC = "bellmorewebdesign@gmail.com"
QUEUE = "https://sqs.us-east-1.amazonaws.com/123456789012/atl-contact-submissions"


def _load(monkeypatch, **overrides):
    for k, v in {**ENV, **overrides}.items():
        monkeypatch.setenv(k, v)
    sys.modules.pop("lambda_function", None)
    import lambda_function
    importlib.reload(lambda_function)
    # The franchising form's handler has the same module name; make sure
    # this is the contact one.
    assert lambda_function.RATE_LIMIT_TABLE == overrides.get("RATE_LIMIT_TABLE", "test-table")
    assert hasattr(lambda_function, "CONTACT_RECIPIENT")
    lambda_function._ddb = FakeDynamoDB()
    lambda_function._ses = FakeSES()
    lambda_function._sqs = FakeSQS()
    return lambda_function


@pytest.fixture
def mod(monkeypatch):
    return _load(monkeypatch)


def event(body=None, ip="203.0.113.10", method="POST", raw=None):
    if raw is None:
        raw = json.dumps(body if body is not None else {})
    http = {"method": method}
    if ip is not None:
        http["sourceIp"] = ip
    return {"requestContext": {"http": http}, "body": raw}


GOOD = {
    "topic": "Catering",
    "name": "Dana Okafor",
    "email": "dana@example.com",
    "phone": "516-555-0142",
    "location": "Brooklyn, Brooklyn, NY",
    "contactReason2": "",
}

MINIMAL = {"topic": "General", "name": "Sam", "email": "sam@example.com"}


def body_of(resp):
    return json.loads(resp["body"])


# ---------------------------------------------------------------- happy path

def test_valid_submission_sends_one_email(mod):
    resp = mod.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 200
    assert body_of(resp) == {"ok": True}
    assert len(mod._ses.sent) == 1


def test_without_a_test_recipient_email_goes_only_to_contactus(mod):
    mod.lambda_handler(event(GOOD), None)
    sent = mod._ses.sent[0]
    assert sent["Destination"] == {"ToAddresses": [RECIPIENT]}
    assert sent["ReplyToAddresses"] == ["dana@example.com"]
    assert sent["Source"] == "ATL Wing Spot <forms@example.com>"


def test_email_contents(mod):
    mod.lambda_handler(event(GOOD), None)
    msg = mod._ses.sent[0]["Message"]
    assert msg["Subject"]["Data"] == "New ATL Wing Spot Contact Form: Catering"
    assert msg["Body"]["Text"]["Data"] == (
        "A new contact form submission has come in.\n"
        "\n"
        "Topic: Catering\n"
        "Name: Dana Okafor\n"
        "Email: dana@example.com\n"
        "Phone: 516-555-0142\n"
        "Location: Brooklyn, Brooklyn, NY\n"
        "\n"
        "Reply to this email to answer them directly.\n"
    )


def test_phone_and_location_are_optional(mod):
    resp = mod.lambda_handler(event(MINIMAL), None)
    assert resp["statusCode"] == 200
    text = mod._ses.sent[0]["Message"]["Body"]["Text"]["Data"]
    assert "Phone: Not given\n" in text
    assert "Location: Not given\n" in text


def test_message_is_not_required_and_is_ignored_if_sent(mod):
    old_page = dict(GOOD, message="Please call me back about a party")
    assert mod.lambda_handler(event(old_page), None)["statusCode"] == 200
    text = mod._ses.sent[0]["Message"]["Body"]["Text"]["Data"]
    assert "Please call me back" not in text
    assert "Message" not in text


@pytest.mark.parametrize("junk", [None, 123, [], {"a": 1}, "x" * 5000])
def test_message_of_any_shape_is_ignored(mod, junk):
    assert mod.lambda_handler(event(dict(GOOD, message=junk)), None)["statusCode"] == 200


def test_recipient_cannot_be_overridden_from_the_body(mod):
    hostile = dict(GOOD, to="attacker@example.net", recipient="attacker@example.net",
                   cc="attacker@example.net", bcc="attacker@example.net",
                   CONTACT_RECIPIENT="attacker@example.net")
    mod.lambda_handler(event(hostile), None)
    assert mod._ses.sent[0]["Destination"] == {"ToAddresses": [RECIPIENT]}


def test_recipient_cannot_be_overridden_from_the_environment(monkeypatch):
    m = _load(monkeypatch, CONTACT_RECIPIENT="someone@example.net",
              FRANCHISE_RECIPIENT="someone@example.net")
    m.lambda_handler(event(GOOD), None)
    assert m._ses.sent[0]["Destination"] == {"ToAddresses": [RECIPIENT]}


# ------------------------------------------------------ optional test BCC

def test_test_recipient_gets_a_bcc_and_contactus_stays_the_to(monkeypatch):
    m = _load(monkeypatch, CONTACT_TEST_RECIPIENT=TEST_BCC)
    assert m.lambda_handler(event(GOOD), None)["statusCode"] == 200
    assert len(m._ses.sent) == 1, "one email, not two"
    sent = m._ses.sent[0]
    assert sent["Destination"] == {"ToAddresses": [RECIPIENT], "BccAddresses": [TEST_BCC]}
    assert sent["ReplyToAddresses"] == ["dana@example.com"], "Reply-To is still the visitor"


def test_test_recipient_is_trimmed(monkeypatch):
    m = _load(monkeypatch, CONTACT_TEST_RECIPIENT="  " + TEST_BCC + "  ")
    m.lambda_handler(event(GOOD), None)
    assert m._ses.sent[0]["Destination"]["BccAddresses"] == [TEST_BCC]


@pytest.mark.parametrize("value", ["", "   "])
def test_empty_test_recipient_means_contactus_only(monkeypatch, value):
    m = _load(monkeypatch, CONTACT_TEST_RECIPIENT=value)
    m.lambda_handler(event(GOOD), None)
    assert m._ses.sent[0]["Destination"] == {"ToAddresses": [RECIPIENT]}


def test_absent_test_recipient_means_contactus_only(monkeypatch):
    _load(monkeypatch)
    monkeypatch.delenv("CONTACT_TEST_RECIPIENT", raising=False)
    sys.modules.pop("lambda_function", None)
    import lambda_function as m
    importlib.reload(m)
    m._ddb, m._ses, m._sqs = FakeDynamoDB(), FakeSES(), FakeSQS()
    m.lambda_handler(event(GOOD), None)
    assert m._ses.sent[0]["Destination"] == {"ToAddresses": [RECIPIENT]}


@pytest.mark.parametrize("value", [
    "not-an-email",
    "a@example.com,b@example.com",
    "a@example.com b@example.com",
    "Someone <a@example.com>",
    "a@example.com\nBcc: c@example.com",
])
def test_invalid_test_recipient_is_ignored_not_sent_to(monkeypatch, value):
    m = _load(monkeypatch, CONTACT_TEST_RECIPIENT=value)
    assert m.lambda_handler(event(GOOD), None)["statusCode"] == 200
    assert m._ses.sent[0]["Destination"] == {"ToAddresses": [RECIPIENT]}


def test_test_recipient_equal_to_contactus_is_not_duplicated(monkeypatch):
    m = _load(monkeypatch, CONTACT_TEST_RECIPIENT="ContactUs@atlwingspot.com")
    m.lambda_handler(event(GOOD), None)
    assert m._ses.sent[0]["Destination"] == {"ToAddresses": [RECIPIENT]}


def test_request_cannot_set_the_test_recipient(mod):
    mod.lambda_handler(event(dict(GOOD, CONTACT_TEST_RECIPIENT="attacker@example.net",
                                  bcc="attacker@example.net")), None)
    assert mod._ses.sent[0]["Destination"] == {"ToAddresses": [RECIPIENT]}


# --------------------------------------------------------------- archive copy

def test_success_queues_one_archive_copy(monkeypatch):
    m = _load(monkeypatch, SUBMISSIONS_QUEUE_URL=QUEUE)
    assert m.lambda_handler(event(dict(GOOD, message="old page text")), None)["statusCode"] == 200
    assert len(m._sqs.sent) == 1
    sent = m._sqs.sent[0]
    assert sent["QueueUrl"] == QUEUE
    body = json.loads(sent["MessageBody"])
    assert set(body) == {"topic", "name", "email", "phone", "location", "submissionId", "createdAt"}
    assert body["topic"] == "Catering" and body["name"] == "Dana Okafor"
    assert body["email"] == "dana@example.com" and body["location"] == "Brooklyn, Brooklyn, NY"
    assert len(body["submissionId"]) == 36
    assert body["createdAt"].endswith("Z") and "T" in body["createdAt"]


def test_missing_optional_fields_are_queued_empty(monkeypatch):
    m = _load(monkeypatch, SUBMISSIONS_QUEUE_URL=QUEUE)
    m.lambda_handler(event(MINIMAL), None)
    body = json.loads(m._sqs.sent[0]["MessageBody"])
    assert body["phone"] == "" and body["location"] == ""


def test_each_submission_gets_its_own_id(monkeypatch):
    m = _load(monkeypatch, SUBMISSIONS_QUEUE_URL=QUEUE)
    m.lambda_handler(event(GOOD, ip="203.0.113.1"), None)
    m.lambda_handler(event(dict(GOOD, email="other@example.com"), ip="203.0.113.2"), None)
    ids = {json.loads(x["MessageBody"])["submissionId"] for x in m._sqs.sent}
    assert len(ids) == 2


def test_no_queue_configured_means_no_archive_call(mod):
    assert mod.lambda_handler(event(GOOD), None)["statusCode"] == 200
    assert mod._sqs.sent == []


@pytest.mark.parametrize("case", ["honeypot", "invalid", "rate_limited", "ses_failed"])
def test_nothing_is_archived_unless_the_email_went(monkeypatch, case):
    m = _load(monkeypatch, SUBMISSIONS_QUEUE_URL=QUEUE)
    if case == "honeypot":
        m.lambda_handler(event(dict(GOOD, contactReason2="bot")), None)
    elif case == "invalid":
        m.lambda_handler(event(dict(GOOD, email="nope")), None)
    elif case == "rate_limited":
        m.lambda_handler(event(GOOD), None)
        m._sqs = FakeSQS()
        assert m.lambda_handler(event(GOOD), None)["statusCode"] == 429
    else:
        m._ses = FakeSES(fail_with=ClientError({"Error": {"Code": "MessageRejected", "Message": "x"}}, "SendEmail"))
        assert m.lambda_handler(event(GOOD), None)["statusCode"] == 502
    assert m._sqs.sent == []


@pytest.mark.parametrize("failure", [
    ClientError({"Error": {"Code": "AccessDenied", "Message": "x"}}, "SendMessage"),
    EndpointConnectionError(endpoint_url="https://sqs"),
    RuntimeError("boom"),
])
def test_archive_failure_never_fails_the_visitor(monkeypatch, caplog, failure):
    caplog.set_level("INFO")
    m = _load(monkeypatch, SUBMISSIONS_QUEUE_URL=QUEUE)
    m._sqs = FakeSQS(fail_with=failure)
    resp = m.lambda_handler(event(GOOD), None)
    assert resp["statusCode"] == 200 and body_of(resp) == {"ok": True}
    assert len(m._ses.sent) == 1
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "archive_enqueue_failed" in logged
    assert "dana@example.com" not in logged and "Dana" not in logged


@pytest.mark.parametrize("topic", ["General", "Catering", "Franchise", "A location"])
def test_every_form_topic_is_accepted(mod, topic):
    assert mod.lambda_handler(event(dict(MINIMAL, topic=topic)), None)["statusCode"] == 200


# ---------------------------------------------------------------- validation

@pytest.mark.parametrize("missing", ["topic", "name", "email"])
def test_missing_required_field_is_rejected_without_sending(mod, missing):
    payload = {k: v for k, v in GOOD.items() if k != missing}
    resp = mod.lambda_handler(event(payload), None)
    assert resp["statusCode"] == 400
    assert missing in body_of(resp)["fields"]
    assert mod._ses.sent == []
    assert mod._ddb.calls == 0


def test_unknown_topic_is_rejected(mod):
    resp = mod.lambda_handler(event(dict(GOOD, topic="Bcc: x@example.net")), None)
    assert resp["statusCode"] == 400
    assert "topic" in body_of(resp)["fields"]
    assert mod._ses.sent == []


@pytest.mark.parametrize("bad", ["nope", "a@b", "a b@example.com", "x@example.com\nBcc: y@example.net"])
def test_invalid_emails_are_rejected(mod, bad):
    resp = mod.lambda_handler(event(dict(GOOD, email=bad)), None)
    assert resp["statusCode"] == 400
    assert mod._ses.sent == []


def test_newlines_in_single_line_fields_are_rejected(mod):
    resp = mod.lambda_handler(event(dict(GOOD, name="Dana\nTopic: fake")), None)
    assert resp["statusCode"] == 400
    assert "name" in body_of(resp)["fields"]


def test_short_phone_is_rejected(mod):
    resp = mod.lambda_handler(event(dict(GOOD, phone="12")), None)
    assert resp["statusCode"] == 400
    assert "phone" in body_of(resp)["fields"]


def test_non_string_fields_are_rejected_not_coerced(mod):
    resp = mod.lambda_handler(event(dict(GOOD, name=12345)), None)
    assert resp["statusCode"] == 400


def test_overlong_field_is_rejected(mod):
    resp = mod.lambda_handler(event(dict(GOOD, name="x" * 101)), None)
    assert resp["statusCode"] == 400


def test_oversized_request_is_rejected_before_parsing(mod):
    resp = mod.lambda_handler(event(raw="{" + " " * 9000 + "}"), None)
    assert resp["statusCode"] == 413


@pytest.mark.parametrize("raw", ["not json", "[1,2]", '"string"'])
def test_bad_json_is_rejected(mod, raw):
    assert mod.lambda_handler(event(raw=raw), None)["statusCode"] == 400


def test_non_post_is_rejected(mod):
    assert mod.lambda_handler(event(GOOD, method="GET"), None)["statusCode"] == 405


# ------------------------------------------------------------------ honeypot

def test_filled_honeypot_looks_accepted_but_sends_nothing(mod):
    resp = mod.lambda_handler(event(dict(GOOD, contactReason2="http://spam")), None)
    assert resp["statusCode"] == 200
    assert body_of(resp) == {"ok": True}
    assert mod._ses.sent == []
    assert mod._ddb.calls == 0


# ------------------------------------------------------------ rate limiting

def test_second_submission_within_the_interval_is_refused(mod):
    assert mod.lambda_handler(event(GOOD), None)["statusCode"] == 200
    second = mod.lambda_handler(event(dict(GOOD, email="other@example.com")), None)
    assert second["statusCode"] == 429
    assert int(second["headers"]["retry-after"]) > 0
    assert len(mod._ses.sent) == 1


def test_hourly_cap_per_ip(mod, monkeypatch):
    clock = [1_800_000_000]
    monkeypatch.setattr(mod.time, "time", lambda: clock[0])
    for i in range(3):
        assert mod.lambda_handler(event(dict(GOOD, email=f"u{i}@example.com")), None)["statusCode"] == 200
        clock[0] += 61
    assert mod.lambda_handler(event(dict(GOOD, email="u9@example.com")), None)["statusCode"] == 429


def test_same_email_from_many_ips_is_capped_per_day(mod):
    for i in range(3):
        assert mod.lambda_handler(event(GOOD, ip=f"198.51.100.{i}"), None)["statusCode"] == 200
    refused = mod.lambda_handler(event(GOOD, ip="198.51.100.99"), None)
    assert refused["statusCode"] == 429


def test_global_daily_cap(monkeypatch):
    m = _load(monkeypatch, GLOBAL_DAILY_LIMIT="2")
    assert m.lambda_handler(event(GOOD, ip="198.51.100.1"), None)["statusCode"] == 200
    assert m.lambda_handler(event(dict(GOOD, email="b@example.com"), ip="198.51.100.2"), None)["statusCode"] == 200
    third = m.lambda_handler(event(dict(GOOD, email="c@example.com"), ip="198.51.100.3"), None)
    assert third["statusCode"] == 429
    assert len(m._ses.sent) == 2


def test_concurrent_requests_cannot_exceed_the_global_cap(monkeypatch):
    m = _load(monkeypatch, GLOBAL_DAILY_LIMIT="5")
    with ThreadPoolExecutor(max_workers=25) as pool:
        codes = list(pool.map(
            lambda i: m.lambda_handler(
                event(dict(GOOD, email=f"p{i}@example.com"), ip=f"198.51.100.{i}"), None
            )["statusCode"],
            range(25),
        ))
    assert codes.count(200) == 5
    assert len(m._ses.sent) == 5


def test_spoofed_ip_in_headers_is_ignored(mod):
    assert mod.lambda_handler(event(GOOD), None)["statusCode"] == 200
    ev = event(dict(GOOD, email="x@example.com"))
    ev["headers"] = {"x-forwarded-for": "192.0.2.77"}
    assert mod.lambda_handler(ev, None)["statusCode"] == 429


# ------------------------------------------------------------ failing closed

def test_missing_sender_fails_closed(monkeypatch):
    m = _load(monkeypatch, SES_FROM="")
    assert m.lambda_handler(event(GOOD), None)["statusCode"] == 503
    assert m._ses.sent == []


def test_missing_rate_limit_secret_fails_closed(monkeypatch):
    m = _load(monkeypatch, RATE_LIMIT_SECRET="")
    assert m.lambda_handler(event(GOOD), None)["statusCode"] == 503
    assert m._ses.sent == []


@pytest.mark.parametrize("failure", [
    ClientError({"Error": {"Code": "ResourceNotFoundException", "Message": "x"}}, "TransactWriteItems"),
    EndpointConnectionError(endpoint_url="https://dynamodb.us-east-1.amazonaws.com"),
])
def test_rate_limit_store_failure_fails_closed_without_sending(mod, failure):
    mod._ddb = FakeDynamoDB(fail_with=failure)
    assert mod.lambda_handler(event(GOOD), None)["statusCode"] == 503
    assert mod._ses.sent == []


def test_ses_failure_returns_502_and_keeps_the_quota(mod):
    mod._ses = FakeSES(fail_with=ClientError({"Error": {"Code": "MessageRejected", "Message": "x"}}, "SendEmail"))
    assert mod.lambda_handler(event(GOOD), None)["statusCode"] == 502
    mod._ses = FakeSES()
    assert mod.lambda_handler(event(GOOD), None)["statusCode"] == 429
    assert mod._ses.sent == []


# ------------------------------------------------------------------- privacy

def test_personal_details_are_never_logged(mod, caplog):
    caplog.set_level("INFO")
    mod.lambda_handler(event(GOOD), None)
    mod.lambda_handler(event(GOOD), None)
    mod.lambda_handler(event(dict(GOOD, email="nope")), None)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    for secret in ["Dana", "Okafor", "dana@example.com", "516-555-0142", "203.0.113.10"]:
        assert secret not in logged


def test_responses_carry_nosniff_and_no_store(mod):
    headers = mod.lambda_handler(event(GOOD), None)["headers"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in {k.lower() for k in headers}
