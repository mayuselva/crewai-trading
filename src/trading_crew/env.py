"""Load the .env file and set privacy-friendly defaults."""

import os

from dotenv import load_dotenv

from trading_crew.settings import PROJECT_ROOT


def load_env() -> None:
    """Load keys from .env and turn off CrewAI's anonymous telemetry and tracing.

    Values already set in the real environment (or in .env) win over these defaults.
    """
    load_dotenv(PROJECT_ROOT / ".env")
    os.environ.setdefault("OTEL_SDK_DISABLED", "true")
    os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
