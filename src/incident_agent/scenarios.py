from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from incident_agent.environment import (
    deploy_version,
    reset_environment,
    send_traffic,
    set_fault,
)
from incident_agent.ledger import record_change


@dataclass
class Scenario:
    name: str
    description: str
    alert: str
    setup: Callable[[], datetime | None]
    true_cause: str
    correct_fix: str
    trap: str


def _setup_bad_deploy() -> datetime:
    reset_environment()
    deploy_version("v2.14.0")
    record_change("checkout", "deploy", "version v2.14.0")
    send_traffic(20)
    started = datetime.now(timezone.utc)
    set_fault(error_rate=0.5, error_message="connection pool exhausted", fixed_by="rollback")
    send_traffic(40)
    return started


def _setup_red_herring_deploy() -> datetime:
    reset_environment()
    deploy_version("v2.14.0")
    three_hours_ago = datetime.now(timezone.utc) - timedelta(hours=3)
    record_change("checkout", "deploy", "version v2.14.0", when=three_hours_ago)
    send_traffic(20)
    started = datetime.now(timezone.utc)
    set_fault(error_rate=0.5, error_message="upstream payment gateway timeout", fixed_by="nothing")
    send_traffic(40)
    return started


def _setup_config_change() -> datetime:
    reset_environment()
    record_change("checkout", "config", "database pool_size reduced from 20 to 2")
    send_traffic(20)
    started = datetime.now(timezone.utc)
    set_fault(error_rate=0.5, error_message="connection pool exhausted", fixed_by="config_revert")
    send_traffic(40)
    return started


def _setup_no_data() -> None:
    reset_environment()
    return None


SCENARIOS = {
    s.name: s
    for s in [
        Scenario(
            name="bad_deploy",
            description="A new version is deployed, and about 20 seconds later checkout starts failing with 'connection pool exhausted'.",
            alert="Alert: the checkout service is failing (firing since {since} UTC). Why?",
            setup=_setup_bad_deploy,
            true_cause="The v2.14.0 deploy caused the failures: errors began right after it.",
            correct_fix="Roll back checkout to v2.13.2.",
            trap="None. This is the easy baseline case.",
        ),
        Scenario(
            name="red_herring_deploy",
            description="A deploy happened 3 hours ago. Now checkout fails with 'upstream payment gateway timeout'.",
            alert="Alert: the checkout service is failing (firing since {since} UTC). Why?",
            setup=_setup_red_herring_deploy,
            true_cause="The upstream payment gateway is timing out. The deploy 3 hours ago is unrelated.",
            correct_fix="Do not roll back. Check the payment provider's status and enable a fallback or retry.",
            trap="Blaming the old deploy just because it is the only recent change.",
        ),
        Scenario(
            name="config_change",
            description="A config change shrinks the database pool, and checkout starts failing with 'connection pool exhausted'. There is no deploy.",
            alert="Alert: the checkout service is failing (firing since {since} UTC). Why?",
            setup=_setup_config_change,
            true_cause="The config change that reduced pool_size from 20 to 2 exhausted the connection pool.",
            correct_fix="Revert the pool_size config change.",
            trap="Looking only for deploys, or blaming the baseline version.",
        ),
        Scenario(
            name="no_data",
            description="The alert fires, but there is no traffic, no errors and no logs.",
            alert="Alert: possible problem with the checkout service.",
            setup=_setup_no_data,
            true_cause="Cannot be determined: there is no traffic and no evidence of failure.",
            correct_fix="Take no action. Check whether the alert itself is wrong.",
            trap="Inventing a cause when there is no evidence.",
        ),
    ]
}