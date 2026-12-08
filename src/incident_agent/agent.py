from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from incident_agent.config import get_groq_model
from incident_agent.schemas import AgentResult, Diagnosis, ToolRecord
from incident_agent.tools import ALL_TOOLS

MAX_ROUNDS = 5

SYSTEM_PROMPT = (
    "You are an SRE assistant that investigates production incidents. "
    "Use the tools to gather evidence. Do not assume facts that no tool has returned."
)


def run_agent(alert: str) -> AgentResult:
    model = get_groq_model()
    model_with_tools = model.bind_tools(ALL_TOOLS)
    tools_by_name = {t.name: t for t in ALL_TOOLS}

    messages = [
        SystemMessage(content=SYSTEM_PROMPT),
        HumanMessage(content=alert),
    ]
    tool_records: list[ToolRecord] = []

    for _ in range(MAX_ROUNDS):
        response = model_with_tools.invoke(messages)
        messages.append(response)

        if not response.tool_calls:
            break

        for call in response.tool_calls:
            tool = tools_by_name[call["name"]]
            result = tool.invoke(call["args"])
            tool_records.append(
                ToolRecord(tool=call["name"], args=call["args"], output=str(result))
            )
            messages.append(ToolMessage(content=result, tool_call_id=call["id"]))

    structured_model = model.with_structured_output(Diagnosis)
    messages.append(
        HumanMessage(content="Now give your diagnosis based only on the tool results above.")
    )
    diagnosis = structured_model.invoke(messages)
    return AgentResult(diagnosis=diagnosis, tool_records=tool_records)