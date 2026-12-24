"""Tests for the public-site safeguards. A fake clock stands in for time, and nothing calls a model."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app as app_module
from limits import HOUR, Limits


GOOD = {"vendor": "Maple Row Bistro", "date": "2026-02-10",
        "subtotal": "16.50", "tax": "2.15", "total": "18.65"}


def reply(fields):
    block = SimpleNamespace(type="tool_use", input=fields)
    return SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=100, output_tokens=40))


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.messages = self

    def create(self, **kwargs):
        return self.replies.pop(0)


class Clock:
    def __init__(self, now=1_800_000_000):  # a fixed moment in 2027
        self.now = now

    def __call__(self):
        return self.now


def refused(limits, visitor, receipts):
    with pytest.raises(HTTPException) as info:
        limits.charge(visitor, receipts)
    return info.value


def test_visitor_hourly_cap_then_resets_after_an_hour():
    clock = Clock()
    limits = Limits(visitor_hourly_cap=5, clock=clock)
    limits.charge("a", 3)
    limits.charge("a", 2)
    error = refused(limits, "a", 1)
    assert error.status_code == 429
    assert "5 receipts" in error.detail

    clock.now += HOUR
    limits.charge("a", 5)  # the hour has passed


def test_visitors_are_counted_separately():
    limits = Limits(visitor_hourly_cap=2, clock=Clock())
    limits.charge("a", 2)
    limits.charge("b", 2)
    assert refused(limits, "a", 1).status_code == 429


def test_a_request_that_does_not_fit_is_refused_whole_and_not_counted():
    limits = Limits(visitor_hourly_cap=5, clock=Clock())
    limits.charge("a", 3)
    assert refused(limits, "a", 3).status_code == 429
    limits.charge("a", 2)  # the refused request used nothing


def test_daily_cap_is_shared_by_everyone_and_resets_at_midnight_utc():
    clock = Clock(now=1_800_000_000)  # 2027-01-15 08:00 UTC
    limits = Limits(daily_cap=4, visitor_hourly_cap=100, clock=clock)
    limits.charge("a", 2)
    limits.charge("b", 2)
    error = refused(limits, "c", 1)
    assert error.status_code == 503
    assert "today" in error.detail

    clock.now += 24 * HOUR
    limits.charge("c", 1)


def test_kill_switch_refuses_everything():
    limits = Limits(kill_switch=True, clock=Clock())
    assert refused(limits, "a", 1).status_code == 503
    with pytest.raises(HTTPException) as info:
        limits.require_suite()
    assert info.value.status_code == 503


def test_suite_can_be_turned_off():
    limits = Limits(enable_suite=False, clock=Clock())
    with pytest.raises(HTTPException) as info:
        limits.require_suite()
    assert info.value.status_code == 403
    Limits(enable_suite=True, clock=Clock()).require_suite()


def test_settings_come_from_environment_variables():
    limits = Limits.from_env({"KILL_SWITCH": "1", "DAILY_CAP": "7", "VISITOR_HOURLY_CAP": "3",
                              "ENABLE_SUITE": "0", "TRUST_PROXY_HEADER": "true"})
    assert (limits.kill_switch, limits.daily_cap, limits.visitor_hourly_cap) == (True, 7, 3)
    assert (limits.enable_suite, limits.trust_proxy_header) == (False, True)


def test_defaults_and_bad_values_fall_back_safely():
    limits = Limits.from_env({"DAILY_CAP": "lots", "VISITOR_HOURLY_CAP": "-4"})
    assert limits.kill_switch is False
    assert limits.daily_cap == 500
    assert limits.visitor_hourly_cap == 30
    assert limits.enable_suite is True


def test_visitor_id_uses_the_forwarded_address_only_when_trusted():
    request = SimpleNamespace(client=SimpleNamespace(host="10.0.0.1"),
                              headers={"x-forwarded-for": "203.0.113.9, 10.0.0.1"})
    assert Limits(clock=Clock()).visitor_id(request) == "10.0.0.1"
    assert Limits(trust_proxy_header=True, clock=Clock()).visitor_id(request) == "203.0.113.9"


def test_old_visitors_are_forgotten_so_memory_stays_bounded(monkeypatch):
    import limits as limits_module
    monkeypatch.setattr(limits_module, "MAX_TRACKED_VISITORS", 3)
    clock = Clock()
    limits = Limits(visitor_hourly_cap=10, daily_cap=1000, clock=clock)
    for name in "abcd":
        limits.charge(name, 1)
    clock.now += 2 * HOUR
    limits.charge("e", 1)
    assert set(limits._visitors) == {"e"}


# ---------- through the real endpoints ----------

def test_check_endpoint_refuses_when_the_visitor_cap_is_used(monkeypatch):
    monkeypatch.setattr(app_module, "limits", Limits(visitor_hourly_cap=2))
    monkeypatch.setattr(app_module, "client", FakeClient([reply(GOOD), reply(GOOD)]))
    http = TestClient(app_module.app)

    assert http.post("/api/check", json={"text": "a\n---\nb"}).status_code == 200
    res = http.post("/api/check", json={"text": "c"})
    assert res.status_code == 429
    assert "this hour" in res.json()["detail"]


def test_kill_switch_stops_the_model_being_called(monkeypatch):
    class Boom:
        messages = None

    boom = Boom()
    boom.messages = boom
    boom.create = lambda **kwargs: pytest.fail("the model must not be called")
    monkeypatch.setattr(app_module, "limits", Limits(kill_switch=True))
    monkeypatch.setattr(app_module, "client", boom)
    http = TestClient(app_module.app)

    res = http.post("/api/check", json={"text": "receipt"})
    assert res.status_code == 503
    assert "switched off" in res.json()["detail"]


def test_suite_endpoints_refuse_when_turned_off(monkeypatch):
    monkeypatch.setattr(app_module, "limits", Limits(enable_suite=False))
    http = TestClient(app_module.app)
    assert http.post("/api/suite").status_code == 403
    assert http.post("/api/suite-photos").status_code == 403


def test_a_malformed_request_does_not_use_up_the_allowance(monkeypatch):
    monkeypatch.setattr(app_module, "limits", Limits(visitor_hourly_cap=1))
    monkeypatch.setattr(app_module, "client", FakeClient([reply(GOOD)]))
    http = TestClient(app_module.app)

    assert http.post("/api/check", json={"text": "   "}).status_code == 422
    assert http.post("/api/check", json={"text": "a"}).status_code == 200


def refused_suite(limits):
    with pytest.raises(HTTPException) as info:
        limits.charge_suite()
    return info.value


def test_suite_runs_are_capped_per_day_and_reset_at_midnight_utc():
    clock = Clock()
    limits = Limits(suite_daily_cap=2, clock=clock)
    limits.charge_suite()
    limits.charge_suite()
    error = refused_suite(limits)
    assert error.status_code == 429
    assert "limit of 2 runs" in error.detail

    clock.now += 24 * HOUR
    limits.charge_suite()  # a new day


def test_suite_cap_of_zero_allows_no_runs():
    assert refused_suite(Limits(suite_daily_cap=0, clock=Clock())).status_code == 429


def test_suite_cap_still_obeys_the_kill_switch_and_the_off_switch():
    assert refused_suite(Limits(kill_switch=True)).status_code == 503
    assert refused_suite(Limits(enable_suite=False)).status_code == 403


def test_suite_cap_is_read_from_the_environment():
    assert Limits.from_env({"SUITE_DAILY_CAP": "3"}).suite_daily_cap == 3
    assert Limits.from_env({}).suite_daily_cap == 10
    assert Limits.from_env({"SUITE_DAILY_CAP": "lots"}).suite_daily_cap == 10


def test_suite_endpoint_stops_at_the_daily_cap_and_a_refusal_starts_no_cooldown(monkeypatch):
    monkeypatch.setattr(app_module, "limits", Limits(suite_daily_cap=1))
    monkeypatch.setattr(app_module, "_last_suite_finished", float("-inf"))
    monkeypatch.setattr(app_module, "run_suite", lambda *args, **kwargs: {"ok": True})
    http = TestClient(app_module.app)

    assert http.post("/api/suite").json() == {"ok": True}

    monkeypatch.setattr(app_module, "_last_suite_finished", float("-inf"))  # skip the one-minute wait
    res = http.post("/api/suite")
    assert res.status_code == 429
    assert "limit of 1 runs" in res.json()["detail"]
    assert app_module._last_suite_finished == float("-inf")  # the refused request started no cooldown
    assert app_module._suite_lock.acquire(blocking=False)  # and the lock was released
    app_module._suite_lock.release()