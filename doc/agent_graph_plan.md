# 질의응답 에이전트 그래프 (retrieve → answer)

> **상태(2026-12-17): 구현 완료.** 아래는 처음 계획이다. 구현하면서 바뀐 점은 다음과 같다.
> - 그래프: preprocess → selfquery → retrieve → grade → (calc → answer | bump_retry → rewrite → retrieve | abstain). 이중 질의 검색이 원 질문보다 낫지 않아 재작성은 재시도 때만 한다(ADR-005).
> - 개인정보는 preprocess 노드가 아니라 그래프에 넣기 전에 가린다. 노드에서 가리면 그래프 입력에 남은 원 질문이 LangSmith로 전송된다.
> - calc: 추출을 두 단계로 나눴다. 질문만 보고 Tool 을 고른 뒤, 그 함수의 시그니처로 만든 스키마를 채운다. 자유 형식 dict 로 받으면 모델이 파라미터를 빠뜨렸다.
> - 계산 함수는 법령 상수를 썼는지만 표시하고(`uses_law_constants`), 안내 문구는 calc 노드가 붙인다.
> - 근거는 청크 전문을 쓰고(레퍼런스는 6개, 900자), 머리줄에 발행사와 시행일을 넣는다.
> - 만료·합성본 안내는 답변이 인용한 문서만 보고 붙인다.
> - 남은 일: LangSmith 트레이스 확인(`LANGSMITH_API_KEY` 필요), 재시도 때 필터 완화.

## Context
지금은 parse → index → retrieval 평가까지만 있다. 고객 질문을 받아 검색하고, 근거를 판정하고, 계산한 뒤 답변이나 거절까지 내는 LangGraph 에이전트를 만든다. 사용자가 붙여넣은 레퍼런스(graph / nodes / policy.yaml / settings / llm / selfquery / filters / metadata / calc_node)를 레포 컨벤션(AGENTS.md: 서술적 이름, 블록 사이 빈 줄, 단일 책임, 명명된 스키마)에 맞춰 옮긴다. 로직과 프롬프트는 레퍼런스를 그대로 유지하고, 형태만 레포 방식으로 바꾼다.

확정된 결정:
- 그래프: preprocess → rewrite → selfquery → retrieve → grade → (calc → answer | bump_retry → rewrite | abstain)
- LLM: settings 의 "provider:model" 문자열 + `init_chat_model`, 키가 없으면 결정적 fake. OPENAI_API_KEY 는 .env 에 들어 있다.
- BM25 필터: 후보를 넉넉히 뽑은 뒤 payload 로 필터링한다.
- 만료·합성본 notice 포함 → payload 를 확장하고 재파싱·재인덱싱한다.
- 트레이싱: Langfuse 대신 LangSmith. project = `finance-document-rag`
- calc.py / calc_specs.yaml 원본을 받았다. calc.py 가 import 하는 `constants`(C.get, C.disclaimer) 원본은 없으므로 작은 모듈로 새로 만든다: 이자소득세 15.4%(소득세 14%), 연체가산 3%p, 법정최고금리 20%. `disclaimer()` 는 policy.yaml 의 `notices.law_constant` 문구를 돌려준다.
- calc 의 `CalcResult` 는 dataclass 대신 Pydantic 모델로 바꾸고, 계산 함수 본문(산식·절사·면제 판정 순서)은 그대로 옮긴다. `_missing`, `_coerce` 같은 내부 헬퍼는 서술적인 이름으로 바꾼다.

## 0단계: 계획 문서 저장
구현에 들어가기 전에 이 계획을 `doc/agent_graph_plan.md` 로 복사해 레포에서 참고할 수 있게 한다. 레포에는 `docs/` 가 없고 `doc/` 가 이미 있으므로 `doc/` 를 쓴다.

## 파일 배치 (`src/` 가 import 루트이므로 상대 import 는 절대 import 로 바꾼다)
| 레퍼런스 | 레포 위치 |
|---|---|
| settings.py | `src/settings.py` (TOKENIZERS_PARALLELISM 설정 포함. Qdrant/임베딩 경로는 기존 `index/qdrant_store.py` 상수를 쓰므로 해당 필드는 넣지 않는다. LLM·LangSmith·max_retries·rerank 값만 둔다) |
| llm.py | `src/agent/llm.py` (`get_llm` → `get_chat_model_for_role`, `is_fake` → `is_fake_chat_model`) |
| metadata.py | `src/retrieval/query_expansion.py` (ALIASES + `expand_query_terms_with_aliases`만 옮긴다. DocMeta/load_documents 는 기존 `DocumentRecord` 와 겹치므로 옮기지 않는다) |
| retrieval/filters.py | `src/retrieval/query_filters.py` (`QueryFilters`, `normalize_filter_date`, `build_qdrant_filter_from_query_filters`, `relax_query_filters_one_step`, `keep_latest_document_versions`, BM25 용 `chunk_payload_matches_query_filters`) |
| selfquery.py | `src/agent/self_query.py` (`extract_query_filters_from_question`) |
| calc_node.py | `src/agent/calculation_node.py` (`calculate_with_extracted_parameters` 노드. 파라미터 추출, missing 정규화, Tool 호출을 각각 함수로 나눈다) |
| tools/calc.py, calc_specs.yaml | `src/calculation/financial_calculators.py`, `src/calculation/calc_specs.yaml`, `src/calculation/law_constants.py` |
| nodes.py | `src/agent/nodes.py` |
| policy.yaml | `src/agent/policy.yaml` (`retrieval.max_retries` 는 지우고 settings 만 쓴다) |
| graph.py | `src/agent/agent_graph.py` (`build_customer_answer_graph`, `answer_customer_question`) |
| — | `src/agent/schemas.py`: `AgentState`, `CalculationOutcome`, `GradeVerdict` 등 |
| — | `src/run_answer_question.py`: CLI (질문 → 답변·notices·trace·latency 출력) |

