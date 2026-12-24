"""Chat model factory.

The provider is not hard-coded: changing the "provider:model" string in .env moves the agent
between OpenAI, Anthropic and a local Ollama. Without credentials it falls back to a
deterministic fake model so tests and CI can run the graph without a key.
"""

import json
from collections.abc import Iterator
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import RunnableLambda

from settings import get_settings

ModelSize = Literal["main", "small", "local"]

# Fixed response per role for the fake model. It only proves the graph runs, not answer quality.
FAKE_RESPONSE_BY_ROLE: dict[str, str] = {
    "rewrite": "{}",
    "grade": '{"verdict": "sufficient", "reason": "가짜 모델 응답"}',
    "selfquery": '{"filters": {}}',
    "answer": "[가짜 LLM] 키가 설정되지 않아 답변을 생성하지 않았습니다. 검색된 근거만 확인하세요.",
    "extract": "{}",
    "judge": '{"basis_match": 0, "numeric_ok": 0, "no_extra_claim": 0, "reason": "가짜 모델"}',
}


class DeterministicFakeChat(BaseChatModel):
    """Keyless model that picks its response by role, so graph branching never desyncs it.

    LangChain's FakeListChatModel consumes responses in call order, which breaks once the
    graph branches.
    """

    role: str = "answer"

    @property
    def _llm_type(self) -> str:
        return "deterministic-fake"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        response_text = FAKE_RESPONSE_BY_ROLE.get(self.role, FAKE_RESPONSE_BY_ROLE["answer"])

        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=response_text))])

    def _stream(self, messages, stop=None, run_manager=None, **kwargs) -> Iterator[ChatGenerationChunk]:
        """One chunk per character, so a keyless run streams the answer the way a real model does."""
        response_text = FAKE_RESPONSE_BY_ROLE.get(self.role, FAKE_RESPONSE_BY_ROLE["answer"])
        for character in response_text:
            chunk = ChatGenerationChunk(message=AIMessageChunk(content=character))
            if run_manager:
                run_manager.on_llm_new_token(character, chunk=chunk)
            yield chunk

    def with_structured_output(self, schema, **kwargs):  # type: ignore[override]
        """Mimic structured output: return the schema filled from the role's fake JSON or defaults."""

        def build_fake_structured_response(_: Any):
            try:
                fake_data = json.loads(FAKE_RESPONSE_BY_ROLE.get(self.role, "{}"))
            except json.JSONDecodeError:
                fake_data = {}

            if not hasattr(schema, "model_validate"):
                return fake_data

            try:
                return schema.model_validate(fake_data)
            except Exception:
                return schema.model_construct()

        return RunnableLambda(build_fake_structured_response)


def has_credentials_for_model(model_spec: str) -> bool:
    """Check per provider: an Anthropic key alone cannot call an openai:* model."""
    settings = get_settings()
    provider = model_spec.split(":", 1)[0]

    # Ollama is a local server without a key; connection errors surface at call time.
    return {
        "openai": bool(settings.openai_api_key),
        "anthropic": bool(settings.anthropic_api_key),
        "ollama": True,
    }.get(provider, False)


def get_chat_model_for_role(
    role: str = "answer",
    *,
    size: ModelSize = "main",
    temperature: float = 0.0,
    force_real: bool = False,
) -> BaseChatModel:
    """Return the chat model for a graph role; the role only selects the fake model's response."""
    # Resolve the "provider:model" string for the requested size.
    settings = get_settings()
    model_spec = {
        "main": settings.llm_model_main,
        "small": settings.llm_model_small,
        "local": settings.llm_model_local,
    }[size]

    # Fall back to the fake model when the provider cannot be called.
    if model_spec.startswith("fake") or not has_credentials_for_model(model_spec):
        if force_real:
            raise RuntimeError(f"'{model_spec}' 를 쓰려면 자격증명이 필요합니다. .env 의 API 키를 채우세요.")
        return DeterministicFakeChat(role=role)

    # Pass the key read from .env explicitly; provider SDKs otherwise look only at os.environ.
    from langchain.chat_models import init_chat_model

    model_kwargs: dict[str, Any] = {"temperature": temperature}
    if model_spec.startswith("openai:"):
        model_kwargs["api_key"] = settings.openai_api_key

        # gpt-6-luna reasons and calls functions together only on the Responses API, without a temperature.
        if settings.openai_reasoning_effort:
            del model_kwargs["temperature"]
            model_kwargs.update(
                use_responses_api=True, reasoning={"effort": settings.openai_reasoning_effort}, store=False,
            )
    elif model_spec.startswith("anthropic:"):
        model_kwargs["api_key"] = settings.anthropic_api_key
    elif model_spec.startswith("ollama:"):
        model_kwargs["base_url"] = settings.ollama_base_url

    return init_chat_model(model_spec, **model_kwargs)


def is_fake_chat_model(chat_model: BaseChatModel) -> bool:
    return isinstance(chat_model, DeterministicFakeChat)
