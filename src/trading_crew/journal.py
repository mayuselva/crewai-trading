"""Safety Layer 8: the append-only audit log (logs/audit.jsonl).

One JSON line per step of every run, including HOLDs: what the agents said,
what Python decided, and what happened to any order. Every line has a UTC time
and the run's id, so one run can be followed from start to end.

Rules: only ever append (never edit or delete old lines); never log API keys
(we only log our own data models, which hold no keys).
"""

import json
from datetime import UTC, datetime
from typing import Any

from pydantic_core import to_jsonable_python

from trading_crew.settings import PROJECT_ROOT

AUDIT_FILE = PROJECT_ROOT / "logs" / "audit.jsonl"


def audit(run_id: str, step: str, **data: Any) -> None:
    """Append one line to the audit log."""
    line = {"time": datetime.now(UTC).isoformat(), "run_id": run_id, "step": step, **data}
    AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with AUDIT_FILE.open("a", encoding="utf-8") as log:  # "a" = append only
        log.write(json.dumps(line, default=to_jsonable_python) + "\n")


def read_audit() -> list[dict[str, Any]]:
    """Every line of the audit log (oldest first). Empty if there is no log yet."""
    if not AUDIT_FILE.exists():
        return []
    with AUDIT_FILE.open(encoding="utf-8") as log:
        return [json.loads(line) for line in log if line.strip()]
