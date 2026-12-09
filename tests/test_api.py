from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from incident_agent import ledger

ALERTMANAGER_PAYLOAD = {
    "alerts": [
        {
            "status": "firing",
            "labels": {"alertname": "CheckoutHighErrorRate", "service": "checkout"},
            "annotations": {"summary": "checkout is returning more than 5% HTTP 5xx"},
            "startsAt": "2026-12-09T10:00:00.123456789Z",
        }
    ]
}


def test_alert_to_approval_to_closed(env):
    from incident_agent.api import app

    ledger.record_change("checkout", "deploy", "version v2.14.0")
    env.use_llm([AIMessage(content="done")])
    client = TestClient(app)

    started = client.post("/alerts", json=ALERTMANAGER_PAYLOAD).json()["started"]
    assert len(started) == 1
    incident = client.get(f"/incidents/{started[0]}").json()
    assert incident["status"] == "awaiting_approval"
    assert "since 2026-12-09 10:00:00 UTC" in incident["alert"]
    assert incident["proposal"]["action"] == "rollback_deploy"

    # a repeat alert for the same service does not start a second incident
    assert client.post("/alerts", json=ALERTMANAGER_PAYLOAD).json()["started"] == []

    assert client.post(f"/incidents/{started[0]}/approve", json={"approve": True}).status_code == 200
    incident = client.get(f"/incidents/{started[0]}").json()
    assert incident["status"] == "closed"
    assert "Recovery verified" in incident["outcome"]

    # cannot approve twice
    assert client.post(f"/incidents/{started[0]}/approve", json={"approve": True}).status_code == 409
    assert client.get("/incidents/nope").status_code == 404
