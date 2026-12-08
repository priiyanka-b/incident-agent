import os
import subprocess
import time
from pathlib import Path

import requests

from incident_agent.ledger import clear_changes

APP_URL = "http://localhost:8000"
ROOT = Path(__file__).resolve().parents[2]
BASELINE_VERSION = "v2.13.2"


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


def deploy_version(version: str) -> None:
    env = {**os.environ, "APP_VERSION": version}
    subprocess.run(
        ["docker", "compose", "up", "-d", "--force-recreate", "checkout"],
        cwd=ROOT,
        env=env,
        check=True,
    )
    wait_until_healthy()


def set_fault(
    error_rate: float = 0.0,
    error_message: str = "upstream payment gateway timeout",
    latency_ms: int = 0,
) -> None:
    body = {"error_rate": error_rate, "error_message": error_message, "latency_ms": latency_ms}
    requests.post(f"{APP_URL}/admin/fault", json=body, timeout=5).raise_for_status()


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
    deploy_version(BASELINE_VERSION)