## 레퍼런스에서 바꾸는 점
- `hits: list[dict]` → `list[RetrievedChunk]`, `filters: dict` → `QueryFilters`, `calc: dict` → `CalculationOutcome`(Pydantic)
- `pick_latest` 등의 날짜 비교: payload 의 `effective_from/effective_to` 는 `date` 타입이므로 `date` 끼리 비교한다. `QueryFilters.effective_on` 은 문자열로 두되 비교할 때 `date.fromisoformat` 으로 바꾼다.
- `retrieve` 를 분리한다: `search_with_rewritten_and_original_queries`(두 질의 + RRF, 기존 `fuse_retrieved_chunks_by_reciprocal_rank` 재사용) / `search_with_filter_relaxation`(기준일을 지정했으면 날짜는 유지하고 generation→product→issuer→doc_type 순으로 완화) / `keep_chunks_valid_on_date` + `keep_latest_document_versions` / `rerank_chunks_by_bge_reranker`(원 질문 기준) / `collect_document_notices`
- `expired` 는 payload 에 저장하지 않고, 조회 시점에 `review_expiry < today` 로 계산한다(인덱싱 날짜에 묶이지 않도록).
- `ask()` 의 Langfuse callbacks → LangSmith: `.env` 를 `load_dotenv()` 로 읽고 `LANGSMITH_PROJECT` 기본값을 `finance-document-rag` 로 `os.environ.setdefault` 한다. `LANGSMITH_TRACING=true` 와 `LANGSMITH_API_KEY` 가 있으면 LangGraph 가 자동으로 트레이스한다. 그래프 invoke 에는 `run_name`/`tags` 만 config 로 넘긴다.

## 검색 계층 변경
- `retrieval/bm25_search.py`: `search_chunks_by_bm25(..., chunk_payload_filter: Callable[[ChunkPointPayload], bool] | None)` 를 받는다. 필터가 있으면 전체 점수에서 술어를 통과한 것만 top_k 로 자른다(전체 BM25 점수를 이미 계산하므로 추가 비용이 거의 없다).
- `retrieval/hybrid_search.py`: `search_chunks_by_hybrid_query` 에 `query_filters: QueryFilters | None` 을 받아 dense 에는 Qdrant Filter, BM25 에는 payload 술어로 넘긴다.
- payload 확장: `schemas.DocumentRecord` + `index/schemas.ChunkPointPayload` 에 `review_expiry: date | None`, `synthetic_degraded: bool = False`. `index/qdrant_store.KEYWORD_PAYLOAD_FIELDS` 에 synthetic_degraded(bool 인덱스)를 추가한다. Chunk.meta 는 DocumentRecord 에서 오므로 **재파싱 → 재인덱싱**이 필요하다.

## 의존성
`uv add langchain langchain-openai pydantic-settings pyyaml` (langsmith 는 langchain-core 를 통해 이미 설치되어 있다)

## 검증
- 단위 테스트(해피 패스 + edge 2–3개): PII 마스킹(날짜는 가리지 않음), `route_after_grade` 분기와 재시도 상한, `normalize_filter_date`, `relax_query_filters_one_step` 순서, `keep_latest_document_versions`, BM25 payload 필터, calc 파라미터 강제변환과 `question_gives_values`
- 그래프 통합 테스트: 검색을 monkeypatch 하고 fake LLM 으로 sufficient / insufficient 상한 / none 경로의 trace 를 확인한다.
- 재파싱·재인덱싱: `run_parse_documents.py` → `run_index_chunks.py` 를 돌리고 `run_evaluate_retrieval.py --retriever hybrid` 지표가 이전과 같은지 본다.
- 이중 질의 검색 효과 측정: golden(seed + student)에서 ①원 질문만 ②재작성만 ③둘 다 + RRF 의 recall@k·MRR 을 비교한다. ③이 이득이 없으면 단일 검색으로 단순화한다.
- 실 LLM: `uv run python src/run_answer_question.py "<seed_golden 질문>"` 몇 개(조항형, 기준일형, 계산형, 근거 없음)로 답변·인용·notice·trace 를 확인하고, LangSmith 프로젝트에 트레이스가 쌓이는지 본다.
- CHANGELOG.md 항목을 추가한다.
