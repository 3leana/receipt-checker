import pytest

import app as app_module
from limits import Limits


@pytest.fixture(autouse=True)
def fresh_limits(monkeypatch):
    """Every test starts with fresh counters, so tests cannot use up each other's allowance."""
    monkeypatch.setattr(app_module, "limits", Limits())


@pytest.fixture(autouse=True)
def one_at_a_time(monkeypatch):
    """Fake models hand out replies in order, so tests read one receipt at a time."""
    monkeypatch.setattr(app_module, "MODEL_WORKERS", 1)