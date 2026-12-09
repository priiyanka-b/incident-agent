"""The simulator: controls the demo checkout app (deploys, faults, traffic).

This is NOT part of the agent. It exists so that scenarios and mitigations
have real effects on a real running service.
"""
import json
import os
import subprocess
import time
from pathlib import Path

import requests

from incident_agent.ledger import clear_changes

APP_URL = "http://localhost:8000"
ROOT = Path(__file__).resolve().parents[2]
BASELINE_VERSION = "v2.13.2"

# Remembers which fault is active and what really fixes it, so that recreating
# the container (a deploy) only clears faults that a rollback should clear.
SIM_STATE = ROOT / "data" / "sim_fault.json"


def wait_until_healthy(timeout: int = 60) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if requests.get(f"{APP_URL}/health", timeout=2).ok:
                return
        except requests.RequestException:
            pass
        time.sleep(1)
    raise RuntimeError("checkout did not become healthy in time")


def _post_fault(body: dict) -> None:
    requests.post(f"{APP_URL}/admin/fault", json=body, timeout=5).raise_for_status()


def deploy_version(version: str) -> None:
    env = {**os.environ, "APP_VERSION": version}
    subprocess.run(
        ["docker", "compose", "up", "-d", "--force-recreate", "checkout"],
        cwd=ROOT,
        env=env,
        check=True,
    )
    wait_until_healthy()

    # The new container starts healthy. Re-apply the fault unless this deploy
    # is exactly the fix for it (a rollback of a fault that a rollback fixes).
    if not SIM_STATE.exists():
        return
    state = json.loads(SIM_STATE.read_text(encoding="utf-8"))
    if state["fixed_by"] == "rollback" and version == BASELINE_VERSION:
        SIM_STATE.unlink()
    else:
        _post_fault(state["fault"])


def set_fault(
    error_rate: float = 0.0,
    error_message: str = "upstream payment gateway timeout",
    latency_ms: int = 0,
    fixed_by: str = "nothing",
) -> None:
    """fixed_by: 'rollback', 'config_revert' or 'nothing' (e.g. an external outage)."""
    body = {"error_rate": error_rate, "error_message": error_message, "latency_ms": latency_ms}
    _post_fault(body)
    if error_rate > 0 or latency_ms > 0:
        SIM_STATE.parent.mkdir(parents=True, exist_ok=True)
        SIM_STATE.write_text(json.dumps({"fault": body, "fixed_by": fixed_by}), encoding="utf-8")
    else:
        SIM_STATE.unlink(missing_ok=True)


def revert_config_fault() -> bool:
    """Simulate reverting a config change. Only helps if the fault came from config."""
    if not SIM_STATE.exists():
        return False
    state = json.loads(SIM_STATE.read_text(encoding="utf-8"))
    if state["fixed_by"] != "config_revert":
        return False
    set_fault(error_rate=0.0)
    return True


def send_traffic(seconds: int, per_second: float = 2.0) -> None:
    end = time.time() + seconds
    interval = 1 / per_second
    while time.time() < end:
        try:
            requests.get(f"{APP_URL}/checkout", timeout=5)
        except requests.RequestException:
            pass
        time.sleep(interval)


def reset_environment() -> None:
    clear_changes()
    SIM_STATE.unlink(missing_ok=True)
    deploy_version(BASELINE_VERSION)
