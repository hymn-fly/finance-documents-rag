# CHANGELOG

## 2026-12-24 — llm_fallback 구현

**What**
- 추출기가 모두 실패한 PDF 페이지를 200dpi 이미지로 만들어 OpenAI `gpt-6-luna`로 글자를 옮겨 적는다. 모델은 `OPENAI_PAGE_EXTRACTION_MODEL`로 바꾼다.
- 한 문서의 페이지를 최대 4개까지 동시에 요청한다. 요청 실패나 잘린 응답은 `llm: <오류>` 사유를 남기고 그 페이지만 `fail`로 둔다.
- 테스트가 실제 API를 호출하지 않도록 `tests/conftest.py`에서 막는다.

**Why**
- 글꼴 인코딩 문제로 7쪽이 `fail`이 되어 본문이 청크에 없었다. `hana_credit_terms_2009`는 약관 본문 전체가 빠져 있었다.
- 모델은 7쪽으로 비교해 사용자가 골랐다. `hana_credit_terms_2009` 2~6쪽 글자 오류(띄어쓰기·가운뎃점 제외, 1회)와 7쪽 비용: `gpt-6-luna` 3자·약 $0.008, `gpt-6.1-terra` 0자·약 $0.067, `gpt-6.2-sol` 0자·약 $0.133, `gpt-5.4-mini` 21자·약 $0.056.

**Changed files**
- `backend/parsing/llm_page_extraction.py`, `backend/graph/parse_graph.py`, `backend/settings.py`, `tests/{conftest,test_llm_page_extraction,test_parse_graph,test_parse_judgement}.py`, `.env.example`, `README.md`, `CLAUDE.md`, `.claude/skills/verify-finance-rag/features/{README,page-recovery}.md`, `CHANGELOG.md`.

**Verify**
- `uv run pytest`를 둘로 나눠 실행: 41개 + 190개 통과.
- 샌드박스에서 `run_parse_documents.py --only abl_cancer_2404 hana_credit_terms_2009 hana_credit_terms_2024` 실행: LLM 대상 7쪽 모두 `pass`. `hana_credit_terms_2009` 청크 1 → 23개.
- `hana_credit_terms_2009` 2~6쪽을 PDF 내장 텍스트와 비교(띄어쓰기·가운뎃점 제외): 약 7,400자 중 3자 다름(`[` `]` → `(` `)`, `생긴` → `생길`).
- `abl_cancer_2404` 6쪽의 `제N조 … | 쪽수` 줄은 기존 목차 제거 규칙 때문에 청크에서 빠진다. 페이지 텍스트에는 남아 있다.
- 전체 문서 재파싱과 재색인은 하지 않았다.

## 2026-12-17 — Cloudflare reranker 선택 추가

**What**
- `RERANK_PROVIDER=cloudflare`(`.env`)이면 에이전트가 Cloudflare Workers AI의 `@cf/baai/bge-reranker-base`로 재정렬한다. 기본값 `local`은 기존 `bge-reranker-v2-m3` 로컬 실행 그대로다.
- 평가 CLI에 `--rerank-provider {local,cloudflare} ...`를 추가했다. 여러 개를 주면 같은 후보로 각각 실행해 `+rerank`, `+rerank-cloudflare`로 나란히 출력한다.
- 임베딩에 있던 Cloudflare 자격 증명·URL·재시도 코드를 `index/cloudflare_client.py`로 옮겨 임베딩과 rerank가 함께 쓴다. 재시도 로그 머리말은 `[EMBED RETRY]`에서 `[CLOUDFLARE RETRY]`로 바뀌었다.

**Why**
- 로컬 모델을 띄우지 않고도 rerank를 쓸 수 있게 한다.
- 응답의 정렬 보장과 `top_k` 기본값이 문서에 없어, 후보 수만큼 `top_k`를 보내고 `id`로 점수를 맞춘다. 빠진 `id`가 있으면 오류를 낸다.

**Changed files**
- `backend/index/{cloudflare_client,cloudflare_embedding,schemas}.py`, `backend/retrieval/{cloudflare_rerank,rerank,dense_search,schemas}.py`, `backend/settings.py`, `backend/agent/{nodes.py,policy.yaml}`, `backend/run_{evaluate_retrieval,index_chunks}.py`, `tests/test_{rerank,agent_graph,answer_api,api_log}.py`, `.env.example`, `README.md`, `CLAUDE.md`, `.claude/skills/verify-finance-rag/features/evaluate-retrieval.md`, `doc/architecture_review.md`, `CHANGELOG.md`.

**Verify**
- `uv run pytest`: 229개 통과.
- `RERANK_PROVIDER=cloudflare`로 `run_answer_question.py`의 중도상환해약금 질문을 실행했다(색인은 복사본 사용). 후보 10개 rerank 호출이 0.41초 걸렸고 점수는 0.02~0.99였다. 답변은 466,666원이다.
- `seed_golden.jsonl` 40문항, `--self-query --rerank --rerank-provider local cloudflare --rerank-candidate-k 10`(같은 후보, 1회): MRR은 rerank 없음 0.662, 로컬 0.783, Cloudflare 0.724. Recall@5는 0.813, 0.863, 0.825. 검색 + rerank 중앙값은 로컬 3.8초, Cloudflare 0.8초. 찾은 문항은 모두 37개. 자세한 결과와 기본값 결정은 ADR-006에 있다.
- 긴 청크가 모델 입력 한도에서 잘리는지는 확인하지 않았다.

## 2026-12-17 — frontend 설치·빌드 실패 수정

**What**
- `frontend/pnpm-lock.yaml` 을 다시 생성했다. `rolldown`·`magic-string` 1.5.1 → 1.5.0, `@oxc-project/types` 0.163.0 → 0.162.0. `package.json` 은 그대로다.
- `exampleQuestions.ts` 를 `exampleQuestionList.ts` 로 바꾸고 import 두 곳을 고쳤다.

**Why**
- 배포된 지 24시간이 안 된 버전이 lockfile 에 있어 pnpm 의 `minimumReleaseAge` 정책이 설치를 거부했다.
- `ExampleQuestions.tsx` 와 `exampleQuestions.ts` 는 대소문자와 확장자만 달라, 대소문자를 구분하지 않는 macOS 에서 `App.tsx` 가 컴포넌트 대신 데이터 파일을 불러왔다.

**Changed files**
- `frontend/pnpm-lock.yaml`, `frontend/src/chat/exampleQuestionList.ts`(구 `exampleQuestions.ts`), `frontend/src/chat/ExampleQuestions.tsx`, `frontend/src/App.test.tsx`, `CHANGELOG.md`.

**Verify**
- macOS 에서 `cd frontend && pnpm install --frozen-lockfile && pnpm test && pnpm build`: 설치 성공, 테스트 9개 통과, 빌드 성공.

## 2026-12-17 — 채팅 UI(frontend) 추가, src → backend 이름 변경, 답변 글자 스트리밍, 요청 로그

**What**
- `src/` 를 `backend/` 로 옮겼다(`git mv`). pytest `pythonpath` 는 `["backend"]`, import 와 `PROJECT_ROOT` 는 그대로다. README, CLAUDE.md, docstring, `calc_specs.yaml` 주석, `doc/architecture_review.md`, verify-finance-rag 스킬(`SKILL.md`, `features/*.md`, `verify.sh`)의 경로를 고쳤다. CHANGELOG 의 기존 항목과 `doc/problem_solving_history.md` 같은 과거 기록은 두었다.
- `stream_customer_answer()` 가 LangGraph `updates`·`messages`·`values` 를 함께 받는다. 노드마다 `AnswerProgress(step, duration_ms)`, answer 노드의 글자 조각만 `AnswerToken`, 마지막에 정본 `CustomerAnswer` 를 낸다. SSE 순서는 `progress` → `token` 반복 → `answer`, 실패하면 `error`(`message`, `request_id`).
- 키 없는 가짜 모델(`DeterministicFakeChat`)이 `_stream` 으로 한 글자씩 내보내, 키 없이도 토큰 스트림을 확인할 수 있다.
- `CalculationOutcome.tool_label`: `calc_specs.yaml` 의 계산 이름. 계산 카드 제목에 쓴다.
- `backend/api_log/`: `request`(마스킹된 질문만), `step`(소요 시간, 검색어, 필터, 청크 ID·점수, 판정, 재시도, 계산), `answer`, `error` 이벤트를 `backend/logs/YYYY-MM-DD.jsonl` 에 한 줄씩 남긴다. 미들웨어가 호출마다 request_id 를 만들고 `X-Request-ID` 헤더로 준다. 로그 쓰기 실패는 서버 로그에만 남기고 답변은 계속한다. `/api` 도 같은 스트림 경로를 써서 단계 로그가 남는다. `backend/logs/` 는 git 에서 제외한다.
- `frontend/`(Vite + React + TypeScript, pnpm): 답변(고딕)과 약관 원문(명조)을 나란히 두는 대조형 화면. 인용 번호와 조항을 같은 형광펜 색으로 잇고, 900px 미만에서는 원문이 아래에서 올라온다. 진행 상황, 글자 스트리밍, 기준일 선택, 계산 과정 카드, 예시 질문, 안내·상담 연결·거절 답변, 오류와 다시 시도, 접힌 '처리 과정' 개발자 패널을 표시한다. 개발 중에는 Vite 프록시로 FastAPI 에 연결한다.

**Why**
- 고객이 답변과 근거 조항을 바로 대조하고, 개발자가 한 요청의 단계·검색 결과를 request_id 하나로 추적할 수 있게 한다. 백엔드와 프론트엔드를 한 저장소에 두면서 디렉터리 이름이 역할을 말하도록 바꿨다.

**Changed files**
- `backend/`(구 `src/`), `backend/agent/{agent_graph,schemas,llm,calculation_node}.py`, `backend/api_log/{__init__,schemas,log_writer,event_builders,answer_logging}.py`, `backend/run_answer_api.py`, `tests/test_answer_api.py`, `tests/test_api_log.py`, `tests/test_calculation_parameters.py`, `frontend/**`, `pyproject.toml`, `.gitignore`, `README.md`, `CLAUDE.md`, `doc/architecture_review.md`, `.claude/skills/verify-finance-rag/**`, `CHANGELOG.md`.

**Verify**
- `uv run pytest`: 스트림 순서(`progress`×5 → `token`… → `progress` → `answer`, 글자를 이으면 최종 답변), 진행 이벤트에 내부 상태가 빠지는지, 로그의 request→step×6→answer 흐름, 마스킹된 질문만 남는지, 오류 로그, 로그 쓰기 실패 시 답변 유지, `tool_label`.
- `cd frontend && pnpm test && pnpm build`: SSE 조각 결합, 스트림 순서·서버 중단·끊김 오류, 상태 전이, 인용 분리, 인용 클릭 시 같은 색 조항 표시.
- 키와 색인이 없는 환경이라 실제 FastAPI 앱을 검색과 채팅 모델만 스크립트로 바꿔 띄우고 Vite 개발 서버와 Chromium 으로 조항형, 기준일형(2013-07-01 → 2013년 판본), 계산형(466,666원, 근거 문장 형광펜), 근거 없음(거절), 개인정보(마스킹 안내·상담 연결), 서버 중단(오류 → 재시작 → 다시 시도)을 확인했다. request_id 로 `backend/logs` 의 request→step→answer 줄을 따라갔고 원문 전화번호는 로그에 없었다.

