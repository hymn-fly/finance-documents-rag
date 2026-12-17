from datetime import date

from langchain_core.runnables import RunnableLambda

from agent.llm import DeterministicFakeChat
from agent.schemas import FilterValueVocabulary, SelfQueryOutput
from agent.self_query import extract_query_filters_from_question
from retrieval.schemas import QueryFilters

VOCABULARY = FilterValueVocabulary(
    doc_type=["약관", "상품설명서"], issuer=["KB국민은행", "하나은행"], product=["정기예금"], generation=[],
)
TODAY = date(2026, 12, 17)


class FixedOutputChat:
    """Stub chat model whose structured output is fixed, or raises when given an exception."""

    def __init__(self, output: SelfQueryOutput | Exception):
        self.output = output

    def with_structured_output(self, schema, **kwargs):
        def return_fixed_output(_):
            if isinstance(self.output, Exception):
                raise self.output
            return self.output

        return RunnableLambda(return_fixed_output)


# 키 없는 가짜 모델은 빈 필터를 돌려주는지 확인
def test_extract_fake_model_empty():
    query_filters = extract_query_filters_from_question(
        "하나은행 약관", chat_model=DeterministicFakeChat(role="selfquery"), vocabulary=VOCABULARY, today=TODAY,
    )

    assert query_filters == QueryFilters()


# 허용값에 없는 issuer 는 버리고, 허용값 안의 값은 남기며, 연-월 날짜는 그 달 말일로 바꾸는지 확인
def test_extract_drops_and_normalizes():
    model_output = SelfQueryOutput(
        filters=QueryFilters(doc_type="상품설명서", issuer="국민은행", product="정기예금", effective_on="2021-03"),
    )

    query_filters = extract_query_filters_from_question(
        "2021년 3월 국민은행 정기예금 설명서", chat_model=FixedOutputChat(model_output), vocabulary=VOCABULARY, today=TODAY,
    )

    assert query_filters == QueryFilters(doc_type="상품설명서", product="정기예금", effective_on="2021-03-31")


# 모델 호출이 실패하면 필터 없이 검색하도록 빈 필터를 돌려주는지 확인
def test_extract_model_error_empty():
    query_filters = extract_query_filters_from_question(
        "하나은행 약관", chat_model=FixedOutputChat(RuntimeError("timeout")), vocabulary=VOCABULARY, today=TODAY,
    )

    assert query_filters == QueryFilters()
