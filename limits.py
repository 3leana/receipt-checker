"""Safeguards for a public site. Every limit is set with an environment variable, so it can be
changed without touching the code.

    KILL_SWITCH=1        turn off every model call (the page shows a plain message)
    DAILY_CAP=500        most receipts read per day, across all visitors (resets at midnight UTC)
    VISITOR_HOURLY_CAP=30  most receipts one visitor can have read in any rolling hour
    ENABLE_SUITE=0       turn off the test suite buttons (they cost 43 model calls per run)
    SUITE_DAILY_CAP=10   most test suite runs per day, across all visitors (resets at midnight UTC)
    TRUST_PROXY_HEADER=1 identify visitors by X-Forwarded-For (only behind a proxy you control)

One receipt is one model call, so the caps count receipts, not requests. A receipt is counted
before the model is called, so a failed call still counts. That keeps the worst case predictable.

The counters live in memory. That is exact for one server process. A cloud function can run
several copies at once, each with its own counters, so the hard backstops there are the prepaid
credit with no auto-reload, the budget alert and the kill switch.
"""
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone

from fastapi import HTTPException

HOUR = 3600
MAX_TRACKED_VISITORS = 5000


def _flag(value):
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _number(value, default):
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return number if number >= 0 else default


class Limits:
    def __init__(self, kill_switch=False, daily_cap=500, visitor_hourly_cap=30,
                 enable_suite=True, trust_proxy_header=False, suite_daily_cap=10, clock=time.time):
        self.kill_switch = kill_switch
        self.daily_cap = daily_cap
        self.visitor_hourly_cap = visitor_hourly_cap
        self.enable_suite = enable_suite
        self.trust_proxy_header = trust_proxy_header
        self.suite_daily_cap = suite_daily_cap
        self._clock = clock
        self._lock = threading.Lock()
        self._day = None
        self._day_count = 0
        self._suite_day = None
        self._suite_count = 0
        self._visitors = {}  # visitor id -> deque of (time, receipts)

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        return cls(
            kill_switch=_flag(env.get("KILL_SWITCH", "0")),
            daily_cap=_number(env.get("DAILY_CAP"), 500),
            visitor_hourly_cap=_number(env.get("VISITOR_HOURLY_CAP"), 30),
            enable_suite=_flag(env.get("ENABLE_SUITE", "1")),
            trust_proxy_header=_flag(env.get("TRUST_PROXY_HEADER", "0")),
            suite_daily_cap=_number(env.get("SUITE_DAILY_CAP"), 10),
        )

    def visitor_id(self, request):
        if self.trust_proxy_header:
            forwarded = request.headers.get("x-forwarded-for", "")
            first = forwarded.split(",")[0].strip()
            if first:
                return first
        return request.client.host if request.client else "unknown"

    def require_suite(self):
        if self.kill_switch:
            raise HTTPException(status_code=503, detail="This demo is switched off right now.")
        if not self.enable_suite:
            raise HTTPException(status_code=403, detail="The test suite is turned off on this site. Run it on your own computer.")

    def charge_suite(self):
        """Count one test suite run for today, or refuse. Call just before the run starts."""
        self.require_suite()
        today = datetime.fromtimestamp(self._clock(), timezone.utc).strftime("%Y-%m-%d")
        with self._lock:
            if today != self._suite_day:
                self._suite_day, self._suite_count = today, 0
            if self._suite_count >= self.suite_daily_cap:
                raise HTTPException(
                    status_code=429,
                    detail=f"The test suite has reached its limit of {self.suite_daily_cap} runs for today. Please come back tomorrow.",
                )
            self._suite_count += 1

    def charge(self, visitor, receipts):
        """Count this many receipts for this visitor, or refuse. Call before reading anything."""
        if self.kill_switch:
            raise HTTPException(status_code=503, detail="This demo is switched off right now.")
        now = self._clock()
        today = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
        with self._lock:
            if today != self._day:
                self._day, self._day_count = today, 0
            if self._day_count + receipts > self.daily_cap:
                raise HTTPException(status_code=503, detail="The demo has reached its limit for today. Please come back tomorrow.")

            recent = self._visitors.setdefault(visitor, deque())
            while recent and now - recent[0][0] >= HOUR:
                recent.popleft()
            used = sum(count for _, count in recent)
            if used + receipts > self.visitor_hourly_cap:
                raise HTTPException(
                    status_code=429,
                    detail=f"You have used your {self.visitor_hourly_cap} receipts for this hour. Please try again later.",
                )

            recent.append((now, receipts))
            self._day_count += receipts
            self._sweep(now)

    def _sweep(self, now):
        """Forget visitors with nothing recent, so the table cannot grow without bound."""
        if len(self._visitors) <= MAX_TRACKED_VISITORS:
            return
        for visitor in [v for v, recent in self._visitors.items() if not recent or now - recent[-1][0] >= HOUR]:
            del self._visitors[visitor]