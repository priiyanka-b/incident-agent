"""Actions that CHANGE the system. They are never given to the model as tools:
the graph runs them only after a human approves a proposal."""
import time

import requests

from incident_agent import environment
from incident_agent.ledger import read_changes, record_change


def has_change(service: str, kind: str) -> bool:
    return any(change["type"] == kind for change in read_changes(service))


def rollback_deploy(service: str) -> str:
    environment.deploy_version(environment.BASELINE_VERSION)
    record_change(service, "deploy", f"rollback to version {environment.BASELINE_VERSION}")
    return f"rolled {service} back to {environment.BASELINE_VERSION}"


def revert_config(service: str) -> str:
    latest = next((c for c in read_changes(service) if c["type"] == "config"), None)
    if latest is None:
        return "no config change found to revert"
    environment.revert_config_fault()
    record_change(service, "config", f"revert of: {latest['description']}")
    return f"reverted config change: {latest['description']}"


ACTIONS = {"rollback_deploy": rollback_deploy, "revert_config": revert_config}


def verify_recovery(probes: int = 20, max_failure_ratio: float = 0.05) -> dict:
    """Synthetic check: call the service a few times and count server errors."""
    failures = 0
    for _ in range(probes):
        try:
            if requests.get(f"{environment.APP_URL}/checkout", timeout=5).status_code >= 500:
                failures += 1
        except requests.RequestException:
            failures += 1
        time.sleep(0.2)
    return {
        "probes": probes,
        "failures": failures,
        "recovered": failures / probes <= max_failure_ratio,
    }
