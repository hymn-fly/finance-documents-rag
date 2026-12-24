"""Read a PDF page that no text extractor could recover, by sending its image to an OpenAI model."""

from base64 import b64encode
from pathlib import Path
from threading import Lock

import pymupdf
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from graph.schemas import LlmPageExtractionRequest, PageExtraction
from settings import get_settings

PAGE_IMAGE_DPI = 200
REQUEST_TIMEOUT_SECONDS = 120
PAGE_TRANSCRIPTION_PROMPT = """이 이미지는 한국어 금융 문서의 한 페이지입니다. 보이는 글자를 그대로 옮겨 적으세요.
- 요약, 번역, 교정, 설명을 하지 말고 원문의 띄어쓰기와 줄 순서를 따르세요.
- 표는 행마다 한 줄로 쓰고 셀은 ' | '로 구분하세요.
- 읽을 수 없는 글자는 추측하지 말고 [판독불가]로 쓰세요.
- 로고, QR 코드, 장식은 제외하고 본문 텍스트만 출력하세요."""

# PyMuPDF is not thread-safe, and pages of one document are requested in parallel.
_pymupdf_lock = Lock()


def render_pdf_page_as_png(pdf_path: Path, page: int) -> bytes:
    with _pymupdf_lock, pymupdf.open(pdf_path) as pdf_document:
        return pdf_document[page - 1].get_pixmap(dpi=PAGE_IMAGE_DPI).tobytes("png")


def build_page_transcription_message(page_image: bytes) -> HumanMessage:
    image_url = f"data:image/png;base64,{b64encode(page_image).decode()}"

    return HumanMessage(content=[
        {"type": "input_text", "text": PAGE_TRANSCRIPTION_PROMPT},
        {"type": "input_image", "image_url": image_url, "detail": "original"},
    ])


def create_page_extraction_model() -> ChatOpenAI:
    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY 없음")

    return ChatOpenAI(
        model=settings.openai_page_extraction_model, api_key=settings.openai_api_key,
        use_responses_api=True, reasoning={"effort": "low"}, store=False, timeout=REQUEST_TIMEOUT_SECONDS,
    )


def extract_page_text_with_llm(request: LlmPageExtractionRequest) -> str:
    # Create the model first so a missing key fails before rendering.
    model = create_page_extraction_model()
    page_image = render_pdf_page_as_png(request.pdf_path, request.page)
    response = model.invoke([build_page_transcription_message(page_image)])

    # A cut-off page can still pass the quality judge, so reject it here.
    status = response.response_metadata.get("status")
    if status != "completed":
        raise RuntimeError(f"응답 미완료 (status={status})")

    return response.text


def log_pages_requiring_llm_recovery(doc_id: str, pages: list[PageExtraction]) -> None:
    print(f"[LLM NEEDED] {doc_id}: pages {[page.page for page in pages]}")