## 2026-12-17 — 질문 답변 HTTP API

**What**
- `POST /api`는 질문과 선택 기준일을 받아 답변과 인용 근거를 JSON으로 반환한다.
- `POST /api/stream`은 그래프 단계가 끝날 때마다 SSE `progress` 이벤트를 보낸다. 스트림은 최종 `answer` 또는 실행 실패를 알리는 `error` 이벤트로 끝난다.
- API 서버는 로컬 Qdrant 색인을 시작할 때 열고 종료할 때 잠금을 해제한다.

**Why**
- HTTP 클라이언트에서도 CLI와 동일한 검색·답변 흐름을 사용하고 실행 중 진행 상태를 표시할 수 있게 한다.

**Changed files**
- `src/run_answer_api.py`, `src/agent/{agent_graph,schemas}.py`, `tests/test_answer_api.py`, `pyproject.toml`, `uv.lock`, `README.md`, `CHANGELOG.md`.

**Verify**
- `uv run pytest tests/test_answer_api.py tests/test_agent_graph.py`로 답변 형식, 기준일, 개인정보 마스킹, SSE 순서, 입력 검증, 오류 이벤트를 확인한다.
- 임시 색인과 테스트용 검색 함수로 Uvicorn을 실행해 실제 HTTP 연결에서 검색 완료 전에 진행 이벤트를 받고, 서버 종료 후 색인을 다시 열 수 있음을 확인했다.

## 2026-12-17 — 검색 평가 결과와 답변을 문항별 JSON 으로 저장

**What**
- `src/run_evaluate_retrieval.py`: 실행할 때마다 run 과 문항마다 한 항목씩 JSON 으로 저장하고 마지막 줄에 경로를 출력한다. 기본 경로는 `data/eval/retrieval_{골든 파일 이름}_{YYYYMMDD_HHMMSS}.json` 이고 `--output PATH` 로 바꾼다.
- `expected_answer`(골든 정답)는 항상 저장한다. `--generate-answers` 를 켜면 에이전트의 판정·계산·답변 노드를 그대로 불러 `generated_answer`, `answer_notices`(심의필 만료, 근거 부족 등 답변에 붙는 안내), `evidence_grade` 도 채운다. 답변 호출이 실패하면 로그를 남기고 그 문항의 답변만 `null` 로 둔다.
- `--extract-parameters`: 답변 없이 계산 Tool 과 파라미터만 채운다. `calculate_with_extracted_parameters()` 를 그대로 부른다.
- 두 옵션은 run 마다 상위 `retrieval.top_k`(`policy.yaml`, 8)개 청크를 쓴다. `--top-k` 가 이보다 작아도 8개를 검색한다. 옵션이 없으면 검색 개수는 전과 같다.
- `src/evaluation/schemas.py`: `RetrievalEvaluationRecord`. `src/evaluation/retrieval_json.py`: 항목 생성, 저장, 기본 경로.
- 검색 run 과 rerank run 에 중복되던 채점·출력·누적 코드를 `RetrievalRun` 목록을 도는 반복문 하나로 합쳤다.
- `.gitignore`: 다른 생성 데이터처럼 `data/eval/` 을 제외한다.

**Why**
- 결과를 출력만 해서 실행이 끝나면 문항별 검색 청크, 필터, 계산 파라미터, 답변을 다시 볼 수 없었다.

**주의**
- 파라미터와 답변은 이 평가가 검색한 청크로 만든다. 평가는 기준일로 판본을 고르지 않고 재검색도 하지 않으므로 에이전트의 최종 답변과 다를 수 있다.
- 꺼 둔 단계의 값은 `null` 이다. `--self-query` 를 켰는데 뽑힌 필터가 없으면 `extracted_filters` 는 `{}` 다.

**Changed files**
- `src/run_evaluate_retrieval.py`, `src/evaluation/{schemas,retrieval_json}.py`, `tests/test_retrieval_json.py`, `.gitignore`, `README.md`, `CLAUDE.md`, `.claude/skills/verify-finance-rag/features/evaluate-retrieval.md`, `CHANGELOG.md`.

**Verify**
- `uv run pytest` 203개 통과, 11개 건너뜀(커밋 내용만 꺼낸 폴더라 원본 문서가 없다). 새 테스트 2개는 저장한 JSON 을 다시 읽은 값과 꺼 둔 단계의 `null` 을 확인한다.
- 변경 전후 화면 비교: student 3문항을 `--rerank --rerank-candidate-k 10` 으로 돌려 시간과 마지막 경로 줄만 다른 것을 확인했다(JSON 으로 바꾸기 전 CSV 판에서 확인).
- seed 40문항을 `--self-query --rerank --rerank-candidate-k 10 --generate-answers` 로 1회 돌렸다. 80개 항목의 질문·정답·정답 chunk_id 가 골든 파일과 같고, 답변이 빈 항목은 없다. JSON 으로 다시 계산한 MRR·Recall@5 는 화면의 요약과 같다(rerank 없이 0.664 / 0.825, rerank 후 0.778 / 0.863).
- 생성 답변의 정답 여부는 자동으로 채점하지 않는다.
## 2026-12-17 — 질의응답 에이전트 그래프와 CLI

**What**
- `src/run_answer_question.py "<질문>" [--as-of YYYY-MM-DD]`: 답변, 인용 근거, 안내, 상담 연결, 필터, 계산, 경로, 경과 시간을 출력한다.
- `src/agent/agent_graph.py`, `nodes.py`: preprocess → selfquery → retrieve → grade → (calc → answer | bump_retry → rewrite → retrieve | abstain). 재시도는 `settings.max_retries`(2)까지다.
- `src/calculation/financial_calculators.py`, `law_constants.py`: 계산 함수 10개. `validate_call` 로 인자를 검사해 단위가 틀린 값(적용률 80)과 허용값 밖의 값(`month_rule="경과월수 ÷ 계약월수"`)을 거부한다.
- 계산 파라미터 추출을 두 단계로 바꿨다. `choose_calculation_tool()` 이 질문만 보고 Tool 을 고르고, `extract_calculation_parameters_with_llm()` 이 함수 시그니처와 `calc_specs.yaml` 설명으로 만든 스키마를 채운다. 모든 키가 필수이고 못 찾은 값은 null 이다. 모델이 적던 `missing` 은 없애고 코드가 계산한다.
- `calc_specs.yaml`: `from_question`(질문이 주는 값의 설명), `required_unless`(면제 판정처럼 필수값 없이 판정할 수 있는 조건), `published_as_range` 추가. 단위와 허용값을 설명에 넣었다.
- `src/retrieval/agent_retrieval.py`: 여러 검색어의 RRF 결합, 0건일 때 필터 완화(기준일은 유지), 기준일에 유효한 최신 판 선택. `query_expansion.py`: LLM 키가 없을 때 쓰는 별칭 확장.
- `src/agent/policy.yaml`·`policy.py`(안내 문구와 검색 개수), `personal_information.py`(개인정보 마스킹), `evidence_context.py`(근거 번호와 발행사·시행일 머리줄), `langsmith_tracing.py`, `query_rewriting.py`.
- `run_evaluate_retrieval.py`: `--query-mode {original,rewritten,both} ...`. 여러 방식을 주면 같은 필터와 같은 재작성으로 비교한다.

**Why**
- 검색, 필터, 파라미터 추출 부품은 있었지만 묶는 그래프와 계산 함수가 없어 질문에 답할 수 없었다.
- 추출 프롬프트에 설명만 더했을 때는 실행마다 다른 파라미터가 빠졌다(S30 면제 기준, S31 적용률, S32 잔여일수). 자유 형식 dict 는 빠진 키를 알려 주지 않기 때문이다.
- Tool 을 근거와 함께 고르게 하면 문서의 계산 예시에 끌려 값만 묻는 질문(S25)도 계산했다. 그래서 질문만 보고 고른다.

**레퍼런스와 다른 점**
- 첫 검색은 재작성 없이 원 질문만 쓴다(ADR-005).
- 개인정보는 그래프에 넣기 전에 가린다. 마스킹 정규식에 숫자 경계를 넣어 16자리 카드번호가 주민등록번호로 일부만 가려지지 않게 했다.
- 값이 없으면 0원이 나오던 경우는 계산하지 않는다(연체이자에 지체이자와 연체 개월수가 모두 없을 때, 비급여 입원 보상비율과 통원 공제금액이 없을 때).
- 판정 프롬프트에 "계산 질문은 산식·요율이 있으면 충분", 답변 프롬프트에 "빈칸 항목은 값이 없다고 답하고 예시값을 실제 조건으로 말하지 않기"와 "결론 먼저"를 더했다.
- 쓰는 곳이 없는 정책 항목(`mask_before_retrieval`, `personal_data`, `cannot_execute`)은 옮기지 않았다.

**Changed files**
- `src/run_answer_question.py`, `src/run_evaluate_retrieval.py`, `src/settings.py`, `src/agent/*`(`llm.py`, `self_query.py` 제외), `src/calculation/{financial_calculators,law_constants,schemas}.py`, `src/calculation/calc_specs.yaml`, `src/retrieval/{agent_retrieval,query_expansion,schemas}.py`, `tests/test_{agent_graph,agent_retrieval,calculation_parameters,financial_calculators,personal_information}.py`, `.env.example`, `README.md`, `CLAUDE.md`, `doc/{agent_graph_plan,architecture_review}.md`, `CHANGELOG.md`.

**Verify**
- `uv run pytest` 201개 통과, 11개 건너뜀(워크트리에 `data/raw` 원본 PDF 가 없다).
- 질의 방식과 rerank 비교는 ADR-005 에 있다. seed 40문항에서 이중 질의의 MRR 차이는 −0.016~+0.017 로 반복 실행의 흔들림(0.018) 안이고, rerank 는 0.643 → 0.769 다.
- 실 LLM(`gpt-5.4-mini`/`nano`, rerank 켬): S01·S03·S15·S18·S25 는 1회, S28·S30·S32·S33·S34·S39 는 2회 돌려 답이 모두 정답과 맞았다. S18 은 만료 안내가 붙고, 문서와 무관한 질문은 거절했다. `--as-of 2020-10-22` 는 2013 판(3영업일)으로 답했다.
- **남은 문제(고치지 않음)**
  - S40: 두 번 모두 예시 계산의 1.5% 를 실제 수수료율로 답했다. 정답은 "빈칸이라 값이 없다"이다.
  - S31: 두 번 중 한 번은 적용률 60% 를 뽑지 못해 계산하지 않았다. 다른 한 번은 0.875% 로 맞았지만 설명에서 70% 구간을 잘못 언급했다.
  - S39: 답은 맞지만 두 번 중 한 번은 산출방법서 안내가 붙지 않았다.
  - S34: 근거가 충분한데도 매번 insufficient 로 판정돼 두 번 재검색한다(28~29초).
- LangSmith 전송은 키가 없어 확인하지 못했다.

## 2026-12-17 — 실손 상품명을 실손의료보험으로 통일, self-query 지표 ADR 작성

**What**
- `data/documents.csv`: `sf_silson_2605`, `db_silson_2101` 의 product 를 `실손의료비보험` → `실손의료보험` 으로 바꿨다.
- `src/agent/self_query.py`: 두 이름을 구분하던 프롬프트 규칙 6을 "실손 표현은 모두 실손의료보험" 으로 단순화했다.
- `doc/architecture_review.md`: ADR-004(self-query 필터 지표, 문항별 추출 필터) 추가.

