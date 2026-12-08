from langchain_core.messages import HumanMessage , SystemMessage
from incident_agent.config import get_groq_model

model=get_groq_model()

messages=[
    SystemMessage(content="You are a concise site reliability engineer"),
    HumanMessage(content="In one sentence , what is a p99 latency alert?"),

]

response=model.invoke(messages)

print(type(response))
print(response.content)
print(response.response_metadata)
print(response.usage_metadata)