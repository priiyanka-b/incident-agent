from incident_agent.agent import run_agent

result = run_agent("Alert: the checkout service is failing. Why?")
diagnosis = result.diagnosis

print("Root cause:", diagnosis.root_cause)
print("Confidence:", diagnosis.confidence)

print("Evidence:")
for item in diagnosis.evidence:
    print(f"  - [{item.tool}] {item.finding}")

print("Gaps:")
for gap in diagnosis.gaps:
    print(f"  - {gap}")

print("Tool records:")
for record in result.tool_records:
    print(f"  - {record.tool}({record.args}) -> {record.output}")