**Why**
- 같은 상품이 두 이름으로 저장돼 product 값 하나로 모두 고를 수 없었다(S36 정답 탈락).

**Changed files**
- `data/documents.csv`, `src/agent/self_query.py`, `doc/architecture_review.md`, `CHANGELOG.md`.

**Verify**
- 전체 재파싱 전후를 스크립트로 비교했다. 4424개 청크의 chunk_id·본문은 같고 두 문서의 product 만 바뀌었다. 두 문서(640개 청크)를 재인덱싱했고 전체 점 수는 3639 그대로다.
- seed: hybrid MRR 0.573, Recall@5 0.775, 34/40. `--self-query` 3회 MRR 0.664 / 0.658 / 0.615, Recall@5 0.825 / 0.800 / 0.775, 38 / 37 / 35문항.
- S36 정답은 이제 필터를 통과하지만 상위 10개에는 없다. 규칙을 넓히면서 S29 정답(product 가 빈 분쟁조정사례)이 새로 탈락한다. 자세한 내용은 ADR-004.
- `uv run pytest` 통과.

## 2026-12-17 — payload 에 review_expiry, synthetic_degraded 추가 (self-query 3단계)

**What**
- `schemas.DocumentRecord`: `review_expiry: str = ""`, `synthetic_degraded: bool = False`(CSV 의 `"true"`/`"false"` 는 Pydantic 이 bool 로 바꾼다).
- `parsing/chunking.ChunkMetadata`, `get_chunk_metadata()`: 두 필드를 청크 meta 에 싣는다.
- `index/schemas.ChunkPointPayload`: `review_expiry: date | None`(빈 문자열 → None, 기존 RFC3339 직렬화에 포함), `synthetic_degraded: bool = False`. `index/qdrant_store`: `review_expiry` 는 DATETIME 인덱스, `synthetic_degraded` 는 BOOL 인덱스(`BOOL_PAYLOAD_FIELDS`).
- `retrieval/query_filters.is_document_review_expired(payload, today)`: 만료 여부는 저장하지 않고 조회 시 `review_expiry < today` 로 계산한다.
- 합성본 제외: `build_qdrant_filter_from_query_filters` / `chunk_payload_matches_query_filters` 에 `synthetic_degraded != true` 를 항상 걸지 않기로 했다. `synthetic_degraded=true` 인 두 문서(`degraded_hana_mortgage_2025`, `degraded_kbstar_deposit_2021`)는 원본 PDF 가 없어 파싱 단계에서 건너뛰어 청크가 0개다. 그래서 정답 청크도 아니고 인덱스에도 없다. 지금 걸면 아무것도 바뀌지 않으면서 "조건 없음 → 필터 None" 경로만 깨진다. 설계 문서는 합성본을 notice 로 알리는 쪽이라 검색에서 빼지 않는다. 필드와 BOOL 인덱스는 있으므로 필요한 호출자가 조건을 더하면 된다.

**Why**
- 답변 단계의 만료·합성본 notice 에 쓸 메타데이터를 payload 에 둔다(`doc/agent_graph_plan.md`).

**Changed files**
- `src/schemas.py`, `src/parsing/chunking.py`, `src/index/{schemas,qdrant_store}.py`, `src/retrieval/query_filters.py`, `tests/test_index_chunks.py`, `tests/test_query_filters.py`, `CHANGELOG.md`.

**Verify**
- payload 의 `review_expiry` RFC3339 직렬화·`synthetic_degraded` bool, `is_document_review_expired`(지남/안 지남/없음)를 테스트했다. `uv run pytest` 186개 통과.
- 재파싱 전 `chunks.jsonl` 을 백업하고 비교 스크립트로 확인했다. 4424개 청크의 chunk_id 순서, text 를 비롯한 모든 필드, 기존 meta 값이 같고 meta 에 두 키만 더해졌다(문제 0건). `review_expiry` 는 kbstar_deposit_2021·shinhan_orakssil_2025·nh_jangbyeong_2026·im_household_2025·im_mortgage_2024 다섯 문서에 있다.
- 재인덱싱하니 점 수가 3655 → 3639 로 바뀌었다. 기존 인덱스가 현재 `chunks.jsonl` 과 이미 어긋나 있었다. 지금 `chunks.jsonl` 에 없는 청크 28개가 있었고, 있어야 할 청크 12개가 빠져 있었으며, 공통 청크 3627개 중 1189개는 text 가 달랐다(예전 청킹 결과). 정답 청크는 하나도 없어지지 않았다.
- 그래서 hybrid 지표가 변경 전 기준선과 같지 않다. seed MRR 0.5677 → 0.5733, Recall@5 0.7500 → 0.7875, 정답 검색 34/40 그대로다. 같은 인덱스로 다시 돌리면 0.5733 / 0.7875 가 그대로 나온다. 차이는 새 meta 필드가 아니라 인덱스를 `chunks.jsonl` 에 맞춘 데서 왔다. 검색 코드는 두 필드를 읽지 않고, BM25 순위(결정적)도 옛 인덱스와 새 인덱스 사이에서 38/40 문항이 달라졌다. student 는 MRR 0.6667, Recall@5 0.5000 그대로다.
- 다시 맞춘 인덱스에서 `--self-query`: seed MRR 0.6567, Recall@5 0.8500, 39/40. student MRR 0.8333, Recall@5 0.8333, 3/3(이번 실행에서는 Q3 필터가 `product=여신거래` 로 맞았다). self-query 결과는 실행마다 조금씩 다르다.

## 2026-12-17 — BM25·hybrid 검색에 필터 연결 (self-query 2단계)

**What**
- `retrieval/bm25_search.py`: `rank_chunks_in_bm25_index` / `search_chunks_by_bm25` 에 `query_filters: QueryFilters | None` 를 더했다. 전체 점수를 내림차순으로 훑으면서 `chunk_payload_matches_query_filters` 를 통과한 청크만 top_k 까지 담는다. 필터가 없으면 이전과 같은 순위를 낸다.
- `retrieval/dense_search.py`: `search_chunks_by_query` 의 `query_filter: models.Filter` 인자를 `query_filters: QueryFilters` 로 바꿨다. 안에서 `build_qdrant_filter_from_query_filters` 로 변환한다. 옛 인자는 호출자가 테스트 하나뿐이라 그 테스트를 옮기고 지웠다.
- `retrieval/hybrid_search.py`: `search_chunks_by_hybrid_query(..., query_filters=None)` 가 dense·BM25 양쪽에 같은 필터를 넘긴다.
- `retrieval/query_filters.py`: `relax_query_filters_one_step()`(날짜는 두고 generation → product → issuer → doc_type 순으로 하나씩 뺌, 더 뺄 게 없으면 None), `keep_latest_document_versions()`(같은 (doc_type, issuer, product) 묶음에서 effective_from 이 가장 늦은 판의 청크만 남김, 날짜 없는 문서는 유지, 순서 유지).
- `run_evaluate_retrieval.py`: `--self-query`. 켜면 질문마다 `extract_query_filters_from_question` 결과를 retriever 에 넘기고, 뽑힌 필터를 출력하며, run 이름이 `<retriever>+selfquery` 가 된다.

**Why**
- 1단계에서 뽑은 필터를 실제 검색에 걸어야 판본·발행사 구분 문항(S15, S19 등)이 좋아진다. relax·keep_latest 는 이후 retrieve 노드가 쓸 부품이다.

**Changed files**
- `src/retrieval/{bm25_search,dense_search,hybrid_search,query_filters}.py`, `src/run_evaluate_retrieval.py`, `tests/test_bm25_search.py`, `tests/test_dense_search.py`, `tests/test_query_filters.py`, `CHANGELOG.md`.

**Verify**
- BM25 필터(점수가 더 높은 다른 발행사 청크를 건너뜀), relax 순서, keep_latest 를 테스트했다. `uv run pytest` 182개 통과.
- 필터 없이 돌린 hybrid 지표: seed 는 변경 전과 같다. 다만 S30 정답 순위가 7 → 6 으로 바뀌어 MRR 이 0.5677 → 0.5683 이 됐다. 원인은 Cloudflare bge-m3 질의 임베딩이 같은 입력에도 1e-4 정도 흔들리는 것이다. 같은 질의를 세 번 dense 검색하면 점수가 매번 다르고 동점 근처 청크 순서가 바뀐다. 옛 BM25 구현과 새 구현의 S30 top 50 은 완전히 같다. student 는 MRR 0.6667, Recall@5 0.5000 으로 같다.
- `--self-query`(gpt-5.4-nano): seed MRR 0.5677 → 0.7061, Recall@5 0.7500 → 0.8125, 정답 검색 34/40 → 39/40. student 는 0.6667 / 0.5000 그대로다. Q3 는 모델이 `product=가계대출` 을 붙여 정답(여신거래 약관)을 잘라낸다.

## 2026-12-17 — 질문 → 검색 필터(self-query) 추출 (self-query 1단계)

**What**
- `src/retrieval/schemas.py`: `QueryFilters`(`doc_type`, `issuer`, `product`, `generation`, `effective_on` = `"latest"` 또는 ISO 날짜). seed golden 의 `expected_filters` 와 같은 모양이다.
- `src/retrieval/query_filters.py`: `normalize_filter_date()`(`2021-03` → 그 달 말일, `2020.10.22`·`2020년 10월 22일` → ISO, `2021` → 12-31, `latest` 그대로, 해석 불가 → None), `build_qdrant_filter_from_query_filters()`(문자열 필드는 `MatchValue`, 기준일은 "effective_from 이 없거나 ≤ D" 그리고 "effective_to 가 없거나 ≥ D" 를 중첩 `should` 로, `latest` 는 조건 없음, 조건이 없으면 None), 같은 뜻의 파이썬 술어 `chunk_payload_matches_query_filters()`.
- 날짜 없음 판정은 계획의 `IsNullCondition` 대신 `IsEmptyCondition` 을 쓴다. payload 는 `exclude_none=True` 로 저장돼 빈 날짜 키가 아예 없고, `IsNull` 은 키가 있고 값이 null 일 때만 맞는다. 로컬 Qdrant 에서 날짜 없는 점 2개에 `IsNull` 은 0개, `IsEmpty` 는 2개가 맞았다.
- `src/agent/self_query.py`: `load_filter_value_vocabulary()`(documents.csv 가 아니라 인덱스 payload 의 고유값), `build_self_query_prompt()`, `drop_values_outside_vocabulary()`, `normalize_query_filter_dates()`, `extract_query_filters_from_question()`(small 모델 + `with_structured_output(SelfQueryOutput)`, 호출 실패 시 빈 필터). `agent/schemas.py` 에 `FilterValueVocabulary`, `SelfQueryOutput`. 가짜 모델의 `selfquery` 응답에서 `rewritten_query` 를 뺐다(rewrite 노드 몫).
- `evaluation/schemas.py`: `GoldenQuestion.expected_filters`, `SelfQueryEvaluationResult`. `src/run_evaluate_self_query.py`: seed + student 질문마다 필터를 뽑아 기대 필터와 키별로 비교하고, 정답 청크 payload 가 필터를 통과하는 비율(정답 청크 보존율)을 낸다. 기존 평가 스크립트처럼 결과는 stdout 에만 쓴다.

