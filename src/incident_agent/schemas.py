from typing import Literal

from pydantic import BaseModel, Field


class Evidence(BaseModel):
    tool: str = Field(description="Name of the tool that produced this fact")
    finding: str = Field(description="The fact, copied or summarized from that tool's output")


class Diagnosis(BaseModel):
    root_cause: str = Field(description="The most likely root cause, in one sentence")
    confidence: Literal["low", "medium", "high"] = Field(
        description="How confident you are, based only on the evidence collected"
    )
    evidence: list[Evidence] = Field(
        description="Facts that support the root cause. Only include facts that appeared in tool outputs."
    )
    gaps: list[str] = Field(
        description="Things you could not verify with the available tools"
    )



class ToolRecord(BaseModel):
    tool: str
    args: dict
    output: str


class AgentResult(BaseModel):
    diagnosis: Diagnosis
    tool_records: list[ToolRecord]


class Mitigation(BaseModel):
    action: Literal["rollback_deploy", "revert_config", "escalate"] = Field(
        description=(
            "rollback_deploy: roll the service back to the last known good version. "
            "revert_config: undo the most recent configuration change. "
            "escalate: take no automated action and hand the diagnosis to a human "
            "(use this when the cause is outside our control, or unknown)."
        )
    )
    rationale: str = Field(description="One or two sentences: why this action fits the diagnosis")
