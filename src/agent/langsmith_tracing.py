"""LangSmith tracing setup. LangChain and LangGraph trace on their own once the environment says so."""

import os

from dotenv import load_dotenv

from settings import PROJECT_ROOT

DEFAULT_LANGSMITH_PROJECT = "finance-document-rag"


def configure_langsmith_tracing() -> None:
    """Load .env, default the project name, and turn tracing off when there is no API key."""
    load_dotenv(PROJECT_ROOT / ".env")
    os.environ.setdefault("LANGSMITH_PROJECT", DEFAULT_LANGSMITH_PROJECT)

    # Without a key every trace upload would fail and log an error.
    if not os.environ.get("LANGSMITH_API_KEY"):
        os.environ["LANGSMITH_TRACING"] = "false"
