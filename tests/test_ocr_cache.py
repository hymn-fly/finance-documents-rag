import json
from hashlib import sha256

import pytest

from parsing import ocr_cache
from schemas import DocumentRecord


# 원본 해시와 쪽 번호가 일치할 때만 캐시 텍스트를 반환하는지 확인
@pytest.mark.parametrize(("cache_case", "expected"), [
    ("valid", "캐시에서 읽은 텍스트"), ("missing", None), ("mismatch", None),
    ("missing_page", None), ("invalid_json", None),
])
def test_load_ocr_cache(monkeypatch, tmp_path, cache_case, expected):
    source = tmp_path / "fixture.pdf"
    source.write_bytes(b"PDF test source")
    document = DocumentRecord(doc_id="fixture", format="pdf", path=source)
    monkeypatch.setattr(ocr_cache, "OCR_CACHE_DIR", tmp_path)

    cache_path = tmp_path / "fixture.json"
    if cache_case == "invalid_json":
        cache_path.write_text("{")
    elif cache_case != "missing":
        source_hash = "wrong hash" if cache_case == "mismatch" else sha256(source.read_bytes()).hexdigest()
        page_key = "2" if cache_case == "missing_page" else "1"
        cache_path.write_text(json.dumps({
            "source_sha256": source_hash, "pages": {page_key: {"text": "캐시에서 읽은 텍스트"}},
        }))

    cache = ocr_cache.load_document_ocr_cache(document)

    assert ocr_cache.get_cached_ocr_page_text(cache, 1) == expected
