"""Self-query node: read search filters (doc_type, issuer, product, generation, effective_on) from a question.

The model only names conditions the question states and must pick values that exist in the
index. Code then drops anything outside that vocabulary and normalizes dates, so a hallucinated
issuer or a "2021-03" never reaches the retriever as a filter that matches nothing.
"""

import logging
from datetime import date
from functools import cache, lru_cache

from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate

from agent.llm import get_chat_model_for_role
from agent.schemas import FilterValueVocabulary, SelfQueryOutput
from index.qdrant_store import DEFAULT_COLLECTION_NAME, load_all_chunk_payloads
from retrieval.dense_search import get_local_qdrant_client
from retrieval.query_filters import KEYWORD_FILTER_FIELDS, normalize_filter_date
from retrieval.schemas import QueryFilters

logger = logging.getLogger(__name__)


@cache
def load_filter_value_vocabulary(collection_name: str = DEFAULT_COLLECTION_NAME) -> FilterValueVocabulary:
    """Distinct non-empty values per filter field, read from the index rather than documents.csv."""
    chunk_payloads = load_all_chunk_payloads(get_local_qdrant_client(), collection_name)

    return FilterValueVocabulary(**{
        field_name: sorted({getattr(payload, field_name) for payload in chunk_payloads} - {""})
        for field_name in KEYWORD_FILTER_FIELDS
    })


def format_filter_value_vocabulary_for_prompt(vocabulary: FilterValueVocabulary) -> str:
    return "\n".join(
        f"- {field_name}: {', '.join(getattr(vocabulary, field_name))}" for field_name in KEYWORD_FILTER_FIELDS
    )


@lru_cache
def build_self_query_prompt() -> ChatPromptTemplate:
    system_message = (
        "너는 한국 금융문서 검색용 필터 추출기다. 질문에서 검색 조건만 뽑는다. 답하지 마라.\n\n"
        "필드별 허용값:\n{vocabulary}\n\n"
        "오늘 날짜: {today}\n\n"
        "규칙:\n"
        "1. 질문에 명시된 조건만 채운다. 추측하거나 일반 상식으로 채우지 마라. 확신이 없으면 비운다. "
        "틀린 필터는 정답 문서를 검색에서 빼 버리므로, 애매하면 비우는 쪽이 낫다.\n"
        "2. 값은 반드시 허용값 중 하나로 정규화한다(예: 'KB 국민은행' → 'KB국민은행'). 맞는 허용값이 없으면 비운다.\n"
        "3. 질문이 발행사·상품·문서종류를 둘 이상 언급하면(비교 질문) 그 필드는 비운다. generation 도 같다: "
        "'현행 약관과 4세대 약관'처럼 두 세대를 비교하면 비우고, 한 세대만 물으면 그 세대를 채운다.\n"
        "4. issuer: 질문에 허용값과 같은 회사 이름이 나올 때만 채운다. 상품명 앞의 브랜드(예: 'KB', 'NH')만 보고 "
        "은행·카드사를 고르지 마라. 'KB 손해보험 상품'은 허용값에 KB손해보험이 없으므로 KB국민은행이 아니라 비운다. "
        "보험 상품을 은행·카드사 issuer 로 채우지 마라.\n"
        "5. product: 질문이 상품을 그 이름으로 말할 때만 채운다. '대출', '보험'처럼 일반적인 말에서 "
        "특정 상품(예: 부동산담보대출)을 고르지 마라.\n"
        "6. '실손', '실손보험', '실손의료비보험'은 모두 실손의료보험으로 채운다(표준약관과 보험사 약관 모두 이 이름을 쓴다).\n"
        "7. doc_type: 질문에 다음 낱말이 그대로 있을 때만 채운다. '표준약관' → 표준약관, '특약' → 특약, "
        "'설명서'·'핵심설명서' → 상품설명서, '분쟁조정사례' → 분쟁조정사례, '개정대비표'·'신구대비표' → 개정대비표, "
        "'공시' → 공시, 법률 이름('~법') → 법령. 그 밖에는 비운다. 특히 '약관', '기본약관', '여신거래기본약관' 같은 말로는 "
        "doc_type 을 채우지 마라(표준약관·특약·부속약관도 약관이라 어느 것인지 알 수 없다).\n"
        "8. 분쟁조정사례 문서에는 product·generation 값이 없다. doc_type 이 분쟁조정사례면 product·generation 을 비운다.\n"
        "9. effective_on: '현행', '최신', '지금' 같은 말이 있으면 \"latest\". 가입일·시행일·대출일이나 "
        "'2019.07판' 같은 시점이 있으면 그 날짜(YYYY-MM-DD, 일이 없으면 YYYY-MM 그대로). "
        "두 시점이나 두 판본을 비교하는 질문이면 비운다. 시점 언급이 없으면 비운다."
    )

    return ChatPromptTemplate.from_messages([("system", system_message), ("human", "질문: {question}")])


def drop_values_outside_vocabulary(query_filters: QueryFilters, vocabulary: FilterValueVocabulary) -> QueryFilters:
    """A value the index never holds would filter every chunk out, so treat it as unstated."""
    return query_filters.model_copy(update={
        field_name: None
        for field_name in KEYWORD_FILTER_FIELDS
        if getattr(query_filters, field_name) not in getattr(vocabulary, field_name)
    })


def normalize_query_filter_dates(query_filters: QueryFilters) -> QueryFilters:
    if query_filters.effective_on is None:
        return query_filters

    return query_filters.model_copy(update={"effective_on": normalize_filter_date(query_filters.effective_on)})


def extract_query_filters_from_question(
    question: str,
    *,
    chat_model: BaseChatModel | None = None,
    vocabulary: FilterValueVocabulary | None = None,
    today: date | None = None,
) -> QueryFilters:
    """Ask the model for filters, then keep only indexed values and ISO dates; any model error means no filters."""
    # Resolve defaults; the arguments exist so tests can inject a model, vocabulary and date.
    chat_model = chat_model or get_chat_model_for_role("selfquery", size="small")
    vocabulary = vocabulary or load_filter_value_vocabulary()
    today = today or date.today()

    # Ask the model; a failed call only loses filtering, so search proceeds unfiltered.
    # Function calling, because the streamed json_schema request keeps a $ref that OpenAI rejects.
    self_query_chain = build_self_query_prompt() | chat_model.with_structured_output(
        SelfQueryOutput, method="function_calling"
    )
    try:
        self_query_output = SelfQueryOutput.model_validate(self_query_chain.invoke({
            "question": question,
            "vocabulary": format_filter_value_vocabulary_for_prompt(vocabulary),
            "today": today.isoformat(),
        }))
    except Exception:
        logger.exception("self-query extraction failed; searching without filters")
        return QueryFilters()

    # Keep only values the index holds, then normalize the date.
    return normalize_query_filter_dates(drop_values_outside_vocabulary(self_query_output.filters, vocabulary))
