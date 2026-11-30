from graph.schemas import LlmPageExtractionRequest, PageExtraction


def extract_page_text_with_llm(request: LlmPageExtractionRequest) -> str | None:
    return None


def log_pages_requiring_llm_recovery(doc_id: str, pages: list[PageExtraction]) -> None:
    print(f"[LLM NEEDED] {doc_id}: pages {[page.page for page in pages]}")
