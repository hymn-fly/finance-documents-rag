# finance-documents-rag

금융 약관·상품설명서·법령 등 이질적인 문서(PDF, HWP/HWPX, HTML, XML, TXT)를 파싱·품질 판정·복구·청킹한 뒤, BGE-M3 임베딩으로 Qdrant에 색인하고, 검색 성능을 평가하고, 근거를 인용해 질문에 답하는 RAG 파이프라인.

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
│   ├── golden/                   # 검색 평가용 질의셋(seed_golden.jsonl 등)
│   └── eval/                     # 검색 평가 결과 JSON(문항별)
├── backend/
│   ├── schemas.py                # 공용 스키마(DocumentRecord, ParseResult, Chunk, DocReport …)
│   ├── run_parse_documents.py    # 1) 파싱·청킹 실행
│   ├── run_index_chunks.py       # 2) 임베딩·Qdrant 색인
│   ├── run_evaluate_retrieval.py # 3) 검색 평가
│   ├── run_evaluate_self_query.py # 질문에서 뽑은 필터 평가
│   ├── run_answer_question.py    # 4) 질문에 답하기
│   ├── run_answer_api.py         # 질문 답변 HTTP API(FastAPI, SSE)
│   ├── settings.py               # .env 설정(LLM, 재시도 상한, rerank)
│   ├── graph/                    # LangGraph ingestion graph와 State 스키마
│   ├── parsing/                  # 포맷별 파서, 품질 판정, OCR 캐시, 표 추출, 청킹
│   ├── index/                    # BGE-M3 임베딩(Cloudflare), Qdrant 색인
│   ├── retrieval/                # dense, BM25(Kiwi), RRF 하이브리드 검색, 필터, rerank
│   ├── agent/                    # 질의응답 LangGraph, 프롬프트, 정책 문구(policy.yaml)
│   ├── calculation/              # 이자·수수료·보험금 계산 함수와 명세(calc_specs.yaml)
│   ├── evaluation/               # golden 질의 기반 검색 평가
│   ├── api_log/                  # API 요청 로그(request·step·answer·error 이벤트)
│   ├── logs/                     # 요청 로그 YYYY-MM-DD.jsonl (git 제외)
│   └── analysis/                 # 파서 비교·파싱 통계 분석 스크립트
├── frontend/                     # 채팅 UI(Vite + React + TypeScript, pnpm)
│   └── src/                      # api, chat, evidence, calculation, developer, styles
└── tests/                        # pytest
```

## Ingestion Graph

`backend/graph/parse_graph.py`의 `build_document_parse_graph()`가 문서 한 건 단위로 실행하는 LangGraph.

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
- `llm_fallback`은 페이지를 이미지로 만들어 OpenAI 모델(`OPENAI_PAGE_EXTRACTION_MODEL`, 기본값 `gpt-6-luna`)에 보내고, 받은 텍스트를 다시 판정한다. `OPENAI_API_KEY`가 필요하다.
- `llm_fallback`도 통과하지 못하면 `fail`. 통과 페이지가 하나라도 있으면 문서는 `chunk`로 간다(실패 페이지는 빈 텍스트로 남겨 물리 페이지 번호 유지).

그래프 이미지 생성: `uv run python backend/graph/parse_graph.py` → `parse_graph.png`

## 질의응답 Graph

`backend/agent/agent_graph.py`의 `answer_customer_question()`이 질문 한 건을 처리한다. 개인정보는 그래프에 넣기 전에 가린다.

```mermaid
flowchart TD
    START([START]) --> preprocess
    preprocess["preprocess<br/>초기 상태, 마스킹 안내"] --> selfquery
    selfquery["selfquery<br/>질문에서 검색 필터 추출"] --> retrieve
    retrieve["retrieve<br/>hybrid 검색, 필터 완화, 판본 선택, rerank"] --> grade
    grade["grade<br/>근거가 충분한지 판정"]

    grade -- "sufficient, 또는 재시도 상한 도달" --> calc
    grade -- "insufficient" --> bump_retry
    grade -- "none" --> abstain

    bump_retry["bump_retry"] --> rewrite
    rewrite["rewrite<br/>검색어 재작성"] --> retrieve
    calc["calc<br/>LLM이 값을 뽑고 순수 함수가 계산"] --> answer
    answer["answer<br/>근거 번호를 인용한 답변"] --> END([END])
    abstain["abstain<br/>거절"] --> END
```

## 실행

```bash
uv sync
cp .env.example .env   # Cloudflare 계정/토큰, OpenAI 키, (선택) LangSmith 키 입력

# 1) 파싱·청킹 → data/parsed/, data/chunks/chunks.jsonl
uv run python backend/run_parse_documents.py [--only DOC_ID ...] [--output PATH]

# 2) 임베딩·색인 → data/index/qdrant
uv run python backend/run_index_chunks.py [--chunks-path PATH] [--collection NAME] [--only DOC_ID ...] [--delete-doc DOC_ID ...]

