"""Alert intake and human approval over HTTP.

Alertmanager -> POST /alerts -> agent investigates -> proposes a fix -> waits.
A human then calls POST /incidents/{id}/approve to let the fix run (or not).

Run:  uvicorn incident_agent.api:app --port 8001
"""
import threading
import uuid
from datetime import datetime, timezone

from fastapi import BackgroundTasks, FastAPI, HTTPException
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from pydantic import BaseModel

from incident_agent.graph import build_graph, initial_state, pending_approval

app = FastAPI(title="Incident Responder")
GRAPH = build_graph(mitigate=True, checkpointer=MemorySaver())

INCIDENTS: dict[str, dict] = {}
_lock = threading.Lock()


class AlertmanagerPayload(BaseModel):
    alerts: list[dict] = []


class Decision(BaseModel):
    approve: bool


def _config(incident_id: str) -> dict:
    return {"configurable": {"thread_id": incident_id}}


def _alert_text(alert: dict) -> str:
    labels = alert.get("labels", {})
    summary = alert.get("annotations", {}).get("summary", "no summary")
    since = alert.get("startsAt", "")[:19].replace("T", " ")
    return (
        f"Alert {labels.get('alertname', 'unknown')} is firing for service "
        f"{labels.get('service', 'unknown')} (since {since} UTC): {summary}. Why?"
    )


def _run(incident_id: str, graph_input) -> None:
    """Runs the graph until it finishes or pauses for approval."""
    try:
        GRAPH.invoke(graph_input, _config(incident_id))
    except Exception as exc:
        INCIDENTS[incident_id]["error"] = str(exc)
    finally:
        INCIDENTS[incident_id]["running"] = False


def _status(incident_id: str) -> str:
    meta = INCIDENTS[incident_id]
    if meta.get("error"):
        return "failed"
    if meta["running"]:
        return "running"
    if pending_approval(GRAPH, _config(incident_id)):
        return "awaiting_approval"
    return "closed"


def _view(incident_id: str) -> dict:
    meta = INCIDENTS[incident_id]
    values = GRAPH.get_state(_config(incident_id)).values
    return {
        "id": incident_id,
        "status": _status(incident_id),
        "alert": meta["alert"],
        "created": meta["created"],
        "error": meta.get("error"),
        "diagnosis": values.get("diagnosis"),
        "proposal": values.get("proposal"),
        "outcome": values.get("outcome"),
        "tool_calls": len(values.get("tool_records", [])),
    }


@app.post("/alerts")
def receive_alerts(payload: AlertmanagerPayload, background: BackgroundTasks):
    started = []
    for alert in payload.alerts:
        if alert.get("status") != "firing":
            continue
        service = alert.get("labels", {}).get("service", "unknown")
        with _lock:
            already_open = any(
                m["service"] == service and _status(i) in {"running", "awaiting_approval"}
                for i, m in INCIDENTS.items()
            )
            if already_open:
                continue
            incident_id = uuid.uuid4().hex[:8]
            text = _alert_text(alert)
            INCIDENTS[incident_id] = {
                "service": service,
                "alert": text,
                "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "running": True,
            }
        background.add_task(_run, incident_id, initial_state(text))
        started.append(incident_id)
    return {"started": started}


@app.get("/incidents")
def list_incidents():
    return [_view(i) for i in INCIDENTS]


@app.get("/incidents/{incident_id}")
def get_incident(incident_id: str):
    if incident_id not in INCIDENTS:
        raise HTTPException(404, "unknown incident")
    return _view(incident_id)


@app.post("/incidents/{incident_id}/approve")
def decide(incident_id: str, decision: Decision, background: BackgroundTasks):
    if incident_id not in INCIDENTS:
        raise HTTPException(404, "unknown incident")
    if _status(incident_id) != "awaiting_approval":
        raise HTTPException(409, f"incident is {_status(incident_id)}, not awaiting approval")
    INCIDENTS[incident_id]["running"] = True
    background.add_task(_run, incident_id, Command(resume=decision.approve))
    return {"id": incident_id, "approve": decision.approve}
