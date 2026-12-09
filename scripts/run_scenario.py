import sys

from incident_agent.agent import run_agent
from incident_agent.scenarios import SCENARIOS

scenario = SCENARIOS[sys.argv[1]]
started = scenario.setup()
since = f"{started:%H:%M:%S}" if started else "unknown"
alert = scenario.alert.format(since=since)
print("ALERT:", alert)

result = run_agent(alert)
diagnosis = result.diagnosis

print("\nAGENT ROOT CAUSE:", diagnosis.root_cause)

print("\n--- TOOL RECORDS ---")
for record in result.tool_records:
    print(f"\n[{record.tool}] args={record.args}")
    print(record.output)
print("AGENT CONFIDENCE:", diagnosis.confidence)
print("\nTRUE CAUSE:", scenario.true_cause)
print("CORRECT FIX:", scenario.correct_fix)
print("TRAP:", scenario.trap)