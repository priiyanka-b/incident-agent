import json
import re
import time
from collections import Counter
from datetime import datetime, timezone

import requests
from langchain_core.tools import tool

from incident_agent.config import LOKI_URL, PROMETHEUS_URL
from incident_agent.ledger import read_changes
from incident_agent.memory import find_similar

SERVICE_NAME = re.compile(r"^[a-z0-9_-]+$")
LOG_LEVELS = {"ERROR", "WARNING", "INFO"}
MAX_LOG_LINES = 200
MAX_DISTINCT_MESSAGES = 5


def _prom_query(promql: str) -> list:
    response = requests.get(
        f"{PROMETHEUS_URL}/api/v1/query",
        params={"query": promql},
        timeout=10,
    )
    response.raise_for_status()
    body = response.json()
    if body["status"] != "success":
        raise RuntimeError(body.get("error", "query failed"))
    return body["data"]["result"]


@tool
def get_error_rate(service: str) -> str:
    """Get the current HTTP error rate (share of 5xx responses) for a service,
    measured over the last 1 minute.

    Use this to check whether a service is failing and how badly.
    The service name is lowercase, for example 'checkout'.
    If there was no traffic in the last minute, the error rate cannot be computed.
    """
    if not SERVICE_NAME.match(service):
        return f"invalid service name '{service}': use lowercase letters, digits, - or _"

    errors_query = f'sum(rate(http_requests_total{{service="{service}",status=~"5.."}}[1m]))'
    total_query = f'sum(rate(http_requests_total{{service="{service}"}}[1m]))'

    try:
        errors_result = _prom_query(errors_query)
        total_result = _prom_query(total_query)
    except requests.RequestException as exc:
        return f"could not reach Prometheus: {exc}"
    except RuntimeError as exc:
        return f"Prometheus query failed: {exc}"

    if not total_result:
        return f"no request data found for service '{service}' (unknown service or no metrics yet)"

    total_rps = float(total_result[0]["value"][1])
    if total_rps == 0:
        return f"{service} received no requests in the last minute, so the error rate cannot be computed"

    errors_rps = float(errors_result[0]["value"][1]) if errors_result else 0.0
    ratio = errors_rps / total_rps
    return (
        f"{service}: {ratio:.1%} of requests returned HTTP 5xx over the last 1 minute "
        f"({total_rps:.2f} requests/second total)"
    )


@tool
def search_logs(service: str, level: str = "ERROR", minutes: int = 5) -> str:
    """Search recent application logs for a service and summarize the distinct messages.

    Use this to find out WHAT is failing: error messages, exceptions, failure reasons.
    service: lowercase service name, for example 'checkout'.
    level: ERROR, WARNING or INFO. Start with ERROR.
    minutes: how far back to search, from 1 to 60.
    """
    if not SERVICE_NAME.match(service):
        return f"invalid service name '{service}': use lowercase letters, digits, - or _"

    level = level.upper()
    if level not in LOG_LEVELS:
        return f"invalid level '{level}': use one of {sorted(LOG_LEVELS)}"

    minutes = max(1, min(minutes, 60))
    end_ns = time.time_ns()
    start_ns = end_ns - minutes * 60 * 1_000_000_000
    query = f'{{service="{service}"}} | json | level="{level}"'

    try:
        response = requests.get(
            f"{LOKI_URL}/loki/api/v1/query_range",
            params={
                "query": query,
                "start": start_ns,
                "end": end_ns,
                "limit": MAX_LOG_LINES,
                "direction": "backward",
            },
            timeout=10,
        )
        response.raise_for_status()
        streams = response.json()["data"]["result"]
    except requests.RequestException as exc:
        return f"could not reach Loki: {exc}"
    except (KeyError, ValueError) as exc:
        return f"unexpected response from Loki: {exc}"

    entries = [(int(ts), line) for stream in streams for ts, line in stream["values"]]
    if not entries:
        return f"no {level} log lines for service '{service}' in the last {minutes} minutes"

    counts: Counter = Counter()
    last_seen: dict[str, int] = {}
    first_seen: dict[str, int] = {}
    for ts, raw in entries:
        try:
            parsed = json.loads(raw)
            message = parsed.get("message", raw) if isinstance(parsed, dict) else raw
        except ValueError:
            message = raw
        counts[message] += 1
        last_seen[message] = max(last_seen.get(message, 0), ts)
        first_seen[message] = min(first_seen.get(message, ts), ts)

    total = len(entries)
    capped = "+" if total >= MAX_LOG_LINES else ""
    header = f"{total}{capped} {level} log lines for '{service}' in the last {minutes} minutes. Distinct messages:"
    rows = []
    for message, count in counts.most_common(MAX_DISTINCT_MESSAGES):
        first = datetime.fromtimestamp(first_seen[message] / 1e9, tz=timezone.utc).strftime("%H:%M:%S")
        last = datetime.fromtimestamp(last_seen[message] / 1e9, tz=timezone.utc).strftime("%H:%M:%S")
        rows.append(f"- {count}x '{message}' (first seen {first} UTC, last seen {last} UTC)")
    return "\n".join([header, *rows])


def _ago(when: datetime) -> str:
    seconds = int((datetime.now(timezone.utc) - when).total_seconds())
    if seconds < 90:
        return f"{seconds} seconds ago"
    minutes = seconds // 60
    if minutes < 90:
        return f"{minutes} minutes ago"
    hours = minutes // 60
    if hours < 48:
        return f"{hours} hours ago"
    return f"{hours // 24} days ago"


@tool
def get_recent_changes(service: str, limit: int = 5) -> str:
    """List recent changes to a service, newest first, with how long ago each happened.

    Changes include code deploys, configuration changes and feature flag flips.
    Use this to check whether a change could explain a problem.
    A change is only a suspect if it happened shortly BEFORE the problem started:
    compare its time with when the errors first appeared in the logs.
    service: lowercase service name, for example 'checkout'.
    limit: how many changes to return, from 1 to 10.
    """
    if not SERVICE_NAME.match(service):
        return f"invalid service name '{service}': use lowercase letters, digits, - or _"

    limit = max(1, min(limit, 10))
    events = read_changes(service)
    if not events:
        return f"no changes recorded for service '{service}'"

    parts = []
    for event in events[:limit]:
        when = datetime.fromisoformat(event["changed_at"])
        parts.append(
            f"[{event['type']}] {event['description']} - {_ago(when)} ({when:%Y-%m-%d %H:%M:%S} UTC)"
        )
    return f"{service} recent changes, newest first: " + "; ".join(parts)


@tool
def search_past_incidents(query: str) -> str:
    """Search the memory of past resolved incidents for similar situations.
    query: a short description of the symptoms, e.g. 'checkout 5xx errors after a deploy'.
    Past incidents are hints about what happened before, not evidence about this incident:
    always confirm with the other tools."""
    if not query.strip() or len(query) > 300:
        return "query must be a short, non-empty description of the symptoms"
    try:
        matches = find_similar(query, k=2)
    except Exception as exc:
        return f"incident memory is unavailable: {exc}"
    if not matches:
        return "no past incidents stored yet"
    lines = ["Similar past incidents (most similar first):"]
    for doc, score in matches:
        meta = doc.metadata
        lines.append(
            f"- (similarity {score:.2f}, {meta.get('saved_at', 'unknown date')}) "
            f"{doc.page_content} | fix applied: {meta.get('action', 'unknown')}"
        )
    return "\n".join(lines)


ALL_TOOLS = [get_error_rate, search_logs, get_recent_changes, search_past_incidents]