**Why**
- `search_chunks_by_query` 가 필터를 받지만 질문에서 필터를 뽑는 코드가 없었다. 판본(시행일)·발행사를 구분해야 하는 문항이 필터 없이는 현행본·다른 발행사 문서에 밀린다.
- 틀린 필터는 정답을 잘라내므로 핵심 지표는 키 일치율이 아니라 정답 청크 보존율이다.

**Changed files**
- `src/retrieval/{schemas,query_filters}.py`, `src/agent/{self_query,schemas,llm}.py`, `src/evaluation/schemas.py`, `src/run_evaluate_self_query.py`, `tests/test_query_filters.py`, `tests/test_self_query.py`, `CHANGELOG.md`.

**Verify**
- 날짜 정규화, 빈 필터 → None, issuer + 기준일 필터를 인메모리 Qdrant 에 걸었을 때 유효한 판과 날짜 없는 문서만 남는지, 파이썬 술어의 기간 안/밖, 가짜 모델·고정 응답 스텁·모델 예외를 테스트했다. `uv run pytest` 179개 통과.
- `uv run python src/run_evaluate_self_query.py`(gpt-5.4-nano)로 프롬프트 규칙을 세 번 고쳤다. 정답 청크 보존율 43/54(79.6%) → 49/54(90.7%) → 49/54 → 51/54(94.4%, 두 번 돌려 둘 다 94.4%).
- 남은 탈락: S36(질문은 '실손의료보험' 이라 쓰지만 정답은 '실손의료비보험' 으로 적힌 보험사 약관에도 있다. product 하나로는 두 이름을 함께 못 고른다), Q3(일반어 '대출' 에서 `product=가계대출` 을 붙인다). 실행마다 S26·S39 같은 문항이 한 번씩 흔들린다(nano 모델의 비결정성).
- 스모크: 같은 필터로 dense 검색하면 S15 상위 10개가 모두 `hana_credit_terms_2013`(필터 없이는 2024 판 3개, 2013 판 1개), S19 는 `kakao_deposit_special_2019` 만 남는다.

## 2026-12-17 — 계산 파라미터 추출 (에이전트 그래프 1단계)

**What**
- `doc/agent_graph_plan.md`의 calc 노드 중 파라미터 추출 부분만 먼저 옮겼다. 계산 함수(`financial_calculators.py`), `law_constants.py`, Tool 호출, 그래프 노드는 아직 없다.
- `src/calculation/calc_specs.yaml`: 레퍼런스 원본. `function`은 `financial_calculators.<이름>`으로 바꿨다. `calculation_specs.load_calculation_specs()`가 `CalculationSpecs`(`calculators`, `not_calculable`)로 읽는다.
- `src/agent/calculation_node.py`: `extract_calculation_parameters_with_llm()`(Tool 목록·계산 불가 항목을 넣은 추출 프롬프트 + `with_structured_output(method="function_calling")`), `normalize_extracted_calculation_parameters()`(missing 을 필수 파라미터 이름으로 좁힘 → 질문에 값이 없으면 질문이 줘야 할 필수 항목을 missing 에 추가 → 문자열 숫자 변환), `question_gives_calculation_values()`, `looks_like_calculation_question()`.
- `src/agent/llm.py`: `get_chat_model_for_role()`(`"provider:model"` + `init_chat_model`, 키가 없으면 `DeterministicFakeChat`), `is_fake_chat_model()`. `src/settings.py`: LLM 설정만 둔다.
- 레퍼런스와 달리 문자열 숫자 변환을 Tool 호출 시점이 아니라 정규화 단계에서 한다. 이후 노드는 변환된 params 를 그대로 넘긴다.

**Why**
- LLM 에게는 파라미터 추출만 맡기고 계산은 순수 함수가 한다. 그래프 전체보다 먼저, 추출 결과를 실제 문서로 확인할 수 있는 가장 작은 단위다.

**Changed files**
- `pyproject.toml`, `uv.lock`(`langchain`, `langchain-openai`, `pydantic-settings`, `pyyaml`), `src/settings.py`, `src/agent/{__init__,llm,schemas,calculation_node}.py`, `src/calculation/{__init__,schemas,calculation_specs}.py`, `src/calculation/calc_specs.yaml`, `tests/test_calculation_parameters.py`, `CHANGELOG.md`.

**Verify**
- `question_gives_calculation_values`(금액 있음 / 연도만 / 날짜·조항만), 문자열 숫자 변환, missing 좁히기, 질문에 값이 없을 때 예시 금액 차단을 테스트했다. `uv run pytest` 162개 통과.
- 실 LLM(`openai:gpt-5.4-mini`)으로 seed_golden 계산 문항을 hybrid 검색 top 6 → 추출 → 정규화했다.

| 문항 | 결과 |
|---|---|
| S32 중도상환해약금 | 정확. amount 1억, fee_rate_pct 1.4, days 365/1095. 모델이 적은 `rate_pct` missing 은 정규화에서 빠졌다 |
| S34 해외이용 청구금액 | 정확. 네 값 모두 |
| S39 해약환급금 | 정확. tool 을 비우고 산출방법서 영역이라고 적었다 |
| S31 중도해지이율 | 틀림. base 5.0, ratio 0.6 은 맞지만 `months_elapsed=7`, `months_contract=24` 를 빼먹었고 `month_rule` 에 '경과월수 ÷ 계약월수' 를 넣었다 |
| S33 연체이자 | 틀림. `overdue_interest_amount=500000`, `months_overdue=2` 를 빼먹었다(기본값이면 0원) |
| S30 면제 여부 | 틀림. 면제 판정(`waiver_months=3`, `months_to_maturity=1`)을 뽑지 않았고, 문서 예시 금액 1억을 amount 로 넣었으며, `fee_rate_pct` 를 빈 문자열로 넣었다 |

- 틀린 세 문항의 공통 원인: 프롬프트의 Tool 목록이 `required` 와 `from_document` 이름만 보여 준다. 질문에서 와야 하는 선택 파라미터(경과·계약 월수, 연체 개월수, 만기까지 남은 개월수)는 모델이 이름을 모른다.

## 2026-12-17 — bge-reranker-v2-m3 재정렬과 평가 비교 옵션

**What**
- `src/retrieval/rerank.py`: `BAAI/bge-reranker-v2-m3`를 sentence-transformers `CrossEncoder`로 로컬에서 실행해 (질문, 청크 본문) 쌍에 점수를 매기고 다시 정렬한다. 반환하는 청크의 `score`는 rerank 점수(0~1)다. 동점은 검색 순서를 유지한다.
- GPU(MPS/CUDA)에서는 fp16, CPU에서는 fp32로 올린다. `max_length=1024`, `batch_size=8`.
- 모델은 로컬 캐시에서 먼저 읽고(`local_files_only=True`), 캐시에 없을 때만 Hub에서 받는다.
- `src/run_evaluate_retrieval.py`: `--rerank`, `--rerank-candidate-k`(기본 50) 추가. `--rerank`를 주면 질문마다 후보를 한 번만 검색하고, 같은 후보로 `<retriever>`와 `<retriever>+rerank` 결과를 함께 출력한 뒤 요약도 두 줄씩 출력한다. rerank 쪽 경과 시간은 검색 시간에 rerank 시간을 더한 값이다.
- `evaluate_question_retrieval()`를 `score_question_retrieval()`로 바꿨다. 검색과 시간 측정은 `main()`이 하고, 이 함수는 순위와 지표만 계산한다.

**Why**
- hybrid는 정답을 상위 10개 안에 가져오지만 1위로 올리지 못하는 문항이 많았다(ADR-002, BM25 1위 정답이 hybrid에서 2~5위로 밀린 문항 5개).
- 모델을 캐시에 받아 둔 상태에서도 `CrossEncoder()` 생성 중 Hub 메타데이터 요청(SSL read)에서 10분 넘게 멈췄다. `sample`로 메인 스레드가 `SSL_read`에서 대기하는 것을 확인했다.
- fp32는 이 장비(16GB, 스왑 14GB 사용 중)에서 모델을 MPS에 올리지 못하고 멈췄다. fp16은 MPS 메모리 2.26GB로 동작했다.

**Changed files**
- `pyproject.toml`, `uv.lock`(`sentence-transformers`, `torch`, `transformers`), `src/retrieval/rerank.py`, `src/run_evaluate_retrieval.py`, `tests/test_rerank.py`, `README.md`, `CLAUDE.md`, `CHANGELOG.md`.

**Verify**
- `sort_chunks_by_rerank_scores()`의 정렬, 점수 교체, top_k 자르기, 동점 순서를 검증했다. `uv run pytest` 156개 통과.
- 가장 긴 청크 50개와 질문을 합친 토큰 수는 최대 807개라 `max_length=1024`에서 잘리지 않는다.
- `seed_golden.jsonl`(40문항), `--retriever hybrid --rerank` 결과. hybrid 행은 ADR-002 수치와 같다.

| run | 정답 검색 | MRR | Recall@5 | 경과 중앙값 |
|---|---:|---:|---:|---:|
| hybrid | 34/40 | 0.5683 | 0.7500 | 0.46초 |
| hybrid+rerank | 37/40 | 0.6309 | 0.7750 | 16.3초 |

- 1위로 오른 문항: S01·S02·S05·S06·S22·S25. 상위 10개 밖에서 들어온 문항: S13(7위), S17(8위), S40(5위).
- 내려간 문항: S16·S31(1→5위), S33(3→5위), S20(3→4위), S30(6→10위).
- 경과 시간은 스왑이 거의 찬 상태에서 잰 값이라 지연 시간 비교에는 쓰지 않는다. 같은 장비에서 별도 프로세스로 가장 긴 청크 50개를 재정렬하면 20초가 걸렸다.

## 2026-12-17 — Kiwi BM25 검색과 RRF 하이브리드 검색

**What**
- `src/retrieval/bm25_search.py`: Qdrant 컬렉션의 payload 전체를 scroll로 읽어 BM25(`rank_bm25.BM25Okapi`) 색인을 컬렉션별로 한 번 만든다. dense 검색과 같은 chunk_id 집합을 쓴다.
- 토큰화는 `제 15 조`·`제4조의2`·`제015조`를 `제15조`·`제4조의2`로 정규화한 뒤 원문에서 지우고, 나머지를 Kiwi로 형태소 분석해 NNG·NNP·NR·VV·VA·XR·SL·SN·SH만 남긴다. 불규칙 활용 태그(`VV-I` 등)는 `-` 앞 기본 태그로 비교하고, SN 끝의 `.`(`2024.`)은 지운다. 사용자 사전과 별도 숫자 정규식은 쓰지 않는다.
- `src/retrieval/hybrid_search.py`: dense와 BM25에서 각각 상위 50개를 받아 RRF(`1 / (60 + rank)` 합)로 합치고 top_k를 반환한다. 동점은 먼저 나온 순서를 유지한다.
- `src/run_evaluate_retrieval.py`: `--retriever {dense,bm25,hybrid}` 추가. 기본값은 `hybrid`로 바뀌었다. 기존 dense 평가는 `--retriever dense`로 실행한다. 요약에 실행한 retriever 이름을 출력한다.
- `src/index/qdrant_store.py`: `load_all_chunk_payloads()` 추가.

