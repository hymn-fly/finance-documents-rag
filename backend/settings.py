"""Single place for runtime settings. Values come from .env; code only holds defaults."""

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from retrieval.schemas import RerankProvider

# HuggingFace tokenizers start threads that can deadlock when the reranker loads after another
# model, so turn them off before anything imports transformers.
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    # LLM: "provider:model" strings, so switching provider is a .env change only.
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    llm_model_main: str = "openai:gpt-6-luna"
    llm_model_small: str = "openai:gpt-6-luna"
    llm_model_local: str = "ollama:qwen3:4b"
    ollama_base_url: str = "http://localhost:11434"
    # Empty for an OpenAI model that does not reason (e.g. gpt-4.1-mini).
    openai_reasoning_effort: str = "low"

    # Parsing: OpenAI model that reads page images no text extractor could recover.
    openai_page_extraction_model: str = "gpt-6-luna"

    # Agent: searches after the first one, and whether and where a bge-reranker reorders the candidates.
    max_retries: int = 2
    rerank_enabled: bool = True
    rerank_provider: RerankProvider = "local"


@lru_cache
def get_settings() -> Settings:
    return Settings()
