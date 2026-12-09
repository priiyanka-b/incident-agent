import uuid

from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from conftest import FakeTool, tool_call
from incident_agent import graph, ledger, memory
from incident_agent.tools import search_past_incidents

ALERT = "Alert: checkout is failing"


def run_to_pause(env_graph):
    config = {"configurable": {"thread_id": uuid.uuid4().hex}}
    env_graph.invoke(graph.initial_state(ALERT), config)
    return config


def full_graph():
    return graph.build_graph(mitigate=True, checkpointer=MemorySaver())


def test_investigation_loop_collects_tool_records(env):
    env.use_llm([tool_call(), AIMessage(content="enough evidence")])
    final = graph.build_graph(mitigate=False).invoke(graph.initial_state(ALERT))
    assert [r["tool"] for r in final["tool_records"]] == ["get_error_rate"]
    assert final["diagnosis"]["confidence"] == "high"
    assert final["rounds"] == 2


def test_loop_stops_at_max_rounds_and_answers_pending_tool_calls(env):
    env.use_llm([tool_call(call_id=str(i)) for i in range(20)])
    final = graph.build_graph(mitigate=False).invoke(graph.initial_state(ALERT))
    assert final["rounds"] == graph.MAX_ROUNDS
    # every tool call the model made got an answer, so the diagnosis call is valid
    assert isinstance(final["messages"][-1], ToolMessage)
    assert final["diagnosis"] is not None


def test_unknown_tool_and_tool_crash_become_readable_messages(env, monkeypatch):
    monkeypatch.setitem(graph.TOOLS_BY_NAME, "get_error_rate", FakeTool(RuntimeError("boom")))
    env.use_llm([tool_call("made_up_tool", "1"), tool_call("get_error_rate", "2"), AIMessage(content="ok")])
    final = graph.build_graph(mitigate=False).invoke(graph.initial_state(ALERT))
    outputs = [r["output"] for r in final["tool_records"]]
    assert outputs == ["unknown tool 'made_up_tool'", "tool failed: boom"]


def test_approved_fix_runs_verifies_and_is_remembered(env):
    ledger.record_change("checkout", "deploy", "version v2.14.0")
    env.use_llm([AIMessage(content="done")], action="rollback_deploy")
    g = full_graph()
    config = run_to_pause(g)

    pending = graph.pending_approval(g, config)
    assert pending["proposal"]["action"] == "rollback_deploy"
    assert env.calls["deploys"] == []  # nothing ran before approval

    g.invoke(Command(resume=True), config)
    outcome = g.get_state(config).values["outcome"]
    assert env.calls["deploys"] == ["v2.13.2"]
    assert "rolled checkout back" in outcome and "Recovery verified" in outcome
    assert graph.pending_approval(g, config) is None
    assert memory.find_similar("checkout failing", k=1)  # saved for next time


def test_rejected_fix_does_nothing(env):
    ledger.record_change("checkout", "deploy", "version v2.14.0")
    env.use_llm([AIMessage(content="done")])
    g = full_graph()
    config = run_to_pause(g)
    g.invoke(Command(resume=False), config)
    assert env.calls["deploys"] == []
    assert "rejected by a human" in g.get_state(config).values["outcome"]


def test_escalate_needs_no_approval(env):
    env.use_llm([AIMessage(content="done")], action="escalate")
    g = full_graph()
    config = run_to_pause(g)
    assert graph.pending_approval(g, config) is None
    assert "No automated action" in g.get_state(config).values["outcome"]


def test_policy_guard_blocks_impossible_rollback(env):
    env.use_llm([AIMessage(content="done")], action="rollback_deploy")  # ledger is empty
    g = full_graph()
    config = run_to_pause(g)
    values = g.get_state(config).values
    assert values["proposal"]["action"] == "escalate"
    assert "Policy guard" in values["proposal"]["rationale"]
    assert env.calls["deploys"] == []


def test_failed_verification_is_not_remembered(env, monkeypatch):
    from incident_agent import mitigation

    monkeypatch.setattr(mitigation, "verify_recovery", lambda *a, **k: {"probes": 20, "failures": 10, "recovered": False})
    ledger.record_change("checkout", "deploy", "version v2.14.0")
    env.use_llm([AIMessage(content="done")])
    g = full_graph()
    config = run_to_pause(g)
    g.invoke(Command(resume=True), config)
    assert "NOT recovered" in g.get_state(config).values["outcome"]
    assert memory.find_similar("checkout failing", k=1) == []


def test_memory_tool_finds_past_incident(env):
    assert "no past incidents" in search_past_incidents.invoke({"query": "checkout 5xx"})
    memory.remember_incident("checkout 5xx after deploy. Root cause: bad deploy", {"action": "rollback_deploy"})
    text = search_past_incidents.invoke({"query": "checkout 5xx after deploy"})
    assert "bad deploy" in text and "rollback_deploy" in text