**Why**
- dense 검색만으로는 조항 번호, 상품명, 숫자처럼 정확히 일치해야 하는 키워드 질의를 놓친다. 조항 번호의 숫자를 Kiwi가 다시 `15`로 쪼개면 같은 숫자가 두 번 세어져서 먼저 표준 토큰으로 바꾼다.

**Changed files**
- `pyproject.toml`, `uv.lock`(`kiwipiepy`, `rank-bm25`), `src/index/qdrant_store.py`, `src/retrieval/{bm25_search,hybrid_search}.py`, `src/run_evaluate_retrieval.py`, `tests/test_{bm25,hybrid}_search.py`, `README.md`, `CLAUDE.md`, `CHANGELOG.md`.

**Verify**
- `tokenize_korean_text_for_bm25()`, `rank_chunks_in_bm25_index()`, `fuse_retrieved_chunks_by_reciprocal_rank()`를 검증했다. `uv run pytest` 154개 통과.
- 로컬 컬렉션 `finance_chunks_bge_m3`의 3,655개 청크로 BM25 색인을 만드는 데 5.0~5.3초(3회)가 걸렸다. 대부분 Kiwi 토큰화 시간이다(8스레드 3.6초, 1스레드 17.9초). 첫 질문의 경과 시간에 색인 생성 시간이 포함된다.
- `student_q.jsonl`(3문항) 결과. 문항 수가 적어 방향만 확인하는 용도다.

| retriever | 정답 검색 | first_rank | MRR | Recall@5 |
|---|---:|---|---:|---:|
| dense | 2/3 | Q1=1, Q2=2, Q3=None | 0.5000 | 0.5000 |
| bm25 | 3/3 | Q1=1, Q2=3, Q3=8 | 0.4861 | 0.5000 |
| hybrid | 2/3 | Q1=1, Q2=1, Q3=None | 0.6667 | 0.5000 |

- Q3 정답은 dense 26위, BM25 8위라 RRF 점수(1/86 + 1/68)가 상위 10개에 들지 못했다.
- `seed_golden.jsonl`은 세 retriever 모두 정답 청크 80개 중 24개가 색인에 없어 `Gold chunk ids not found in finance_chunks_bge_m3` 오류로 중단된다. gold_chunk_ids를 갱신해야 비교할 수 있다.

## 2026-12-01 — 열린 PDF 표 보완과 단일 열 판정

- `complete_open_sided_table()`에서 기존 표보다 30pt 이상 뻗은 가로 구분선이 세 개 이상이면 확장을 시도한다. 원래 표를 가로지르는 안쪽 구분선을 보존하고, 행 높이의 90% 이상을 덮는 세로선과 양 끝을 경계로 사용한다. 명시 경계에서 표가 하나로 검출되고, 서로 다른 값이 두 칸 이상 있는 행과 기존 표 밖의 텍스트가 확인되면 보완을 적용한다.
- `extract_table_regions_as_sentences()`는 모든 후보를 먼저 보완하고, 보완된 표에 포함된 후보와 단일 열 본문 박스를 차례로 제외한 뒤 행 문장으로 변환한다. 오른쪽이나 왼쪽 일부만 감지된 표에서 항목과 설명을 같은 행에 담기 위해 이 순서를 적용했다.
- 변경 파일은 `src/parsing/{schemas,pdf_tables,parsers}.py`, `tests/test_parsers.py`다. 카카오 5쪽, 삼성화재 실손 16쪽, iM 가계대출 2·7쪽, KB 약관 7·10쪽과 뒤에서 보완된 표에 포함된 앞선 후보의 제거를 검증했다. 전체 테스트 147개가 통과했다.
- 원본이 있는 문서 49개를 파싱해 `data/parsed/`의 텍스트와 보고서, `data/chunks/chunks.jsonl`을 갱신했다. 원본이 없는 `degraded_hana_mortgage_2025`와 `degraded_kbstar_deposit_2021`은 건너뛰었다.
- 스키마 이동 직후의 파싱 결과와 PDF 30개 1,359쪽을 대조했다. 기본 파서의 보완 표는 25건이고, 최종 페이지 텍스트는 17쪽에서 바뀌었다. 출력 필드가 `열 1` 하나인 표 문장은 54개에서 53개로, 청크는 4,438개에서 4,424개로 줄었다.
- 알려진 한계로 카카오 정기예금 1쪽과 DB 실손 18쪽에는 병합 셀에 걸친 행·열 관계가 일부 복원되지 않는다.

## 2026-12-01 — 실제 페이지 간격으로 쪽 번호 확인

**What**
- 페이지 위·아래 세 줄에서 같은 쪽 번호 형식의 `표기 번호 − 실제 페이지 번호`를 페이지당 한 번 집계. 가장 많이 일치한 차이가 동률이면 보존. 번호 단독 줄은 2쪽부터, 문구를 동반한 번호는 기존 최소 3쪽과 30% 기준을 충족할 때 제거.
- 번호 표식에서 현재 쪽 번호만 비교 키로 바꾸고 `12 / 30`의 전체 쪽 수나 일반 문구의 숫자는 유지. 일반 반복 줄은 공백을 정리한 텍스트로 비교.

**Why**
- 기존 숫자 단독 줄 제거가 표의 `41`과 본문의 `p.25` 같은 참조에도 적용됐기 때문.

**Changed files**
- `src/parsing/chunking.py`, `tests/test_chunking.py`, `CHANGELOG.md`. 기존 JSONL 두 곳의 레이아웃 파서 청크를 재생성.

**Verify**
- `find_page_number_offsets()`와 `find_page_number_lines()`에서 일정한 차이, 누락된 페이지의 간격, 오름차순이지만 간격이 다른 값과 표 숫자 보존을 확인. `uv run --locked pytest -q` 142개 통과.
- 동일한 `pymupdf_layout_pdfplumber_text` 파싱본 30개에서 반복 제거 적용 전과 최종 결과를 대조. 기존 제거 줄 중 179줄을 보존하고 반복 머리말·꼬리말 213줄을 추가 제거. `knia_18259`의 번호 포함 꼬리말 25줄 제거와 `knia_3500_scan` 3쪽의 `41` 보존을 확인.

## 2026-12-01 — PDF 표로 감지된 본문 박스 제외

**What**
- 행마다 비어 있지 않은 셀 텍스트를 양끝 공백 제거 후 중복 없이 센다. 모든 행에서 그 수가 1 이하인 후보는 표 영역을 만들기 전에 건너뛰어 기존 본문 추출 흐름으로 읽는다.

**Why**
- `knia_18259` 10쪽에서 맞닿은 음영 본문과 겹친 용어 박스가 16행 2열 표로 변환되면서 조문에 `열 1:`이 붙고 용어 설명이 중복됐다.

**Changed files**
- `src/parsing/pdf_tables.py`, `src/parsing/parsers.py`, `tests/test_parsers.py`, `CHANGELOG.md`.
- `data/parsed/knia_18259_*.txt` 3개를 재생성했다. 현재 기본 파서 결과는 10~15쪽만 바뀌었고, 비교용 두 파서 결과는 이전 파일과 일치했다.

