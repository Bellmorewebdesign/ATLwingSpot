"""
Tests for the Contact Us archive worker.

Run from aws/contact-form:  python3 -m pytest -q tests
No AWS access, no network.
"""

import json
import os
import sys

import pytest
from botocore.exceptions import ClientError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src", "worker"))

import worker  # noqa: E402

SID = "11111111-1111-4111-8111-111111111111"


class FakeDynamoDB:
    def __init__(self):
        self.items = {}
        self.tables = set()
        self.fail_with = None

    def put_item(self, TableName, Item, ConditionExpression):
        assert ConditionExpression == "attribute_not_exists(submissionId)"
        self.tables.add(TableName)
        if self.fail_with:
            raise ClientError({"Error": {"Code": self.fail_with}}, "PutItem")
        key = Item["submissionId"]["S"]
        if key in self.items:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
        self.items[key] = Item


@pytest.fixture
def ddb(monkeypatch):
    fake = FakeDynamoDB()
    monkeypatch.setattr(worker, "_ddb", fake)
    return fake


def msg(**over):
    base = {
        "submissionId": SID,
        "createdAt": "2026-12-10T15:04:05Z",
        "topic": "Catering",
        "name": "Dana Okafor",
        "email": "dana@example.com",
        "phone": "516-555-0142",
        "location": "Brooklyn, Brooklyn, NY",
    }
    base.update(over)
    return base


def event(*bodies):
    return {"Records": [{"messageId": f"m{i}", "body": json.dumps(b)} for i, b in enumerate(bodies)]}


def test_stores_every_field_in_the_contact_table(ddb):
    out = worker.handler(event(msg()), None)
    assert out == {"batchItemFailures": []}
    assert ddb.tables == {"atl-contact-submissions"}, "never the franchise table"
    assert ddb.items[SID] == {
        "submissionId": {"S": SID},
        "createdAt": {"S": "2026-12-10T15:04:05Z"},
        "entity": {"S": "CONTACT"},
        "schemaVersion": {"N": "1"},
        "topic": {"S": "Catering"},
        "name": {"S": "Dana Okafor"},
        "email": {"S": "dana@example.com"},
        "phone": {"S": "516-555-0142"},
        "location": {"S": "Brooklyn, Brooklyn, NY"},
    }


def test_phone_and_location_are_optional(ddb):
    assert worker.handler(event(msg(phone="", location="")), None) == {"batchItemFailures": []}
    assert "phone" not in ddb.items[SID] and "location" not in ddb.items[SID]


def test_unknown_fields_are_not_stored(ddb):
    worker.handler(event(msg(message="old", archivedAt="2020-01-01", notes="x")), None)
    assert not {"message", "archivedAt", "notes"} & set(ddb.items[SID])


def test_redelivery_is_a_no_op_and_does_not_overwrite(ddb):
    worker.handler(event(msg()), None)
    ddb.items[SID]["notes"] = {"S": "Called back"}
    assert worker.handler(event(msg(name="Changed")), None) == {"batchItemFailures": []}
    assert ddb.items[SID]["notes"] == {"S": "Called back"}
    assert ddb.items[SID]["name"] == {"S": "Dana Okafor"}


@pytest.mark.parametrize("field", ["submissionId", "createdAt", "topic", "name", "email"])
def test_missing_required_field_fails_that_message(ddb, field):
    bad = msg()
    del bad[field]
    assert worker.handler(event(bad), None) == {"batchItemFailures": [{"itemIdentifier": "m0"}]}
    assert ddb.items == {}


def test_wrong_type_fails_that_message(ddb):
    assert worker.handler(event(msg(name=["x"])), None) == {"batchItemFailures": [{"itemIdentifier": "m0"}]}


def test_one_bad_message_does_not_fail_the_batch(ddb):
    bad = msg(submissionId="2")
    del bad["email"]
    out = worker.handler(event(msg(), bad, msg(submissionId="3")), None)
    assert out == {"batchItemFailures": [{"itemIdentifier": "m1"}]}
    assert len(ddb.items) == 2


def test_non_json_body_fails_that_message(ddb):
    out = worker.handler({"Records": [{"messageId": "x", "body": "not json"}]}, None)
    assert out == {"batchItemFailures": [{"itemIdentifier": "x"}]}


def test_dynamodb_outage_is_reported_so_sqs_retries(ddb):
    ddb.fail_with = "ProvisionedThroughputExceededException"
    assert worker.handler(event(msg()), None) == {"batchItemFailures": [{"itemIdentifier": "m0"}]}


def test_logs_carry_no_personal_data(ddb, caplog):
    caplog.set_level("INFO")
    worker.handler(event(msg()), None)
    bad = msg(submissionId="4")
    del bad["topic"]
    worker.handler(event(bad), None)
    for secret in ("dana@example.com", "Dana", "Okafor", "516-555-0142", "Brooklyn"):
        assert secret not in caplog.text


def test_empty_event(ddb):
    assert worker.handler({}, None) == {"batchItemFailures": []}
    assert worker.handler(None, None) == {"batchItemFailures": []}


def test_form_handler_message_is_stored_end_to_end(ddb, monkeypatch):
    """What the form Lambda actually queues is what this worker stores."""
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src", "form"))
    sys.path.insert(0, HERE)
    from fakes import FakeDynamoDB as RateDDB, FakeSES, FakeSQS
    import importlib
    for k, v in {"SES_FROM": "forms@example.com", "RATE_LIMIT_SECRET": "s",
                 "SUBMISSIONS_QUEUE_URL": "https://sqs.example/q", "CONTACT_TEST_RECIPIENT": ""}.items():
        monkeypatch.setenv(k, v)
    sys.modules.pop("lambda_function", None)
    import lambda_function as form
    importlib.reload(form)
    form._ddb, form._ses, form._sqs = RateDDB(), FakeSES(), FakeSQS()
    body = {"topic": "A location", "name": "Sam", "email": "sam@example.com", "location": "Nutley, Nutley, NJ",
            "contactReason2": ""}
    resp = form.lambda_handler({"requestContext": {"http": {"method": "POST", "sourceIp": "203.0.113.9"}},
                                "body": json.dumps(body)}, None)
    assert resp["statusCode"] == 200
    queued = form._sqs.sent[0]["MessageBody"]
    assert worker.handler({"Records": [{"messageId": "e2e", "body": queued}]}, None) == {"batchItemFailures": []}
    (row,) = ddb.items.values()
    assert row["topic"] == {"S": "A location"} and row["name"] == {"S": "Sam"}
    assert row["location"] == {"S": "Nutley, Nutley, NJ"} and "phone" not in row
