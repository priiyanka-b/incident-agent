from langchain_core.messages import HumanMessage, SystemMessage

from incident_agent.config import get_groq_model
from incident_agent.tools import ALL_TOOLS

model = get_groq_model()
model_with_tools = model.bind_tools(ALL_TOOLS)

messages = [
    SystemMessage(content="You are an SRE assistant that investigates production incidents."),
    HumanMessage(content="Alert: the checkout service is failing. Why?"),
]

response = model_with_tools.invoke(messages)

print("content:", repr(response.content))
print("tool_calls:", response.tool_calls)