**Verify**
- `count_distinct_filled_cells_in_row()`와 `extract_page_text_with_pymupdf_layout()`을 검증했다. `uv run --locked pytest -q` 140개 통과.
- `knia_18259`는 21개 → 10개. 10쪽 제8조와 `【통신판매계약】`이 본문으로 나오고, 4쪽의 8열 표 두 개, 7쪽 공제금액 표, 12쪽의 7열 표 두 개와 20쪽 적립이율 표가 유지됐다. 12쪽 연금수령한도 수식은 본문 추출 후 해당 제목보다 먼저 나온다.
- `data/raw`와 `data/bundled`의 PDF 30개, 1,359쪽에서 `find_tables()` 후보 1,384개를 비교했다. 실제 표 문장을 생성하는 영역은 1,192개 → 838개였다. `knia_18259`를 제외하면 1,171개 → 828개다. 유지된 모든 영역의 행 문장이 기존과 일치했다.
- [기존 표 유형 조사](doc/problem_solving_history.md#2026-11-30--감지된-표의-유형-정리-처리-방식-미적용)의 유형을 기준으로 대조했다. 일반 격자(ABL 54쪽, 하나 주택담보대출 9쪽 상환표), 숫자 중심, 긴 문장 셀은 모두 유지됐다. NH 항목-설명, DB 17쪽 `구분 / 필요서류 / 비고` 머리행, 실손 표준약관 지급률·점수와 긴 보상 문장, 하나카드 개정 비교표도 확인했다.
- 제외된 354개는 1열 박스 264개, 1행 띠 53개, 병합 셀이 많은 영역 18개, 빈 칸이 많은 영역 17개, 2열 항목-설명으로 분류된 영역 2개였다. 부분 감지된 실제 표도 포함된다. 카카오뱅크 정기예금 5쪽의 왼쪽 항목만 감지된 영역은 일반 본문에서 설명과 이어졌고, 신한 오락실 적금 3쪽은 금리 그래프에서 감지된 영역이 제외돼도 상위 표에서 읽혀 페이지 출력이 같았다. DB 17쪽의 일부 본문 줄은 배치가 달라졌다.

| 표 영역 수가 바뀐 문서 | 적용 전 → 적용 후 |
|---|---:|
| `abl_cancer_2404` | 218 → 76 |
| `db_silson_2101` | 98 → 48 |
| `hana_credit_terms_2024_table` | 2 → 1 |
| `kakao_deposit_2026` | 13 → 4 |
| `kakao_deposit_special_2019` | 10 → 3 |
| `kakao_deposit_terms_2024` | 1 → 0 |
| `kbstar_deposit_2021` | 16 → 12 |
| `knia_18259` | 21 → 10 |
| `knia_7000` | 59 → 52 |
| `sf_realestate_loan_2026` | 30 → 15 |
| `sf_silson_2605` | 143 → 88 |
| `shinhan_orakssil_2025` | 13 → 11 |
| `sonsa_silson_std_2024` | 73 → 64 |
| `law_silson_std` | 390 → 349 |

## 2026-12-01 — 반복 머리말·꼬리말 제거

**What**
- 목차를 제거한 사용 가능 페이지의 위·아래 세 줄에서 40자 이하 비교 키를 페이지당 한 번씩 집계. 최소 3쪽과 30% 기준을 모두 만족하는 키의 원문 줄을 가장자리에서 제거.
- 공백·숫자 정규화는 비교 키 생성에 사용. 조문 헤더, 검증 중 확인한 표 제목과 하이픈 가림 줄을 보호하고, 기존 쪽 번호 줄 제거와 빈 줄 정리 뒤에 청크 오프셋을 계산.

**Why**
- `- 10 - KB손해보험`처럼 쪽 번호가 문서명과 함께 나오는 줄을 청크에서 제거하면서 본문 숫자와 공백을 보존하기 위해.

**Changed files**
- `src/parsing/chunking.py`, `tests/test_chunking.py`, `CHANGELOG.md`.

**Verify**
- `find_repeated_header_footer_keys()`, `remove_repeated_header_footer_lines()`, `chunk_document()`의 정규화, 반복 기준, 원문 보존 및 원래 쪽 번호를 테스트. `uv run --locked pytest -q` 135개 통과.
- `data/parsed` 파싱본 113개에서 제거 키와 원문 줄을 검토. 기존 문서 범위로 청크 JSONL 두 곳을 재생성하고 `knia_18259`의 번호가 붙은 `KB손해보험` 꼬리말이 청크에서 26회에서 0회로 줄었음을 확인. 전체 청크는 4,440개에서 4,433개로 변경.

## 2026-12-01 — 검색 함수를 평가 함수에 주입

**What**
- `main()`에서 검색 개수와 컬렉션 이름을 `functools.partial`로 묶어 `evaluate_question_retrieval()`에 전달.

**Why**
- 평가 함수가 질문 문자열만 넘겨 검색을 호출할 수 있도록 검색 설정을 진입점으로 이동.

**Changed files**
- `src/run_evaluate_retrieval.py`.

**Verify**
- 고정 검색 결과로 CLI의 컬렉션 전달, 결과 개수 제한, Recall@5 계산을 확인.

## 2026-12-01 — 검색 평가에 MRR과 Recall@5 추가

**What**
- 문항별 결과에 `reciprocal_rank`와 `recall_at_5`를 추가하고, CLI 요약에 문항 평균 MRR과 Recall@5를 출력.
- `top_k`가 5보다 작아도 Recall@5 계산에는 상위 5개까지 조회.

**Why**
- 첫 정답의 순위와 함께 상위 5개 결과가 전체 정답 청크를 얼마나 찾았는지 평가하기 위해.

**Changed files**
- `src/run_evaluate_retrieval.py`, `src/evaluation/retrieval_evaluation.py`, `src/evaluation/schemas.py`.

**Verify**
- 검색 결과를 고정해 여러 정답, 미검색 문항, `top_k < 5`, 문항 평균을 확인하고 `uv run --locked pytest -q` 실행.

## 2026-12-01 — Golden question 스키마 확장

**What**
- `GoldenQuestion`에 seed 데이터의 근거, 답변 유형, 필터, 답변 가능 여부, 기준일과 메모 필드를 추가하고 기존 학생 질문의 `gold_chunk_ids`도 유지.
- seed 근거의 문서 ID는 chunk ID와 다른 의미이므로 별도 모델로 보존. 향후 필드는 보존하도록 허용.

**Why**
- `seed_golden.jsonl`과 `student_q.jsonl`을 같은 질문 모델로 읽을 수 있도록.

**Changed files**
- `src/evaluation/schemas.py`.

**Verify**
- seed와 student JSONL의 모든 행을 같은 모델로 검증.

## 2026-11-30 — 골든 문항 기반 dense 검색 평가 추가

**What**
- `src/run_evaluate_retrieval.py`: `data/golden/student_q.jsonl`의 문항마다 dense 검색(top-k, 기본 10)을 실행하고, 정답 청크별 순위·`first_rank`·경과 시간·상위 5개 미리보기를 콘솔에 출력. 마지막에 문항별 `first_rank` 요약.
- 실행 전 정답 청크가 컬렉션에 실제로 있는지 확인하고, 없으면 오류로 중단 (재청킹으로 ID가 바뀌었을 때 조용히 "못 찾음"으로 집계되는 것을 방지).
- `src/evaluation/` (`GoldenQuestion`, `QuestionRetrievalResult`, 순위 계산 함수), `index/qdrant_store.find_unindexed_chunk_ids` 추가.

**Why**
- 검색 방식(BM25 추가, 파서 변경 등)을 바꿀 때 같은 문항으로 정답 순위를 비교하기 위해.

**Changed files**
- `src/evaluation/` (신규), `src/run_evaluate_retrieval.py` (신규), `src/index/qdrant_store.py`, `tests/test_retrieval_evaluation.py` (신규)

**Verify**
- `uv run pytest -q` 통과.
- `uv run python src/run_evaluate_retrieval.py`: Q1=1, Q2=2(정답 2개 중 kakao 2위, kbstar 6위), Q3=상위 10개에 없음.

## 2026-11-30 — 형식만 다른 중복 문서를 인덱스에서 제외

**What**
- `run_index_chunks.py`에 `EXCLUDED_DOC_IDS`(`kakao_deposit_2026_txt`, `law_silson_std_hwp`)를 추가하고, 인덱싱 전에 해당 문서 청크를 제외.
- 기존 컬렉션에서 두 문서를 `--delete-doc`으로 삭제 (4,440 → 3,655 포인트).

**Why**
- 같은 원본을 다른 형식으로 파싱한 문서가 함께 인덱싱되면, 같은 내용이 상위 검색 결과를 중복으로 차지하고 평가 시 정답과 다른 ID로 집계됨. PDF 정본만 남김 (hwp는 목차에 깨진 문자도 있음). 파싱 결과는 유지하고 검색 인덱스에서만 제외.

**Changed files**
- `src/run_index_chunks.py`

**Verify**
- `exclude_chunks_of_excluded_docs(load_chunks_from_jsonl())` 결과 3,655개로 컬렉션 포인트 수와 일치.

## 2026-11-30 — 질의 기반 dense 검색 추가

**What**
- `src/retrieval/dense_search.py`: `search_chunks_by_query(query, top_k, query_filter, collection_name)`가 질의를 Cloudflare bge-m3로 임베딩한 뒤 Qdrant `dense` 벡터로 top-k 검색. 로컬 Qdrant 클라이언트와 자격 증명은 프로세스당 한 번만 생성.
- `index/cloudflare_embedding.embed_query_with_cloudflare_bge_m3`, `index/qdrant_store.search_chunks_by_dense_vector`, 결과 스키마 `index/schemas.RetrievedChunk`(score + `ChunkPointPayload`) 추가.

**Why**
- 인덱싱한 청크를 질의와 메타데이터 필터로 찾고, 이후 Recall@k 평가와 BM25 hybrid의 기준선으로 쓰기 위해.

**Changed files**
- `src/retrieval/` (신규), `src/index/cloudflare_embedding.py`, `src/index/qdrant_store.py`, `src/index/schemas.py`, `tests/test_dense_search.py` (신규)

**Verify**
- `uv run pytest -q` 121개 통과. 가까운 순서 정렬, payload 스키마 복원(시행일 포함), 메타데이터 필터 적용을 검증(임베딩은 테스트에서 대체).

## 2026-11-30 — 청크 임베딩(Cloudflare bge-m3)과 Qdrant 인덱싱 추가

**What**
- `src/run_index_chunks.py`: `chunks.jsonl`을 읽어 Cloudflare Workers AI `@cf/baai/bge-m3`로 dense 벡터(1024차원)를 만들고, 로컬 Qdrant(`data/index/qdrant`)의 `finance_chunks_bge_m3` 컬렉션에 저장. `--only`, `--chunks-path`, `--collection`, `--delete-doc` 지원.
- `src/index/schemas.py`: payload 스키마 `ChunkPointPayload`(청크 필드 + 펼친 문서 메타데이터, 시행일은 RFC3339, 빈 값은 payload에서 제외)와 Cloudflare 응답 스키마.
- `src/index/cloudflare_embedding.py`: 32개 단위 배치 호출, 429/5xx/네트워크 오류 재시도, 응답 개수·차원 검증.
- `src/index/qdrant_store.py`: named vector `dense`(Cosine), keyword/datetime payload 인덱스, `uuid5(chunk_id)` 포인트 ID, `doc_id` 단위 삭제 후 upsert.
- `chunking.load_chunks_from_jsonl` 추가. 임베딩 입력은 `chunk.text` 원문(메타데이터 헤더 없음).

**Why**
- 파싱과 인덱싱을 jsonl 경계로 분리해 파싱 없이 재인덱싱하고, 재파싱으로 사라진 청크가 컬렉션에 남지 않게 하기 위해. jsonl에 없는 문서는 건드리지 않아 `--only` 파싱 결과로 다른 문서가 지워지지 않음.
- BM25(sparse)는 이후 같은 컬렉션에 named sparse vector로 추가할 예정.

**Changed files**
- `src/index/` (신규), `src/run_index_chunks.py` (신규), `src/chunking.py`, `tests/test_index_chunks.py` (신규), `pyproject.toml`, `uv.lock` (qdrant-client, httpx, python-dotenv), `.gitignore`, `.env.example`

**Verify**
- `uv run pytest -q` 119개 통과. 포인트 ID 결정성, 날짜 직렬화, 응답 검증, 문서 재인덱싱 시 오래된 청크 삭제, 시행일 범위 필터를 검증.
- 전체 4,440개 청크가 `ChunkPointPayload`로 검증되는지 확인.
- 실제 임베딩: `.env`에 Cloudflare 자격 증명 설정 후 `uv run python src/run_index_chunks.py` (미실행).

## 2026-11-30 — 문서 파싱을 LangGraph로 전환

**What**
- 기본 파싱과 판정 후 필요한 PDF 재추출·OCR 캐시 분기를 병렬 실행하고, 선택된 분기 결과를 한 번 합류. OCR 캐시는 원본 SHA-256 검증 후 사용하며, 재추출·OCR에서 통과하지 못한 쪽은 LLM 인터페이스로 전달.
- 통과한 쪽만 원래 쪽 번호로 청킹. 문서 리포트는 재추출·OCR 대상, LLM 시도, 최종 실패 쪽을 집계하고, 쪽별 리포트는 채택한 추출기와 시도 순서를 기록.

**Why**
- 일부 쪽의 추출 실패 때문에 복구 가능한 쪽을 버리지 않으면서 최종 텍스트의 출처를 확인하기 위해.

**Changed files**
- `src/parsing/`, `src/graph/`, `src/schemas.py`, `src/run_parse_documents.py`, `src/chunking.py`, `src/analysis/`의 파싱 모듈 사용 스크립트, `pyproject.toml`, `uv.lock`, 파싱 관련 테스트.

**Verify**
- 폴더 이동 직후 기존 테스트 82개 통과. `law_fcpa_xml`과 `knia_3500_scan`의 결과 파일 6개를 실행 시간 열을 제외하고 이동 전과 비교.
- `uv run --locked pytest -q` 110개 통과. 분기, 병렬 합류 1회, 쪽 번호 유지, SHA-256 불일치 및 누락 캐시, LLM 실패를 검증.
- `uv run python src/run_parse_documents.py --only knia_3500_scan degraded_kbstar_deposit_2021 degraded_hana_mortgage_2025` 실행. `knia_3500_scan`은 OCR 캐시로 8쪽 복구 후 청크 9개 생성. 열화 문서 두 건은 원본 PDF가 없어 건너뜀.

## 2026-11-26 — PDF 읽기 순서와 글자 추출 결합

**What**
- `pymupdf_layout_pdfplumber_text`에서 회전을 보정한 PyMuPDF 블록 순서에 pdfplumber 글자를 배정. 표 앞뒤의 본문을 유지하고 각 표는 마크다운으로 한 번 출력.
- 표 밖의 블록에서 위쪽 역행이 3번 이상이면 XY-cut으로 재정렬. 페이지 CSV에 `page_reading_order`를 기록.
- 판정 지표 계산에서는 생성된 마크다운 표의 구분 문법을 제외. 파싱 결과와 청크에는 표 마크다운을 포함.

**Why**
- 두 단이 섞이는 문제와 PyMuPDF 전체 페이지 추출에서 발생한 한글 공백 소실을 함께 줄임.

**Changed files**
- `src/parsers.py`, `src/schemas.py`, `src/run_parse_documents.py` — 블록 순서, 표, 글자 배정과 기본 파서.
- `src/parse_judgement.py`, `src/text_quality.py`, `src/chunking.py` — 판정용 표 문법 정리와 출처 필드 변경.
- `src/analysis/compare_xy_cut_order.py`, `src/analysis/compare_x_tolerance.py` — 순서와 띄어쓰기 비교.
- `tests/test_parsers.py`, `tests/test_parse_judgement.py` — 합성 사례와 실제 DB·iM PDF 검증.

**Verify**
- `uv run --locked pytest` 71개 통과. DB 약관 10쪽의 90일 면책 문구와 iM 가계대출 7쪽의 ❷ 제목 순서 확인.
- 정상 순서 문서 23개에서 블록이 2개 이상인 985쪽의 Kendall tau 평균은 60%·8pt에서 0.8160, 70%·10pt에서 0.8150. 순서가 뒤집힌 최저 점수 사례는 쪽 번호가 본문보다 먼저 저장된 짧은 페이지였으며 기존 기준을 유지.
- 내용이 있는 표본 172쪽에서 x_tolerance 1.0·1.5·3.0의 평균 공백 비율은 0.2125·0.2122·0.2101, 한 글자 토큰 비율은 0.1433·0.1425·0.1345. 1.5에서 DB 10쪽의 띄어쓰기를 확인하고 기본값 유지.
- 변경 전 판정 CSV는 `data/parsed/before_layout_parser/`에 보관하고, 전체 실행 전후를 `data/parsed/layout_parser_comparison.txt`에 기록.
- 원본이 있는 49개 문서의 1,378쪽에서 `pass` 1,149 → 1,357쪽, `reparse` 219 → 11쪽, `ocr` 10 → 10쪽. PDF 11쪽에 XY-cut 적용. 청크 4,156 → 4,410개, PDF 파싱 시간 합계 128.03 → 97.66초.
- 새 `reparse` 1쪽은 `db_silson_2101` 6쪽. 한글 비율이 0.1015에서 0.0997로 내려가 0.1 기준에 걸림.

## 2026-11-26 — 표가 감지된 PDF 페이지를 PyMuPDF로 추출

**What**
- PDF 기본 파서 `pdfplumber_pymupdf_tables`는 `find_tables()`로 표가 감지된 쪽을 PyMuPDF로, 나머지를 pdfplumber로 추출하고 원래 쪽 순서로 병합.
- 페이지 판정 CSV의 `page_parser`에 실제 파서를 기록하고, 청크의 `page_parser_names`에는 해당 쪽 범위에 쓰인 파서를 중복 없이 기록.

**Why**
- DB손해보험 약관 10쪽처럼 pdfplumber가 두 단의 문구를 한 줄로 합치는 사례에서 읽기 순서를 보존.

**Changed files**
- `src/parsers.py`, `src/run_parse_documents.py`, `src/schemas.py` — 페이지별 파서 선택, 추출, 병합.
- `src/parse_judgement.py`, `src/chunking.py` — 페이지 판정 및 청크에 파서 출처 기록.
- `tests/test_parsers.py`, `tests/test_parse_judgement.py` — 병합, 파서 분기, 출처 기록, 실제 DB 약관 검증.

**Verify**
- `uv run --locked pytest`에서 63개 통과. 실제 DB 약관 10쪽의 파서와 담보 예시 문구 확인.
- `uv run python src/run_parse_documents.py` 실행 전후의 문서·페이지 판정 CSV를 대조. 변경 전 CSV는 `data/parsed/before_table_routing/`에 보관.
- PyMuPDF로 추출한 718쪽 중 209쪽이 `pass`에서 `reparse`로 바뀜. `law_silson_std_pdf` 27쪽과 `sonsa_silson_std_2024` 1쪽에서 공백 소실을 확인. `knia_7000`, `knia_18259`의 페이지 판정은 유지됨.
- 전체 청크는 4,295개에서 4,156개로 줄었고, PDF 파싱 시간 합계는 92.95초에서 128.03초로 늘어남. 새 청크 전체의 파서 목록을 페이지 판정 CSV와 대조.

## 2026-11-26 — 테스트 함수 이름 단축과 한글 설명 주석 추가

**What**
- 테스트 함수 24개의 이름을 40자 이하로 줄이고, 각 함수 위에 무엇을 확인하는지 한글 주석을 추가. 검증 내용은 그대로이며, 판정 사유 문구 `긴 한글 연속 구간(공백 소실) 비율`에 맞춰 기대값 한 곳만 수정.
- `AGENTS.md`에 테스트 함수 이름과 주석 지침 추가.

**Why**
- 시나리오를 모두 담은 긴 함수 이름이 가독성을 떨어뜨림.

**Changed files**
- `tests/test_chunking.py`, `tests/test_parse_judgement.py`, `AGENTS.md`.

**Verify**
- `uv run --locked pytest`에서 57개 통과.

## 2026-11-26 — 공백 비율 판정을 긴 한글 연속 구간 비율로 교체, 짧은 페이지 분포 지표 검사 생략

**What**
- 페이지 판정에서 공백 비율(`< 0.1`) 검사를 빼고 **긴 한글 연속 구간 비율**(`long_hangul_run_ratio`) 검사로 교체. 공백 없이 15음절 이상 이어진 구간에 속한 한글 글자 수 ÷ 전체 한글 글자 수이며, 0.3을 넘으면 `reparse`. 공백 비율은 참고용으로 계속 계산해 CSV에 남김.
- 100자 미만 페이지는 분포 지표(한글 비율, 긴 한글 연속 구간 비율, 한 글자 토큰 비율) 검사를 생략하고 `짧은 페이지 (N자), 분포 지표 검사 생략` 사유로 `pass`. `(cid:N)` 같은 깨진 문자 검사는 짧은 페이지에도 그대로 적용.
- `judge_page`의 `skip_space` 인자 삭제. 검사를 `find_broken_text_reasons`와 `find_text_distribution_reasons`로 나눔. 사유는 깨진 문자 검사 결과부터 기록.
- `parse_page_report.csv`에 `long_hangul_run_ratio` 열 추가.

**Why**
- 목차 페이지는 점선(`······`)이 글자 수만 늘려 공백 비율이 0.045까지 떨어지고, 22~35자짜리 표지와 제목 페이지는 공백 하나에도 비율이 크게 흔들려, 정상 페이지가 `reparse`로 판정됨(`db_silson_2101` 1·6·7·33쪽, `knia_7000` 17·29쪽, `law_silson_std_pdf` 1쪽).
- 공백이 사라지면 한글이 끊기지 않고 길게 이어지므로, 이 증상을 직접 측정. 자세한 분석은 `problem_solving_history.md` 참고.

**Changed files**
- `src/text_quality.py` — `compute_long_hangul_run_ratio`, `LONG_HANGUL_RUN_LENGTH`, `MAX_LONG_HANGUL_RUN_RATIO`, `MIN_CHARS_FOR_RATIO_CHECKS` 추가, `MIN_WHITESPACE_RATIO` 삭제.
- `src/schemas.py` — `TextQualityMetrics.long_hangul_run_ratio` 추가.
- `src/parse_judgement.py` — 판정 기준 교체, 짧은 페이지 처리, CSV 열 추가.
- `tests/test_parse_judgement.py` — 목차와 공백이 사라진 텍스트 구분, 짧은 페이지 생략, 15음절 경계, 경계값 테스트.
- `problem_solving_history.md`(신규), `README.md` — 문제 해결 기록과 링크.

**Verify**
- `uv run --locked pytest`에서 57개 통과.
- 전체 실행 결과 `pass` 41 → 43, `reparse` 6 → 4, `ocr` 2. 오판이던 7쪽이 `pass`로 바뀌고 `db_silson_2101`, `knia_7000`이 `pass`로 바뀜. 깨진 문자로 걸린 쪽(`hana_credit_terms_2009` 6쪽 등)은 그대로 `reparse`. 청크는 4,288개에서 4,295개로 늘어남.
- `hana_credit_terms_2009` pymupdf 출력(공백 사라짐)을 새 기준으로 판정하면 본문 2~6쪽이 모두 `reparse`(비율 0.64~0.74). `pass` 페이지 중 최댓값은 0.038.

## 2026-11-25 — 문서 판정 CSV에 재처리 대상 쪽 번호 추가

**What**
- `parse_report.csv`에 `reparse_pages`와 `ocr_pages` 열을 추가. 1부터 시작하는 원본 쪽 번호를 JSON 배열로 저장하며, 해당 쪽이 없으면 `[]`로 표시.

**Why**
- 문서별 판정에서 재추출이나 OCR이 필요한 쪽을 바로 확인할 수 있게 함.

**Changed files**
- `src/parse_judgement.py`, `tests/test_parse_judgement.py`.

**Verify**
- `uv run --locked pytest`로 배열 값과 빈 배열을 확인하고, 문서별 쪽 번호와 개수를 페이지 판정 CSV와 대조.

## 2026-11-25 — 문서별·페이지별 파싱 판정 CSV 분리

**What**
- 문서별 `parse_report.csv`에 파서, 판정과 사유, 추출 글자 수, 생성 청크 수, 판정별 쪽 수, 파싱 시간과 오류를 한 행으로 기록.
- 기존 페이지별 판정을 `parse_page_report.csv`에 저장.

**Why**
- 페이지별 행을 찾아보는 과정 없이 문서의 판정과 청킹 결과를 비교할 수 있게 함.

**Changed files**
- `src/parse_judgement.py`, `src/run_parse_documents.py`, `src/schemas.py` — 문서별 실행 결과와 두 CSV 저장.
- `tests/test_parse_judgement.py` — `--only` 실행과 파싱 실패의 CSV 출력 확인.

**Verify**
- `uv run --locked pytest`로 전체 테스트 통과 확인.
- 전체 실행 후 문서별 판정의 쪽 수, 추출 글자 수와 청크 수를 페이지별 판정, 파싱 요약, JSONL과 대조.

## 2026-11-25 — PDF 기본 파서와 페이지별 파싱 판정

**What**
- PDF는 `pdfplumber`로 한 번 파싱하고, 추출 텍스트의 다섯 지표와 페이지 이미지 개수로 `pass`, `reparse`, `ocr`를 판정.
- 문서에 재추출과 OCR 대상이 모두 있으면 문서 판정은 `reparse`로 두고 두 사유를 기록. PDF 파싱 예외는 `reparse`로 기록하고, 페이지가 없는 문서의 판정은 쪽 칸을 비워 CSV에 저장.
- 통과한 페이지만 원래 번호로 청킹하고 제외된 페이지를 건너 조항을 이어 붙이지 않음. 배치가 끝나면 `parse_summary.csv`, `parse_report.csv`, `chunks.jsonl` 저장.

**Why**
- 한 문서에서 재처리가 필요한 페이지를 식별하면서 통과한 페이지는 검색에 사용할 수 있게 함.

**Changed files**
- `src/run_parse_documents.py` — 기본 파서 실행, 판정과 청킹 연결, 배치 출력.
- `src/parse_judgement.py`, `src/schemas.py`, `src/text_quality.py` — 페이지 이미지, 텍스트 품질, 문서 판정, CSV.
- `src/chunking.py` — 판정에 따른 페이지 제외와 원래 쪽 번호 유지.
- `tests/test_parse_judgement.py` — 경계값, 페이지 수 불일치, 파싱 예외, 혼합 판정 문서의 청킹 검증.

**Verify**
- 전체 실행에서 문서 49개 판정. `pass` 41개, `reparse` 6개, `ocr` 2개, `fail` 0개. 원본이 없는 2개는 건너뜀.
- `knia_3500_scan`은 8쪽 모두 `ocr`, `hana_credit_terms_2009`는 6쪽 모두 `reparse`이며 전체 깨진 문자 비율 0.973, `hanacard_std_2017`은 `pass`.
- 원문 PDF 4쪽을 대조. `db_silson_2101` 1쪽은 짧은 표지의 공백 비율 0.0909로 `reparse` 판정됨. `inspect_chunks.py`와 전체 JSONL 검증에서 청크 4,288개가 모두 `pass` 범위에 속함을 확인.
- `uv run --locked pytest`에서 50개 통과.

## 2026-11-25 — 청킹 전 연속 줄바꿈 축소

**What**
- 페이지별 목차와 쪽 번호를 제거한 뒤 연속된 LF 두 개 이상을 LF 하나로 축소.

**Why**
- 파싱 또는 줄 제거로 생긴 연속 줄바꿈을 조항과 페이지 오프셋을 계산하기 전에 정리.

**Changed files**
- `src/chunking.py` — `clean_page_text`에서 페이지 정리와 줄바꿈 축소 적용.
- `tests/test_chunking.py` — 정리된 텍스트와 글자 수를 청킹 결과에서 검증.

**Verify**
- `uv run --locked pytest`로 전체 테스트 통과 확인.

## 2026-11-25 — 문서별 청크 수 로그 추가

**What**
- 청킹 후 `[CHUNK] <doc_id>: <count> chunks`를 출력하고, 채택 결과가 없는 문서는 `[NO CHUNK]`에서 0개를 표시.

**Why**
- 배치 실행 중 문서별 청킹 결과를 콘솔에서 확인할 수 있게 함.

**Changed files**
- `src/run_parse_documents.py` — `main()`에서 문서별 청크 수 출력.

**Verify**
- `main()`을 `--only fss_case_001 knia_3500_scan`으로 실행해 로그의 건수와 JSONL의 문서별 건수가 일치하는지 확인.

## 2026-11-25 — 조항 판별과 페이지 분할의 pytest 테스트

**What**
- `find_article_headers`, `split_pages_into_article_segments`, `append_page_prefix_to_segment`의 동작을 검증하는 테스트를 추가.
- 실제 약관과 법령의 파싱 텍스트를 짧게 발췌해 여러 줄 제목, 한 페이지의 여러 조항, 다음 페이지로 이어지는 조항의 본문과 페이지 오프셋을 확인.

**Why**
- 조항 판별과 페이지 경계를 수정할 때 실제 문서에서 확인한 동작을 재현하기 위해 발췌문을 테스트에 포함.

**Changed files**
- `tests/test_chunking.py` — 문서 발췌 예시와 경계 조건 테스트.
- `pyproject.toml`, `uv.lock` — pytest 개발 의존성, 테스트 경로 및 모듈 경로 설정.

**Verify**
- 저장소 루트에서 `uv run pytest`를 실행해 21개 테스트 통과 확인.

## 2026-11-25 — 채택된 파싱 결과의 조항 단위 청킹

**What**
- 기존 PDF 품질 검사를 통과한 첫 파싱 결과와 PDF 외 형식의 성공한 파싱 결과를 채택. 채택 결과가 없으면 `[NO CHUNK]`를 기록.
- 페이지에서 목차와 단독 쪽 번호 줄을 제거한 뒤 조항 머리로 구간을 나눔. 다음 페이지의 첫 조항 앞 텍스트는 앞 구간에 붙이고, 조항 머리가 없는 페이지는 본문 구간으로 처리.
- 최대 1200자와 약 200자 겹침으로 분할. 원본 쪽 범위, 문서 메타데이터와 파서 이름을 포함해 `data/chunks/chunks.jsonl`에 UTF-8로 저장. `--only` 실행도 파싱 요약과 JSONL을 덮어씀.

**Why**
- 조항과 쪽 위치를 검색 결과에서 추적하고, 특약에 반복되는 조항 번호와 문서 내 여러 본문 구간에도 고유 ID를 부여하기 위해 같은 문서·조항 이름에서 순번을 이어서 매김.

**Changed files**
- `src/chunking.py` — 쪽 정리, 조항 판별, 페이지 오프셋, 겹침 분할, JSONL 저장.
- `src/schemas.py` — 문서 메타데이터, `ArticleSegment`, `Chunk` 스키마.
- `src/run_parse_documents.py` — 파싱 결과 채택과 청킹 연결.
- `.gitignore` — 생성된 청크 출력 제외.

**Verify**
- `uv run python src/run_parse_documents.py --only abl_cancer_2404 fss_case_001 hana_credit_terms_2009 knia_3500_scan`으로 출력 범위, 반복 조항과 본문 순번, 두 PDF의 `[NO CHUNK]` 확인.
- 전체 실행에서 47개 문서의 청크 4,341개를 검증. 최대 길이 1200자, ID 중복 0건이며, 조항별 순번·메타데이터·쪽 범위를 확인하고 겹침을 제거해 정리 후의 문서 텍스트를 정확히 복원함.
- ABL 약관에서 여러 줄로 추출된 괄호 제목과 반복 조항을, `fss_case_001`에서 조항 없는 본문 분할을 확인. ABL 약관의 일부 목차 줄은 추출 텍스트에 쪽 번호와 점선이 없어 명시된 규칙에 따라 남으며 조항 머리로 판별됨.

## 2026-11-24 — documents.csv 문서 파싱 코드 추가

**What**
- documents.csv의 각 파일을 형식별 파서로 읽어 텍스트를 `data/parsed/<doc_id>/<parser>.txt`로 저장하고, 파서별 결과 요약을 `data/parsed/parse_summary.csv`에 기록.
- PDF: pdfplumber / pymupdf / pypdf 세 가지를 모두 실행(비교용). HWP/HWPX: hwp-hwpx-parser. HTML/XML: 제공된 참고 코드 기반. TXT: 그대로 읽기.

**Why**
- 형식별 파싱 품질을 비교하고 이후 RAG 인덱싱 입력을 만들기 위한 첫 단계.
- csv의 `binary_office`는 hwp와 hwpx를 모두 포함하므로 CSV `format` 대신 실제 파일 확장자로 파서를 선택.
- 파서 하나가 실패해도 전체 배치가 중단되지 않도록 예외를 `ParseResult.error_message`에 기록. 파일이 없으면(`degraded_*` 2건) SKIP 처리.

**Changed files**
- `pyproject.toml`, `uv.lock` (uv로 의존성 추가: pdfplumber, pymupdf, pypdf, hwp-hwpx-parser, pydantic)
- `src/schemas.py` (DocumentRecord, ParseResult)
- `src/parsers.py` (형식별 파싱 함수)
- `src/run_parse_documents.py` (CSV 로드, 파서 선택, 실행, 저장)

**Verify**
- `uv run python src/run_parse_documents.py` 실행 후 `data/parsed/parse_summary.csv`에서 파서별 성공 여부/글자 수 확인.
- 일부 문서만: `uv run python src/run_parse_documents.py --only law_fcpa_xml`

## 2026-11-24 — PDF 파서별 텍스트 품질 요약 CSV 추가

**What**
- `data/parsed/parsed_summary_pdf.csv` 생성: 행=PDF doc_id, 열=파서(pdfplumber/pymupdf/pypdf)별 `chars`, `whitespace_ratio`, `hangul_ratio`, `broken_char_ratio`.
- 비율은 전체 문자 수 대비. 깨진 문자 = U+FFFD, 사설영역(PUA), 제어문자(\n \r \t 제외), `(cid:N)` 글리프 표기.

**Why**
- PDF 파서 3종의 추출 품질(공백 소실/과다, 한글 비중, 깨짐)을 한눈에 비교하기 위해.

**Changed files**
- `src/schemas.py` (TextQualityMetrics 추가)
- `src/build_pdf_parse_summary.py` (신규)

**Verify**
- `uv run python src/build_pdf_parse_summary.py` 실행 후 `chars`가 `parse_summary.csv`의 chars와 일치하는지 확인.

## 2026-11-24 — PDF 파서별 비율 히스토그램 추가

**What**
- 공백/한글/깨진 문자 비율 각각에 대해, PDF 파서 3종(pdfplumber/pymupdf/pypdf)의 문서별 분포 히스토그램을 이미지 1장(서브플롯 3개)씩, 총 3장 생성.

**Why**
- 파서별 추출 품질이 문서 간에 어떻게 퍼져 있는지, 이상치 문서가 있는지 보기 위해.

**Changed files**
- `src/plot_pdf_parse_histograms.py` (신규), `pyproject.toml`, `uv.lock` (matplotlib, pandas 추가)
- 산출물: `data/parsed/plots/hist_{whitespace,hangul,broken_char}_ratio.png`

**Verify**
- `uv run python src/plot_pdf_parse_histograms.py` 실행 후 이미지 3장 생성 확인.

## 2026-11-24 — 페이지 단위 상세 CSV 추가 및 히스토그램을 페이지 기준으로 변경

**What**
- `data/parsed/parsed_detail_pdf.csv` 생성: 행=(doc_id, page), 열=파서별 chars/공백/한글/깨진 문자 비율. 0자 페이지는 비율을 공란으로 둠.
- 히스토그램 3장을 문서 단위 → 페이지 단위 데이터로 다시 생성. 깨진 문자 비율은 대부분 0이라 y축을 log 스케일로 표시.

**Why**
- 문서 평균에 가려진 페이지별 이상치(깨진 페이지, 공백 소실 페이지)를 보기 위해.

**Changed files**
- `src/build_pdf_parse_detail.py` (신규), `src/plot_pdf_parse_histograms.py` (입력을 detail CSV로 변경, log 축)

**Verify**
- `uv run python src/build_pdf_parse_detail.py && uv run python src/plot_pdf_parse_histograms.py`
- 문서별 페이지 chars 합이 `parsed_summary_pdf.csv`의 chars와 일치하는지 확인.

## 2026-11-24 — PDF 파싱을 품질 기준 기반 순차 폴백으로 변경

**What**
- PDF는 pdfplumber → pymupdf → pypdf 순서로 시도하고, 결과가 아래 기준을 모두 만족하면 즉시 채택(나머지 파서는 실행하지 않음).
  - 공백 비율 >= 0.1, 한글 비율 >= 0.1, 깨진 문자 비율 < 0.05 (문서 전체 텍스트 기준)
- 세 파서 모두 기준 미달이면 시도한 결과를 모두 저장하고 로그에 남김.
- 문자 품질 계산 함수를 `src/text_quality.py`로 분리(순환 import 방지, 임계값 상수 + `is_text_quality_acceptable` 추가).

**Why**
- 모든 파서를 항상 돌리면 시간이 오래 걸리고(특히 pdfplumber), 첫 결과가 충분히 좋으면 나머지는 불필요.

**Changed files**
- `src/run_parse_documents.py` (parse_document_with_fallback 등 추가, main 루프 변경)
- `src/text_quality.py` (신규), `src/analysis/build_pdf_parse_summary.py` (품질 함수 import로 변경)

**Verify**
- `uv run python src/run_parse_documents.py --only hana_credit_terms_2009 hanacard_std_2017`
  - hanacard_std_2017: pdfplumber만 실행 후 종료. hana_credit_terms_2009: 3개 모두 기준 미달이라 전부 시도.
