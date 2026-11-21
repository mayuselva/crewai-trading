"""Shared test setup. Tests are offline and free: they never call OpenAI."""

import pytest


@pytest.fixture(autouse=True)
def offline_and_free(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove the OpenAI key and turn off telemetry for every test."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")
    monkeypatch.setenv("CREWAI_TRACING_ENABLED", "false")
