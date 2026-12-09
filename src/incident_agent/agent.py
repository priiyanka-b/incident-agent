"""Read-only investigation entry point (used by scripts and the evaluation harness)."""
from incident_agent.graph import build_graph, initial_state
from incident_agent.schemas import AgentResult, Diagnosis, ToolRecord

_investigation = build_graph(mitigate=False)


def run_agent(alert: str) -> AgentResult:
    final = _investigation.invoke(initial_state(alert))
    return AgentResult(
        diagnosis=Diagnosis(**final["diagnosis"]),
        tool_records=[ToolRecord(**record) for record in final["tool_records"]],
    )
