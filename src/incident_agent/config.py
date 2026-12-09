import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq

load_dotenv()

GROQ_MODEL = "openai/gpt-oss-120b"
GEMINI_MODEL = "gemini-2.5-flash"

PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
LOKI_URL = os.getenv("LOKI_URL", "http://localhost:3100")
_DATA = Path(__file__).resolve().parents[2] / "data"
CHANGE_LEDGER = _DATA / "changes.jsonl"
MEMORY_FILE = Path(os.getenv("INCIDENT_MEMORY_FILE", _DATA / "incident_memory.json"))


def get_groq_model(temperature: float = 0) -> ChatGroq:
    return ChatGroq(model=GROQ_MODEL, temperature=temperature)


def get_gemini_model(temperature: float = 0) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(model=GEMINI_MODEL, temperature=temperature)