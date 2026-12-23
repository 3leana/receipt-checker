"""API tests that use a fake model, so they cost nothing and are repeatable."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

import app as app_module


def reply(fields):
    block = SimpleNamespace(type="tool_use", input=fields)
    usage = SimpleNamespace(input_tokens=100, output_tokens=40)
    return SimpleNamespace(content=[block], usage=usage)


def empty_reply():
    return SimpleNamespace(content=[], usage=SimpleNamespace(input_tokens=100, output_tokens=0))


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.messages = self

    def create(self, **kwargs):
        return self.replies.pop(0)


GOOD = {"vendor": "Maple Row Bistro", "date": "2026-02-10",
        "subtotal": "16.50", "tax": "2.15", "total": "18.65"}
BAD_TOTAL = {"vendor": "Northgate Hardware", "date": "2026-01-20",
             "subtotal": "30.00", "tax": "3.90", "total": "36.90"}


def test_two_receipts_one_flagged(monkeypatch):
    monkeypatch.setattr(app_module, "client", FakeClient([reply(GOOD), reply(BAD_TOTAL)]))
    http = TestClient(app_module.app)

    res = http.post("/api/check", json={"text": "receipt one\n---\nreceipt two"})

    assert res.status_code == 200
    body = res.json()
    assert body["summary"]["receipts_in"] == 2
    assert body["summary"]["rows_out"] == 2
    assert body["summary"]["flagged"] == 1
    assert body["rows"][0]["flags"] == []
    assert body["rows"][1]["flags"] == ["total_mismatch"]
    assert body["summary"]["input_tokens"] == 200


def test_one_failed_receipt_does_not_drop_the_others(monkeypatch):
    monkeypatch.setattr(app_module, "client", FakeClient([empty_reply(), reply(GOOD)]))
    http = TestClient(app_module.app)

    body = http.post("/api/check", json={"text": "bad\n---\ngood"}).json()

    assert body["summary"]["receipts_in"] == 2
    assert body["summary"]["rows_out"] == 2
    assert body["summary"]["failed"] == 1
    assert body["rows"][0]["ok"] is False
    assert body["rows"][1]["flags"] == []


def test_too_many_receipts_is_rejected():
    http = TestClient(app_module.app)
    text = "\n---\n".join(f"receipt {i}" for i in range(11))
    assert http.post("/api/check", json={"text": text}).status_code == 422


def test_empty_and_oversized_input_is_rejected():
    http = TestClient(app_module.app)
    assert http.post("/api/check", json={"text": ""}).status_code == 422
    assert http.post("/api/check", json={"text": "x" * 4001}).status_code == 422
    assert http.post("/api/check", json={"text": "---\n---"}).status_code == 422