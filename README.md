# finance-documents-rag

금융 약관·상품설명서·법령 등 이질적인 문서(PDF, HWP/HWPX, HTML, XML, TXT)를 파싱·품질 판정·복구·청킹한 뒤, BGE-M3 임베딩으로 Qdrant에 색인하고 검색 성능을 평가하는 RAG 파이프라인.

## 폴더 구조

```
finance-documents-rag/
├── AGENTS.md                     # 코딩 컨벤션
├── doc/
│   ├── README.md                 # Todo, 기술적 고민 메모
│   ├── architecture_review.md
│   └── problem_solving_history.md
├── data/
│   ├── documents.csv             # 파싱 대상 문서 목록(DocumentRecord)
│   ├── raw/                      # 원본 문서
│   ├── bundled/                  # 법령 원문(xml, hwp, pdf)
│   ├── ocr_cache/                # 문서별 OCR 결과 캐시(json)
│   ├── parsed/                   # 파싱 텍스트, parse_report/page_report CSV
│   ├── chunks/chunks.jsonl       # 청킹 결과
│   ├── index/qdrant/             # Qdrant 로컬 저장소
│   └── golden/                   # 검색 평가용 질의셋(seed_golden.jsonl 등)
├── src/
│   ├── schemas.py                # 공용 스키마(DocumentRecord, ParseResult, Chunk, DocReport …)
│   ├── run_parse_documents.py    # 1) 파싱·청킹 실행
│   ├── run_index_chunks.py       # 2) 임베딩·Qdrant 색인
│   ├── run_evaluate_retrieval.py # 3) 검색 평가
│   ├── graph/                    # LangGraph ingestion graph와 State 스키마
│   ├── parsing/                  # 포맷별 파서, 품질 판정, OCR 캐시, 표 추출, 청킹
│   ├── index/                    # BGE-M3 임베딩(Cloudflare), Qdrant 색인
│   ├── retrieval/                # dense, BM25(Kiwi), RRF 하이브리드 검색
│   ├── evaluation/               # golden 질의 기반 검색 평가
│   └── analysis/                 # 파서 비교·파싱 통계 분석 스크립트
└── tests/                        # pytest
```

## Ingestion Graph

`src/graph/parse_graph.py`의 `build_document_parse_graph()`가 문서 한 건 단위로 실행하는 LangGraph.

```mermaid
flowchart TD
    START([START]) --> parse_default
    parse_default["parse_default<br/>포맷별 기본 파서"] --> judge_default
    judge_default["judge_default<br/>페이지별 품질 판정"]

    judge_default -- "reparse 페이지 존재" --> reparse_pages
    judge_default -- "ocr 페이지 존재" --> ocr_pages
    judge_default -- "복구 대상 없음 & pass 존재" --> chunk
    judge_default -- "복구 대상 없음 & pass 없음" --> fail

    reparse_pages["reparse_pages<br/>pdfplumber_layout → pymupdf → pypdf"] --> merge
    ocr_pages["ocr_pages<br/>OCR 캐시 조회"] --> merge
    merge["merge_recovery_results<br/>(defer: 병렬 분기 join)"]

    merge -- "llm 페이지 존재" --> llm_fallback
    merge -- "pass 존재" --> chunk
    merge -- "pass 없음" --> fail

    llm_fallback["llm_fallback<br/>LLM 페이지 복구"] -- "pass 존재" --> chunk
    llm_fallback -- "pass 없음" --> fail

    chunk["chunk<br/>최종 ParseResult + 청킹"] --> END([END])
    fail["fail<br/>실패 사유 기록, 빈 청크"] --> END
```

페이지 상태 전이:

- 기본 판정 결과 각 페이지는 `pass` / `reparse` / `ocr` / `fail` 중 하나. PDF가 아니면 `reparse`·`ocr`은 `fail` 처리.
- `reparse_pages`와 `ocr_pages`는 병렬 실행되며, 복구 텍스트가 품질 판정을 통과하면 `pass`, 아니면 `llm`.
- `llm_fallback`도 통과하지 못하면 `fail`. 통과 페이지가 하나라도 있으면 문서는 `chunk`로 간다(실패 페이지는 빈 텍스트로 남겨 물리 페이지 번호 유지).

그래프 이미지 생성: `uv run python src/graph/parse_graph.py` → `parse_graph.png`

## 실행

```bash
uv sync
cp .env.example .env   # Cloudflare 계정/토큰 입력

# 1) 파싱·청킹 → data/parsed/, data/chunks/chunks.jsonl
uv run python src/run_parse_documents.py [--only DOC_ID ...] [--output PATH]

# 2) 임베딩·색인 → data/index/qdrant
uv run python src/run_index_chunks.py [--chunks-path PATH] [--collection NAME] [--only DOC_ID ...] [--delete-doc DOC_ID ...]

# 3) 검색 평가
uv run python src/run_evaluate_retrieval.py [--golden-path PATH] [--collection NAME] [--top-k K] [--retriever {dense,bm25,hybrid}] [--rerank] [--rerank-candidate-k N]

# 테스트
uv run pytest
```
