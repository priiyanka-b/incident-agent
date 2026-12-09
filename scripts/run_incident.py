"""Full incident run for one scenario: investigate, propose, ask YOU, fix, verify.

    python scripts/run_incident.py bad_deploy
"""
import sys
import uuid

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from incident_agent.graph import build_graph, initial_state, pending_approval
from incident_agent.scenarios import SCENARIOS

scenario = SCENARIOS[sys.argv[1]]
started = scenario.setup()
since = f"{started:%H:%M:%S}" if started else "unknown"
alert = scenario.alert.format(since=since)
print("ALERT:", alert)

graph = build_graph(mitigate=True, checkpointer=MemorySaver())
config = {"configurable": {"thread_id": uuid.uuid4().hex}}
graph.invoke(initial_state(alert), config)

pending = pending_approval(graph, config)
if pending:
    print("\nDIAGNOSIS:", pending["root_cause"], f"(confidence: {pending['confidence']})")
    print("PROPOSED FIX:", pending["proposal"]["action"])
    print("WHY:", pending["proposal"]["rationale"])
    answer = input("\nApprove this fix? [y/N] ").strip().lower()
    graph.invoke(Command(resume=answer == "y"), config)

final = graph.get_state(config).values
if not pending:
    print("\nDIAGNOSIS:", final["diagnosis"]["root_cause"])
    print("PROPOSED FIX:", final["proposal"]["action"], "-", final["proposal"]["rationale"])
print("\nOUTCOME:", final["outcome"])
print("\nTRUE CAUSE:", scenario.true_cause)
print("CORRECT FIX:", scenario.correct_fix)
