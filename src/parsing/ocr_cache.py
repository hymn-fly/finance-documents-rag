from hashlib import file_digest
from pathlib import Path

from pydantic import BaseModel, ValidationError

from schemas import DocumentRecord

OCR_CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "ocr_cache"


class CachedOcrPage(BaseModel):
    text: str


class DocumentOcrCache(BaseModel):
    source_sha256: str
    pages: dict[str, CachedOcrPage]


def load_document_ocr_cache(document: DocumentRecord) -> DocumentOcrCache | None:
    # Read the cache before opening the source so a missing cache needs no hashing.
    cache_path = OCR_CACHE_DIR / f"{document.doc_id}.json"
    try:
        cache = DocumentOcrCache.model_validate_json(cache_path.read_bytes())
        with document.path.open("rb") as source_file:
            source_sha256 = file_digest(source_file, "sha256").hexdigest()
    except (OSError, ValidationError):
        return None

    # Cached text belongs only to the exact PDF used to produce it.
    return cache if cache.source_sha256 == source_sha256 else None


def get_cached_ocr_page_text(cache: DocumentOcrCache | None, page: int) -> str | None:
    cached_page = cache.pages.get(str(page)) if cache else None

    return cached_page.text if cached_page is not None else None
