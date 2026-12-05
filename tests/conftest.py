import pytest


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
