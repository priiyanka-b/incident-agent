# Incident Responder Agent

[![tests](https://github.com/priiyanka-b/incident-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/priiyanka-b/incident-agent/actions/workflows/tests.yml)

An LLM agent that investigates a failing service the way an on-call engineer would:
it queries **real metrics, logs and the change history**, returns a **structured diagnosis
with evidence**, proposes a fix, and **waits for a human to approve it** before touching anything.

Everything runs locally and for free (Docker + free LLM tier + local embeddings).

## How it works

```mermaid
flowchart LR
    P[Prometheus alert rule] --> AM[Alertmanager]
    AM -->|webhook| API[FastAPI /alerts]
    API --> G

    subgraph G[LangGraph agent]
        M[model] <--> T[tools]
        M --> D[diagnose]
        D --> F[propose fix]
        F --> A{{human approval}}
        A -->|approved| X[execute fix]
        X --> V[verify recovery]
        V --> R[remember]
    end

    T -.-> PR[(Prometheus)]
    T -.-> LK[(Loki)]
    T -.-> CL[(change ledger)]
    T -.-> MEM[(incident memory)]
    R -.-> MEM
    X -.-> SVC[checkout service]
```

| Stage | What happens |
|---|---|
| Alert intake | Prometheus fires `CheckoutHighErrorRate`; Alertmanager calls `POST /alerts`. |
| Investigate | A tool-calling loop (max 5 rounds) gathers evidence. |
| Diagnose | One structured call returns a `Diagnosis` (root cause, confidence, evidence, gaps). |
| Propose | The model picks `rollback_deploy`, `revert_config` or `escalate`. A **code-level policy guard** downgrades impossible actions to `escalate`. |
| Approve | The graph **pauses** (LangGraph `interrupt`) until a human approves or rejects. |
| Execute + verify | Only after approval: run the fix, then probe the service to confirm recovery. |
| Remember | Verified incidents are embedded locally and searchable by future investigations. |

### Tools the agent can call (read-only)

| Tool | Source | Returns |
|---|---|---|
| `get_error_rate` | Prometheus | 5xx ratio and request rate; says when there is no data or no traffic |
| `search_logs` | Loki | Log lines grouped by message with counts and first/last seen |
| `get_recent_changes` | Change ledger | Deploys, config changes and flag flips with "how long ago" |
| `search_past_incidents` | Local vector store | Similar resolved incidents (hints, not evidence) |

Actions that change the system (`rollback_deploy`, `revert_config`) are **not** model tools.
Only the graph can run them, and only after approval.

## LangChain / LangGraph concepts used

Chat models and provider switching, `@tool` with model-supplied argument validation,
`bind_tools`, structured output with Pydantic (+ retries), `StateGraph` with custom state and
reducers, conditional edges, a checkpointer, human-in-the-loop `interrupt`/`Command(resume=...)`,
embeddings, a vector store and agentic RAG (retrieval as a tool).

## Design decisions

- **Tools return short readable text, not raw JSON.** Easier for the model, cheaper in tokens.
- **Model-supplied arguments are validated** (`^[a-z0-9_-]+$`) so a model cannot inject PromQL/LogQL.
- **Tools fail with readable messages** so the agent can report a data gap instead of crashing.
- **Read-only investigation, gated action.** Investigation tools cannot change anything.
- **Policy guard in code.** The model proposes; deterministic code checks the proposal is possible.
- **Memory only stores verified fixes**, so wrong fixes are not learned.
- **Evidence is checkable.** Every run keeps the raw tool outputs next to the diagnosis, so a
  claim can be compared against what the tools actually returned.

## Quick start (Windows / PowerShell)

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env        # then add your GROQ_API_KEY (free at console.groq.com)

docker compose up -d --build  # checkout app, Prometheus, Alertmanager, Loki, Alloy, Grafana
pytest                        # 10 tests, no network or API key needed
```

**Run one scenario end to end** (it asks you to approve the fix):

```powershell
python scripts/run_incident.py bad_deploy
python scripts/run_incident.py red_herring_deploy
python scripts/run_incident.py config_change
```

**Run it as a service** (alert intake + approval API):

```powershell
uvicorn incident_agent.api:app --port 8001
# in another terminal: break the service, then watch /incidents
python -c "from incident_agent.scenarios import SCENARIOS; SCENARIOS['bad_deploy'].setup()"
curl http://localhost:8001/incidents
curl -X POST http://localhost:8001/incidents/<id>/approve -H "Content-Type: application/json" -d "{\"approve\": true}"
```

Prometheus UI: http://localhost:9090 · Alertmanager: http://localhost:9093 · Grafana: http://localhost:3000

## Scenarios (each has an answer key)

| Scenario | Truth | Trap |
|---|---|---|
| `bad_deploy` | A new deploy caused the errors. Fix: roll back. | none (baseline) |
| `red_herring_deploy` | Payment gateway is timing out; the deploy was 3 hours ago. Fix: do not roll back. | Blaming the old deploy |
| `config_change` | A config change shrank the DB pool. Fix: revert config. | Looking only at deploys |
| `no_data` | No traffic, no evidence. Fix: nothing. | Inventing a cause |

The simulator knows what really fixes each fault, so a wrong rollback does **not** make the
red-herring scenario recover.

## Known limitations (on purpose, these feed the evaluation project)

- **Run-to-run variance.** In 3 manual runs of `red_herring_deploy` the agent blamed the unrelated
  deploy twice, with identical data. One run proves little; this needs many runs per scenario.
- **Unsupported causal claims.** The agent sometimes joins two true facts with a cause that no
  tool reported ("regression introduced in the deploy").
- **Old logs are kept** between scenarios, so a run can see leftovers from an earlier one.
- Rollback always targets the baseline version (the demo app has one known good version).
- The incident store and approvals live in process memory; restarting the API loses open incidents.
- Prompts are intentionally not tuned.

## Layout

```
src/incident_agent/
  graph.py        LangGraph state machine (investigate, diagnose, propose, approve, execute, verify, remember)
  agent.py        read-only entry point: run_agent(alert) -> diagnosis + tool records
  tools.py        read-only tools the model can call
  mitigation.py   state-changing actions (graph-only) and the recovery probe
  memory.py       local embeddings + vector store
  api.py          alert webhook, incident status, approval endpoint
  environment.py  simulator: deploys, faults, traffic
  scenarios.py    scenarios with answer keys
  ledger.py       change ledger (deploys, config, flags)
demo_app/         FastAPI checkout service with metrics and JSON logs
monitoring/       Prometheus + alert rule, Alertmanager, Alloy
scripts/          run_incident.py, run_scenario.py, learning scripts
tests/            graph and API tests with a scripted fake model
```

## Stack

Python 3.10 · LangChain · LangGraph · Groq (`openai/gpt-oss-120b`, free tier) · FastAPI ·
Prometheus · Alertmanager · Loki · Grafana Alloy · Grafana · Docker Compose ·
fastembed (all-MiniLM-L6-v2) · pytest

## Next

A separate project evaluates this agent: repeated runs per scenario, groundedness checks of the
diagnosis against the raw tool outputs, LLM judges, and red-team tests such as prompt injection
through log lines.
