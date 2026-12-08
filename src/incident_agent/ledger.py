import json
from datetime import datetime, timezone

from incident_agent.config import CHANGE_LEDGER

CHANGE_TYPES = {"deploy", "config", "flag"}


def record_change(service: str, kind: str, description: str, when: datetime | None = None) -> dict:
    if kind not in CHANGE_TYPES:
        raise ValueError(f"unknown change type '{kind}', use one of {sorted(CHANGE_TYPES)}")

    when = when or datetime.now(timezone.utc)
    event = {
        "service": service,
        "type": kind,
        "description": description,
        "changed_at": when.isoformat(),
    }
    CHANGE_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with CHANGE_LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event) + "\n")
    return event


def read_changes(service: str) -> list[dict]:
    if not CHANGE_LEDGER.exists():
        return []

    events = []
    for line in CHANGE_LEDGER.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("service") == service and "changed_at" in event:
            events.append(event)

    events.sort(key=lambda e: datetime.fromisoformat(e["changed_at"]), reverse=True)
    return events


def clear_changes() -> None:
    CHANGE_LEDGER.unlink(missing_ok=True)