import pytest

import app as app_module
from limits import Limits


@pytest.fixture(autouse=True)
def fresh_limits(monkeypatch):
    """Every test starts with fresh counters, so tests cannot use up each other's allowance."""
    monkeypatch.setattr(app_module, "limits", Limits())