"""All settings come from the environment (or .env). See .env.example."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def env(name: str, default: str = "") -> str:
    return os.getenv(name) or default


# "google" (Gemini, has a free tier) or "openai" (OpenAI or a compatible API).
LLM_PROVIDER = env("LLM_PROVIDER", "google").lower()
_DEFAULTS = {
    # provider: (chat model, reasoning effort, embedding model, API key variable)
    "google": ("gemini-3.5-flash-lite", "minimal", "gemini-embedding-001", "GOOGLE_API_KEY"),
    # gpt-6-luna only accepts function tools on Chat Completions with effort "none".
    "openai": ("gpt-6-luna", "none", "text-embedding-3-small", "OPENAI_API_KEY"),
}
if LLM_PROVIDER not in _DEFAULTS:
    raise SystemExit(f"LLM_PROVIDER must be one of: {', '.join(_DEFAULTS)}")
_model, _effort, _embedding, API_KEY_NAME = _DEFAULTS[LLM_PROVIDER]
API_KEY = env(API_KEY_NAME)
LLM_BASE_URL = env("LLM_BASE_URL") or None
LLM_MODEL = env("LLM_MODEL", _model)
# Set to "default" to omit the parameter for models that do not support it.
LLM_REASONING_EFFORT = env("LLM_REASONING_EFFORT", _effort)
EMBEDDING_MODEL = env("EMBEDDING_MODEL", _embedding)

RAG_DATABASE_URL = env("RAG_DATABASE_URL", "postgresql://rag_app:rag_app_dev@localhost:5432/helpdesk")
RAG_TOP_K = int(env("RAG_TOP_K", "4"))
RAG_MIN_SCORE = float(env("RAG_MIN_SCORE", "0.25"))
POLICY_DIR = Path(env("POLICY_DIR", str(ROOT / "policies")))

MCP_URL = env("MCP_URL", "http://localhost:8001/mcp")
TICKETS_FILE = Path(env("TICKETS_FILE", str(ROOT / "data" / "tickets.jsonl")))
SPEECH_MODELS_DIR = Path(env("SPEECH_MODELS_DIR", str(ROOT / "models")))
