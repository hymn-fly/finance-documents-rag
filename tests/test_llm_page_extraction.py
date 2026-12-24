import pymupdf
import pytest
from langchain_core.messages import AIMessage

from graph.schemas import LlmPageExtractionRequest
from parsing import llm_page_extraction


class FakeModel:
    def __init__(self, status):
        self.status = status

    def invoke(self, messages):
        self.messages = messages

        return AIMessage(content="제1조 적용범위", response_metadata={"status": self.status})


def make_request(tmp_path):
    pdf_path = tmp_path / "page.pdf"
    with pymupdf.open() as pdf_document:
        pdf_document.new_page()
        pdf_document.save(pdf_path)

    return LlmPageExtractionRequest(doc_id="doc", pdf_path=pdf_path, page=1, reasons=[])


# 페이지를 PNG 이미지로 보내고 모델이 옮겨 적은 글자를 그대로 돌려주는지 확인
def test_extract_page_text(monkeypatch, tmp_path):
    model = FakeModel("completed")
    monkeypatch.setattr(llm_page_extraction, "create_page_extraction_model", lambda: model)

    text = llm_page_extraction.extract_page_text_with_llm(make_request(tmp_path))

    assert text == "제1조 적용범위"
    assert model.messages[0].content[1]["image_url"].startswith("data:image/png;base64,")


# 중간에 잘린 응답은 품질 판정으로 넘기지 않고 오류로 처리하는지 확인
def test_extract_incomplete(monkeypatch, tmp_path):
    monkeypatch.setattr(llm_page_extraction, "create_page_extraction_model", lambda: FakeModel("incomplete"))

    with pytest.raises(RuntimeError, match="incomplete"):
        llm_page_extraction.extract_page_text_with_llm(make_request(tmp_path))
