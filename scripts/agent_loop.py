from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from incident_agent.config import get_groq_model
from incident_agent.tools import ALL_TOOLS

MAX_ROUNDS = 5

model = get_groq_model()
model_with_tools = model.bind_tools(ALL_TOOLS)
tools_by_name = {t.name: t for t in ALL_TOOLS}

messages = [
    SystemMessage(content="You are an SRE assistant that investigates production incidents."),
    HumanMessage(content="Alert: the checkout service is failing. Why?"),
]

for round_number in range(MAX_ROUNDS):
    response = model_with_tools.invoke(messages)
    messages.append(response)

    if not response.tool_calls:
        break

    for call in response.tool_calls:
        tool = tools_by_name[call["name"]]
        result = tool.invoke(call["args"])
        print(f"[round {round_number + 1}] {call['name']}({call['args']}) -> {result}")
        messages.append(ToolMessage(content=result, tool_call_id=call["id"]))

print("\nFinal answer:")
print(response.content)