"""The incident responder as a LangGraph state machine.

START -> model <-> tools -> diagnose -> propose_fix -> approval (human) -> execute_fix
      -> verify -> remember -> END

`build_graph(mitigate=False)` stops after `diagnose`: that is the read-only
investigation the evaluation harness calls through `run_agent`.
"""
import operator
from functools import lru_cache
from typing import Annotated

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.types import interrupt

from incident_agent import mitigation
from incident_agent.config import get_groq_model
from incident_agent.ledger import read_changes
from incident_agent.memory import remember_incident
from incident_agent.schemas import Diagnosis, Mitigation
from incident_agent.tools import ALL_TOOLS

MAX_ROUNDS = 5
SERVICE = "checkout"

SYSTEM_PROMPT = (
    "You are an SRE assistant that investigates production incidents. "
    "Use the tools to gather evidence. Do not assume facts that no tool has returned."
)


class IncidentState(MessagesState):
    alert: str
    rounds: int
    tool_records: Annotated[list[dict], operator.add]
    diagnosis: dict | None
    proposal: dict | None
    decision: str | None
    verification: dict | None
    outcome: str | None


@lru_cache(maxsize=1)
def _llm():
    return get_groq_model()


TOOLS_BY_NAME = {t.name: t for t in ALL_TOOLS}


def _structured(schema, messages):
    """Ask for a Pydantic object. Retry: models sometimes break the format."""
    model = _llm().with_structured_output(schema, method="json_schema")
    last_error = None
    for _ in range(3):
        try:
            return model.invoke(messages)
        except Exception as exc:
            last_error = exc
    raise last_error


# ---------- investigation ----------

def call_model(state: IncidentState):
    response = _llm().bind_tools(ALL_TOOLS).invoke(state["messages"])
    return {"messages": [response], "rounds": state.get("rounds", 0) + 1}


def run_tools(state: IncidentState):
    messages, records = [], []
    for call in state["messages"][-1].tool_calls:
        tool = TOOLS_BY_NAME.get(call["name"])
        if tool is None:
            output = f"unknown tool '{call['name']}'"
        else:
            try:
                output = str(tool.invoke(call["args"]))
            except Exception as exc:
                output = f"tool failed: {exc}"
        messages.append(ToolMessage(content=output, tool_call_id=call["id"]))
        records.append({"tool": call["name"], "args": call["args"], "output": output})
    return {"messages": messages, "tool_records": records}


def should_continue(state: IncidentState):
    return "tools" if state["messages"][-1].tool_calls else "diagnose"


def after_tools(state: IncidentState):
    return "model" if state["rounds"] < MAX_ROUNDS else "diagnose"


def diagnose(state: IncidentState):
    prompt = state["messages"] + [
        HumanMessage(content="Now give your diagnosis based only on the tool results above.")
    ]
    diagnosis = _structured(Diagnosis, prompt)
    return {"diagnosis": diagnosis.model_dump()}


# ---------- mitigation ----------

PROPOSE_PROMPT = """You are an SRE assistant. Choose ONE action for this incident.

Diagnosis: {root_cause}
Confidence: {confidence}
Recent changes:
{changes}

Actions:
- rollback_deploy: roll the service back to the last known good version.
- revert_config: undo the most recent configuration change.
- escalate: no automated action; hand the diagnosis to a human. Use it when the cause
  is outside our control (for example an external dependency) or is unknown."""


def propose_fix(state: IncidentState):
    diagnosis = state["diagnosis"]
    changes = read_changes(SERVICE)
    change_text = "\n".join(f"- [{c['type']}] {c['description']} at {c['changed_at']}" for c in changes[:5])
    prompt = PROPOSE_PROMPT.format(
        root_cause=diagnosis["root_cause"],
        confidence=diagnosis["confidence"],
        changes=change_text or "- none recorded",
    )
    proposal = _structured(Mitigation, [HumanMessage(content=prompt)]).model_dump()

    # Policy guard: an action must at least be possible. This is code, not the model.
    needed = {"rollback_deploy": "deploy", "revert_config": "config"}.get(proposal["action"])
    if needed and not mitigation.has_change(SERVICE, needed):
        proposal = {
            "action": "escalate",
            "rationale": f"Policy guard: no recorded {needed} change to act on. "
            f"Model's rationale was: {proposal['rationale']}",
        }
    return {"proposal": proposal}


