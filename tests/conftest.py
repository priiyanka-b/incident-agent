import hashlib
import math

import pytest
from langchain_core.embeddings import Embeddings
from langchain_core.messages import AIMessage

from incident_agent import environment, graph, ledger, memory, mitigation
from incident_agent.schemas import Diagnosis, Evidence, Mitigation


class FakeEmbeddings(Embeddings):
    """Deterministic bag-of-words vectors, so memory tests need no model download."""

    def embed_documents(self, texts):
        return [self.embed_query(t) for t in texts]

    def embed_query(self, text):
        vec = [0.0] * 64
        for word in text.lower().split():
            vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % 64] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


class FakeTool:
    def __init__(self, output):
        self.output = output

    def invoke(self, args):
        if isinstance(self.output, Exception):
            raise self.output
        return self.output


class FakeLLM:
    def __init__(self, replies, structured):
        self.replies = iter(replies)
        self.structured = structured

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        return next(self.replies)

    def with_structured_output(self, schema, **kwargs):
        outer = self

        class _Structured:
            def invoke(self, messages):
                return outer.structured[schema]

        return _Structured()


def tool_call(name="get_error_rate", call_id="1"):
    return AIMessage(content="", tool_calls=[{"name": name, "args": {"service": "checkout"}, "id": call_id}])


def diagnosis(root="the v2.14.0 deploy broke checkout"):
    return Diagnosis(
        root_cause=root,
        confidence="high",
        evidence=[Evidence(tool="get_error_rate", finding="50% 5xx")],
        gaps=[],
    )


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Isolated ledger and memory, fake tools, fake side effects."""
    monkeypatch.setattr(ledger, "CHANGE_LEDGER", tmp_path / "changes.jsonl")
    monkeypatch.setattr(memory, "MEMORY_FILE", tmp_path / "memory.json")
    monkeypatch.setattr(memory, "_embeddings", lambda: FakeEmbeddings())
    monkeypatch.setitem(graph.TOOLS_BY_NAME, "get_error_rate", FakeTool("checkout: 50.0% of requests returned HTTP 5xx"))

    calls = {"deploys": [], "config_reverts": 0}
    monkeypatch.setattr(environment, "deploy_version", lambda v: calls["deploys"].append(v))
    monkeypatch.setattr(environment, "revert_config_fault", lambda: calls.__setitem__("config_reverts", calls["config_reverts"] + 1) or True)
    monkeypatch.setattr(mitigation, "verify_recovery", lambda *a, **k: {"probes": 20, "failures": 0, "recovered": True})

    def use_llm(replies, action="rollback_deploy"):
        llm = FakeLLM(
            replies,
            {Diagnosis: diagnosis(), Mitigation: Mitigation(action=action, rationale="because")},
        )
        monkeypatch.setattr(graph, "_llm", lambda: llm)

    return type("Env", (), {"calls": calls, "use_llm": staticmethod(use_llm)})
