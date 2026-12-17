"""Rewrite a customer question into the wording used in terms and product descriptions."""

import logging

from langchain_core.prompts import ChatPromptTemplate

from agent.llm import get_chat_model_for_role, is_fake_chat_model
from retrieval.query_expansion import expand_query_terms_with_aliases

logger = logging.getLogger(__name__)

QUERY_REWRITE_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "너는 한국 금융문서 검색용 질의 재작성기다. 사용자 질문을 약관·설명서에 실제로 "
               "쓰이는 표현으로 바꿔라. 예: '자기부담금'→'공제금액', '리볼빙'→'일부결제금액이월약정'. "
               "질문의 뜻을 바꾸지 말고, 한 줄로만 답하라. 설명하지 마라."),
    ("human", "원 질문: {question}\n이전 검색이 부족했다면 다른 표현을 시도하라. 시도 횟수: {retry_count}"),
])


def rewrite_question_for_search(question: str, retry_count: int = 0) -> str:
    """The rewritten query; alias expansion without a real model, the question itself when the call fails."""
    chat_model = get_chat_model_for_role("rewrite", size="small")
    if is_fake_chat_model(chat_model):
        return expand_query_terms_with_aliases(question)

    try:
        response = (QUERY_REWRITE_PROMPT | chat_model).invoke({"question": question, "retry_count": retry_count})
    except Exception:
        logger.exception("query rewriting failed; searching with the original question")
        return question

    return response.text.strip() or question
