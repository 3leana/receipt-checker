"""Check the Lambda adapter with a Function URL event, the same shape AWS sends. No model is called."""
import json
from types import SimpleNamespace

import pytest

pytest.importorskip("mangum")

import app as app_module  # noqa: E402
import lambda_handler  # noqa: E402
from limits import Limits  # noqa: E402

GOOD = {"vendor": "Maple Row Bistro", "date": "2026-02-10",
        "subtotal": "16.50", "tax": "2.15", "total": "18.65"}


class FakeClient:
    def __init__(self, count):
        self.messages = self
        self.count = count

    def create(self, **kwargs):
        block = SimpleNamespace(type="tool_use", input=GOOD)
        return SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=100, output_tokens=40))


def event(method, path, body=None, ip="203.0.113.9"):
    return {
        "version": "2.0", "routeKey": "$default", "rawPath": path, "rawQueryString": "",
        "headers": {"content-type": "application/json", "host": "abc.lambda-url.us-east-2.on.aws"},
        "requestContext": {
            "accountId": "anonymous", "apiId": "abc", "domainName": "abc.lambda-url.us-east-2.on.aws",
            "domainPrefix": "abc", "requestId": "r1", "routeKey": "$default", "stage": "$default",
            "time": "23/Dec/2026:22:00:00 +0000", "timeEpoch": 1800000000000,
            "http": {"method": method, "path": path, "protocol": "HTTP/1.1", "sourceIp": ip, "userAgent": "test"},
        },
        "body": body, "isBase64Encoded": False,
    }


def call(method, path, body=None, ip="203.0.113.9"):
    return lambda_handler.handler(event(method, path, body, ip), None)


def test_the_page_is_served():
    res = call("GET", "/")
    assert res["statusCode"] == 200
    assert "Receipt Checker" in res["body"]


def test_a_check_works_through_the_adapter(monkeypatch):
    monkeypatch.setattr(app_module, "client", FakeClient(1))
    res = call("POST", "/api/check", json.dumps({"text": "receipt"}))
    assert res["statusCode"] == 200
    assert len(json.loads(res["body"])["rows"]) == 1


def test_visitors_are_told_apart_by_the_address_lambda_reports(monkeypatch):
    monkeypatch.setattr(app_module, "limits", Limits(visitor_hourly_cap=1))
    monkeypatch.setattr(app_module, "client", FakeClient(3))
    body = json.dumps({"text": "receipt"})

    assert call("POST", "/api/check", body, ip="203.0.113.1")["statusCode"] == 200
    assert call("POST", "/api/check", body, ip="203.0.113.1")["statusCode"] == 429
    assert call("POST", "/api/check", body, ip="203.0.113.2")["statusCode"] == 200


def test_suite_is_refused_when_turned_off(monkeypatch):
    monkeypatch.setattr(app_module, "limits", Limits(enable_suite=False))
    assert call("POST", "/api/suite")["statusCode"] == 403