# 3) 검색 평가 → data/eval/retrieval_{골든 파일 이름}_{YYYYMMDD_HHMMSS}.json (--generate-answers: 계산 파라미터를 뽑고 답변도 만든다)
uv run python backend/run_evaluate_retrieval.py [--golden-path PATH] [--collection NAME] [--top-k K] [--retriever {dense,bm25,hybrid}] [--rerank] [--rerank-provider {local,cloudflare} ...] [--rerank-candidate-k N] [--self-query] [--query-mode {original,rewritten,both} ...] [--extract-parameters] [--generate-answers] [--output PATH]

# 4) 질문에 답하기 (--as-of: 이 날짜에 유효한 문서로 답한다)
uv run python backend/run_answer_question.py "하나은행 3년 만기 주담대를 2년 후 1억원 상환하면 중도상환해약금은?(요율 1.4%)" [--as-of YYYY-MM-DD]

# 테스트
uv run pytest
```

`OPENAI_API_KEY`가 없으면 가짜 모델이 동작해 그래프는 돌지만 답변은 만들지 않는다. `LANGSMITH_API_KEY`와 `LANGSMITH_TRACING=true`를 넣으면 LangSmith 프로젝트 `finance-document-rag`에 실행 기록이 남는다. rerank가 느리면 `RERANK_ENABLED=false`로 끄거나, `RERANK_PROVIDER=cloudflare`로 바꿔 로컬 모델(`bge-reranker-v2-m3`) 대신 Cloudflare Workers AI의 `bge-reranker-base`를 쓴다(기본값 `local`).

### 질문 답변 API 실행

색인을 만든 뒤 프로젝트 루트에서 서버를 실행한다. 로컬 Qdrant는 한 프로세스가 색인 디렉터리를 점유하므로 서버를 워커 하나로 실행하고, 같은 색인을 사용하는 CLI 작업은 서버를 종료한 뒤 실행한다.

```bash
uv run uvicorn run_answer_api:app --app-dir backend --workers 1
```

두 경로 모두 JSON 본문에 `question`과 선택적인 `as_of`(YYYY-MM-DD)를 받는다.

- `POST /api`는 답변과 인용 근거, 안내, 실행 경로를 JSON으로 반환한다.
- `POST /api/stream`은 서버 전송 이벤트(SSE)를 보낸다. 순서는 `progress`(단계 완료마다, `step`·`duration_ms`) → `token`(answer 노드가 쓰는 답변 글자 조각) 반복 → `answer`다. answer 노드의 `progress`는 글자 조각 뒤에 온다. 최종 `answer` 이벤트가 정본이고 `/api`와 같은 형식이다. 실행 도중 실패하면 `error` 이벤트(`message`, `request_id`)로 끝난다. 근거가 없어 거절하면 `token` 없이 `answer`가 온다.
- 모든 응답은 `X-Request-ID` 헤더를 준다. 같은 id로 `backend/logs/YYYY-MM-DD.jsonl`에 `request`(마스킹된 질문만), 단계별 `step`(소요 시간, 필터, 청크 ID·점수, 판정, 계산), `answer` 또는 `error` 줄이 남는다. 로그 쓰기에 실패해도 답변은 계속한다. 로그 조회 API는 없다: `grep <request_id> backend/logs/*.jsonl`.

```bash
curl -N http://127.0.0.1:8000/api/stream \
  -H 'Content-Type: application/json' \
  -d '{"question":"정기예금 만기 후 이율은?","as_of":"2025-02-01"}'
```

### 채팅 화면(frontend)

API 서버를 띄운 상태에서 개발 서버를 실행한다. Vite가 `/api`를 `http://127.0.0.1:8000`으로 넘긴다(`API_SERVER_URL`로 변경).

```bash
cd frontend
pnpm install
pnpm dev     # http://localhost:5173
pnpm test    # vitest
pnpm build   # 타입 검사 후 dist/
```

- 왼쪽에 답변, 오른쪽에 약관 원문을 둔다. 답변의 인용 번호 `[1]`을 누르면 그 조항이 같은 형광펜 색으로 열린다. 900px 미만에서는 원문이 아래에서 올라온다. 답변은 고딕, 약관은 명조로 구분한다.
- 답변은 글자 단위로 흘러나오고, 최종 답변이 오면 정본으로 바뀌며 인용 번호가 버튼이 된다.
- 기준일을 고르면 그 날짜에 유효한 판본으로 답한다. 계산 질문은 계산 과정 카드(값, 산식 단계, 근거 문장)를 보여 준다.
- 안내 문구, 상담사 연결, 근거 없음 거절, 오류와 다시 시도를 표시한다. 접힌 '처리 과정'에 request_id, 단계별 소요 시간, 필터, 판정, 인용 청크가 있다.
- 질문마다 따로 처리하며(이전 대화를 보내지 않는다) 새로고침하면 비워진다. 이어지는 질문, 로그인, 대화 목록, 생성 중지·복사, FastAPI의 빌드 파일 제공은 아직 없다.
