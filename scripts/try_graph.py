from langchain_core.messages import HumanMessage

from incident_agent.graph import call_model, run_tools

state = {"messages": [HumanMessage("Alert: the checkout service is failing. Why?")]}

state["messages"] += call_model(state)["messages"]
state["messages"] += run_tools(state)["messages"]

for m in state["messages"]:
    print(type(m).__name__, "->", m.content or m.tool_calls)