def route_after_proposal(state: IncidentState):
    return "approval" if state["proposal"]["action"] != "escalate" else "finish"


def approval(state: IncidentState):
    # Pauses the whole graph here. The run resumes with whatever value the human sends.
    approved = interrupt(
        {
            "root_cause": state["diagnosis"]["root_cause"],
            "confidence": state["diagnosis"]["confidence"],
            "proposal": state["proposal"],
        }
    )
    return {"decision": "approved" if approved else "rejected"}


def route_after_approval(state: IncidentState):
    return "execute_fix" if state["decision"] == "approved" else "finish"


def execute_fix(state: IncidentState):
    result = mitigation.ACTIONS[state["proposal"]["action"]](SERVICE)
    return {"outcome": result}


def verify(state: IncidentState):
    return {"verification": mitigation.verify_recovery()}


def remember(state: IncidentState):
    check = state["verification"]
    outcome = state["outcome"]
    if check["recovered"]:
        outcome += f" Recovery verified ({check['failures']}/{check['probes']} probes failed)."
        try:
            diagnosis = state["diagnosis"]
            remember_incident(
                f"{state['alert']} Root cause: {diagnosis['root_cause']}",
                {"action": state["proposal"]["action"], "service": SERVICE},
            )
        except Exception as exc:
            outcome += f" (could not save to memory: {exc})"
    else:
        outcome += (
            f" NOT recovered ({check['failures']}/{check['probes']} probes failed): "
            "escalate to a human."
        )
    return {"outcome": outcome}


def finish(state: IncidentState):
    if state.get("decision") == "rejected":
        return {"outcome": "Fix rejected by a human. No action taken."}
    return {"outcome": "No automated action. Escalate to a human with the diagnosis above."}


# ---------- wiring ----------

def build_graph(mitigate: bool = True, checkpointer=None):
    g = StateGraph(IncidentState)
    g.add_node("model", call_model)
    g.add_node("tools", run_tools)
    g.add_node("diagnose", diagnose)

    g.add_edge(START, "model")
    g.add_conditional_edges("model", should_continue, {"tools": "tools", "diagnose": "diagnose"})
    g.add_conditional_edges("tools", after_tools, {"model": "model", "diagnose": "diagnose"})

    if not mitigate:
        g.add_edge("diagnose", END)
        return g.compile(checkpointer=checkpointer)

    g.add_node("propose_fix", propose_fix)
    g.add_node("approval", approval)
    g.add_node("execute_fix", execute_fix)
    g.add_node("verify", verify)
    g.add_node("remember", remember)
    g.add_node("finish", finish)

    g.add_edge("diagnose", "propose_fix")
    g.add_conditional_edges(
        "propose_fix", route_after_proposal, {"approval": "approval", "finish": "finish"}
    )
    g.add_conditional_edges(
        "approval", route_after_approval, {"execute_fix": "execute_fix", "finish": "finish"}
    )
    g.add_edge("execute_fix", "verify")
    g.add_edge("verify", "remember")
    g.add_edge("remember", END)
    g.add_edge("finish", END)
    return g.compile(checkpointer=checkpointer)


def initial_state(alert: str) -> dict:
    return {
        "messages": [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=alert)],
        "alert": alert,
        "rounds": 0,
        "tool_records": [],
    }


def pending_approval(graph, config) -> dict | None:
    """The payload the graph is waiting for a human to approve, or None."""
    for task in graph.get_state(config).tasks:
        for pending in task.interrupts:
            return pending.value
    return None
