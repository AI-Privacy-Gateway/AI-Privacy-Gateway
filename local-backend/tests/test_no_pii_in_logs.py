"""The no-PII-in-logs gate: representative requests must never log synthetic secrets.

This is the harness every feature extends when it adds a log field. It runs the real endpoints
with a JSON formatter attached to the root logger, then asserts that no prompt text, file
content, conversation ID, real value or surrogate value appears in any record.
"""
from __future__ import annotations

import io
import json
import logging
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.observability.logging import JsonFormatter
from app.security import origin_check
from app.security.auth import get_install_token

pytestmark = pytest.mark.security

origin_check.ALLOWED_HOSTS = origin_check.ALLOWED_HOSTS | {"testclient"}
client = TestClient(app, base_url="http://127.0.0.1:8765")
AUTH = {"Authorization": f"Bearer {get_install_token()}"}

EMAIL = "zoe.logs+leak@example.com"
CARD = "4242 4242 4242 4242"
NAME = "Zelda Quarantine"
PHONE = "+1 415 555 0132"
FILE_SECRET = "SECRET_FILE_CONTENT_9137"
FILENAME = "client-secret-name.txt"
CONVERSATION = "logs-conv-9137"


@contextmanager
def captured_json_logs():
    """Capture every propagated record through the production JSON formatter."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield stream
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)


def test_representative_requests_never_log_synthetic_pii():
    with captured_json_logs() as stream:
        masked = client.post(
            "/api/mask",
            json={"text": f"email {EMAIL} card {CARD} name {NAME}",
                  "conversation_id": CONVERSATION},
            headers=AUTH,
        )
        assert masked.status_code == 200, masked.text

        detected = client.post(
            "/api/detect",
            json={"text": f"{NAME} {PHONE}"},
            headers=AUTH,
        )
        assert detected.status_code == 200, detected.text

        processed = client.post(
            "/api/process_file",
            files={"file": (FILENAME, io.BytesIO(f"{FILE_SECRET} {EMAIL}\n".encode()),
                            "text/plain")},
            data={"conversation_id": CONVERSATION},
            headers=AUTH,
        )
        assert processed.status_code == 200, processed.text

        mapping = client.post("/api/mapping",
                              json={"conversation_id": CONVERSATION}, headers=AUTH)
        assert mapping.status_code == 200, mapping.text
        surrogates = [entry["fake"] for entry in mapping.json()["entries"]]
        assert surrogates, "the mask should have created at least one vault entry"

    log_text = stream.getvalue()
    for sensitive in (EMAIL, CARD, NAME, PHONE, FILE_SECRET, FILENAME, *surrogates):
        assert sensitive not in log_text, sensitive

    # A conversation ID is metadata, not content, but it belongs only in the dedicated audit
    # record (which administrators use to correlate a decision); generic logs never carry it.
    for line in log_text.splitlines():
        if CONVERSATION in line:
            assert json.loads(line)["logger"] == "privacy_gateway.audit"

    records = [json.loads(line) for line in log_text.splitlines() if line.strip()]
    assert records, "expected at least one log record"
    assert all("trace_id" in record for record in records)
    assert any(record["logger"] == "privacy_gateway.mask" for record in records)
    assert any(record["logger"] == "privacy_gateway.mapping" for record in records)


def test_mask_log_uses_presence_not_the_conversation_id():
    with captured_json_logs() as stream:
        response = client.post(
            "/api/mask",
            json={"text": f"mail {EMAIL}", "conversation_id": CONVERSATION},
            headers=AUTH,
        )
        assert response.status_code == 200, response.text

    records = [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]
    mask_records = [record for record in records if record["logger"] == "privacy_gateway.mask"]
    assert mask_records
    assert any("conversation_id_present=True" in record["message"] for record in mask_records)
    assert all(CONVERSATION not in record["message"] for record in mask_records)
