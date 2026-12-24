import pytest


# 개발자의 .env에 키가 있어도 테스트가 실제 OpenAI API를 호출하지 않게 막는다
@pytest.fixture(autouse=True)
def block_llm_page_extraction(monkeypatch):
    def reject_llm_request(request):
        raise RuntimeError("테스트에서는 LLM 호출 안 함")

    monkeypatch.setattr("graph.parse_graph.extract_page_text_with_llm", reject_llm_request)
