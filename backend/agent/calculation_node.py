"""Calculation node: the LLM only extracts parameters; pure functions do the arithmetic.

Asking a model to "calculate" yields plausible wrong numbers: one early-termination rate has
three formulas, and truncation and month rules differ by bank. So the model's job is narrowed
to reading rates, bands, minimum rates, truncation rules and the basis article from the
retrieved clauses. When a required parameter is missing from the document (a rate printed as
'( )%'), we do not calculate.

The model first splits the question into cases, one per value asked for. Each case then reads its
parameters twice, in parallel: what the question states, from the question alone, and what the
document states, from the evidence. Amounts and periods are never read with the evidence in view,
so a worked example in the document cannot supply them.
"""

import inspect
import logging
import re
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import date
from functools import lru_cache, partial
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from pydantic import Field, ValidationError, create_model

from agent.evidence_context import format_chunks_by_position
from agent.llm import get_chat_model_for_role, is_fake_chat_model
from agent.policy import load_agent_policy
from agent.schemas import (
    AgentState,
    CalculationCase,
    CalculationOutcome,
    CalculationPlan,
    ExtractedCalculationParameters,
)
from calculation import financial_calculators
from calculation.calculation_specs import load_calculation_specs
from calculation.schemas import CalculationResult, CalculationSpecs, CalculatorSpec
from index.schemas import RetrievedChunk

logger = logging.getLogger(__name__)

# First-pass signal for calculation questions, checked before calling the LLM.
CALCULATION_QUESTION_PATTERN = re.compile(
    r"얼마|계산|산출|이자|수수료|해약금|환급|공제|보험금|청구금액|연체이자|몇\s*%|몇\s*원"
)

GENERATION_PATTERN = re.compile(r"\d세대")
INTEGER_STRING_PATTERN = re.compile(r"-?\d+")
DECIMAL_STRING_PATTERN = re.compile(r"-?\d+\.\d+")


def looks_like_calculation_question(question: str) -> bool:
    return bool(CALCULATION_QUESTION_PATTERN.search(question))


def run_functions_in_parallel[Result](functions: Sequence[Callable[[], Result]]) -> list[Result]:
    """Results in order. Each thread gets a copy of the context, which carries the LangSmith parent run."""
    if not functions:
        return []

    with ThreadPoolExecutor(max_workers=len(functions)) as executor:
        futures = [executor.submit(copy_context().run, function) for function in functions]
        return [future.result() for future in futures]


@lru_cache
def build_calculation_plan_prompt() -> ChatPromptTemplate:
    calculation_specs = load_calculation_specs()
    calculator_lines = "\n".join(f"- {name}: {spec.label}" for name, spec in calculation_specs.calculators.items())
    not_calculable_lines = "\n".join(
        f"- {topic}: {spec.reason}" for topic, spec in calculation_specs.not_calculable.items()
    )

    system_message = (
        "너는 한국 금융문서 질문을 계산할 건으로 나누는 분류기다. 계산도 답변도 하지 마라.\n\n"
        f"쓸 수 있는 Tool:\n{calculator_lines}\n\n"
        f"계산하면 안 되는 것(건에 넣지 말고 not_calculable_topic 에 그 항목 이름을 적어라):\n{not_calculable_lines}\n\n"
        "규칙:\n"
        "1. 질문이 준 금액·기간·요율로 새 값을 산출해야 하거나, 수수료가 붙는지 같은 부과·면제를 판정해야 할 때 건을 만든다.\n"
        "2. 문서에 적힌 값을 그대로 묻는 질문이면 건을 만들지 않는다"
        "(예: '가산이자율과 상한은?', '설명서에 적힌 수수료율은 몇 %?', '만기 후 이율은?').\n"
        "3. 용어의 뜻, 절차, 보험금이 나오는지 같은 보장 여부를 묻는 질문이면 cases 와 not_calculable_topic 을 모두 비운다.\n"
        "4. 답으로 내야 할 값 하나가 한 건이다. 금액·상품·특약·세대·옵션·윤년 여부가 다르면 건을 나눈다. "
        "예: '통원 10만원과 입원 100만원의 보험금은? 특약2라면?' → 특약1 통원, 특약1 입원, 특약2 통원, 특약2 입원의 4건. "
        "'다른 세대 약관이었다면?'처럼 조건을 바꿔 다시 물으면 앞의 모든 경우를 그 조건으로 반복한다.\n"
        "5. 계산 도중에 나오는 중간값은 건으로 만들지 않는다. 묻는 값이 하나면 한 건이다.\n"
        "6. 한 질문에 계산이 아닌 물음이 섞여 있으면 그 물음은 건에 넣지 않는다."
    )

    return ChatPromptTemplate.from_messages([("system", system_message), ("human", "질문: {question}")])


def plan_calculation_cases(question: str, chat_model: BaseChatModel) -> CalculationPlan:
    """Decide from the question alone; worked examples in the evidence tempt the model to calculate."""
    plan_chain = build_calculation_plan_prompt() | chat_model.with_structured_output(
        CalculationPlan, method="function_calling"
    )

    return CalculationPlan.model_validate(plan_chain.invoke({"question": question}))


QUESTION_EXTRACTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "너는 고객 질문에서 계산 파라미터를 뽑는 추출기다. 계산은 하지 마라.\n\n"
               "계산 종류: {calculator_label}\n\n"
               "규칙:\n"
               "1. 질문이 여러 건을 물으면 '이번 건'에 해당하는 값만 뽑는다.\n"
               "2. 질문에 적힌 값만 넣는다. 질문에 없는 값은 상식이나 약관 지식으로 채우지 말고 null 로 둔다. "
               "약관·설명서에서 찾아야 하는 요율·공제금액·면제 기준이 질문에 없으면 null 이다.\n"
               "3. 기간은 항목이 요구하는 단위로 환산한다"
               "(예: '3년 만기 중 2년 뒤 상환' → days_remaining 365, days_total 1095)."),
    ("human", "질문: {question}\n\n이번 건: {case_label}"),
])

DOCUMENT_EXTRACTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "너는 한국 금융문서에서 계산 파라미터를 뽑는 추출기다. 계산은 하지 마라.\n\n"
               "계산 종류: {calculator_label}\n\n"
               "규칙:\n"
               "1. '이번 건'의 조건(상품·특약·세대·기관 종류·입원/통원·경과기간)에 맞는 조항과 표의 행을 골라 읽는다. "
               "다른 건이나 다른 상품의 값을 넣지 마라.\n"
               "2. 근거에서 실제로 읽은 값만 넣는다. 추측하거나 일반 상식으로 채우지 마라. 못 찾은 항목은 null 이다.\n"
               "3. 요율이 '( )%' 처럼 비어 있으면 null 이다. 근거의 '(예시)' 계산에 쓰인 요율은 실제 요율이 아니다.\n"
               "4. basis_quote 는 근거 원문에서 이어진 한 구간을 글자 그대로 옮긴다. 요약하거나 떨어진 구간을 잇지 마라."),
    ("human", "질문: {question}\n\n이번 건: {case_label}\n\n--- 근거 시작 ---\n{context}\n--- 근거 끝 ---"),
])


def get_calculator_function(calculator_spec: CalculatorSpec) -> Callable[..., CalculationResult]:
    return getattr(financial_calculators, calculator_spec.function.split(".")[-1])


def describe_document_parameters(calculator_spec: CalculatorSpec) -> dict[str, str]:
    """Descriptions of the parameters the document can give, including the fallbacks for the question."""
    return calculator_spec.from_document | {
        name: calculator_spec.from_question[name] for name in calculator_spec.document_fallback
    }


def build_parameter_extraction_schema(
    calculator_spec: CalculatorSpec, parameter_descriptions: dict[str, str], *, with_basis: bool,
) -> dict[str, Any]:
    """JSON schema with one required, nullable property per described parameter, typed by the function signature.

    With a free-form dict the model silently left parameters out; a required key makes it state null.
    """
    function_parameters = inspect.signature(get_calculator_function(calculator_spec)).parameters
    parameter_fields = {
        name: (function_parameters[name].annotation | None, Field(description=description))
        for name, description in parameter_descriptions.items()
    }
    basis_fields = {
        "basis_article": (str, Field(description="근거 조항 번호 또는 근거 번호")),
        "basis_quote": (str, Field(description="계산 값이 적힌 원문 한 구간을 그대로(요약 금지, 200자 이내)")),
    }

    extraction_model = create_model(
        "CalculationParameters",
        __doc__=f"{calculator_spec.label} 계산 재료",
        **(basis_fields if with_basis else {}),
        **parameter_fields,
    )

    return extraction_model.model_json_schema()


def extract_parameters_from_question(
    question: str, case_label: str, calculator_spec: CalculatorSpec, chat_model: BaseChatModel,
) -> dict[str, Any]:
    """Values the question states, including those usually read from the document (요율 1.4%)."""
    parameter_descriptions = {
        name: description
        for name, description in (calculator_spec.from_question | calculator_spec.from_document).items()
        if name not in calculator_spec.document_only
    }
    extraction_schema = build_parameter_extraction_schema(calculator_spec, parameter_descriptions, with_basis=False)
    extraction_chain = QUESTION_EXTRACTION_PROMPT | chat_model.with_structured_output(
        extraction_schema, method="function_calling"
    )

    return dict(extraction_chain.invoke(
        {"calculator_label": calculator_spec.label, "question": question, "case_label": case_label}
    ))


def select_chunks_of_case_generation(
    case_label: str, retrieved_chunks: list[RetrievedChunk],
) -> dict[int, RetrievedChunk]:
    """Evidence of the generation the case is about, keyed by its [n] position in the full evidence.

    With 4세대 and 5세대 terms side by side the model read "현행" as 4세대, so the code picks: the generation
    the case names, or the one in force most recently. Documents without a generation always stay.
    """
    chunks_by_position = dict(enumerate(retrieved_chunks, start=1))
    generation_chunks = [chunk for chunk in retrieved_chunks if chunk.payload.generation]
    if len({chunk.payload.generation for chunk in generation_chunks}) < 2:
        return chunks_by_position

    named_generation = GENERATION_PATTERN.search(case_label)
    if named_generation:
        case_generation = named_generation[0]
    else:
        newest_chunk = max(generation_chunks, key=lambda chunk: chunk.payload.effective_from or date.min)
        case_generation = newest_chunk.payload.generation

    return {
        position: chunk for position, chunk in chunks_by_position.items()
        if chunk.payload.generation in ("", case_generation)
    }


def extract_parameters_from_document(
    question: str,
    case_label: str,
    chunks_by_position: dict[int, RetrievedChunk],
    calculator_spec: CalculatorSpec,
    parameter_descriptions: dict[str, str],
    chat_model: BaseChatModel,
) -> ExtractedCalculationParameters:
    """Values the evidence states, limited to the described parameters, with the clause they came from."""
    extraction_schema = build_parameter_extraction_schema(calculator_spec, parameter_descriptions, with_basis=True)
    extraction_chain = DOCUMENT_EXTRACTION_PROMPT | chat_model.with_structured_output(
        extraction_schema, method="function_calling"
    )
    extraction_output = dict(extraction_chain.invoke({
        "calculator_label": calculator_spec.label,
        "question": question,
        "case_label": case_label,
        "context": format_chunks_by_position(chunks_by_position),
    }))

    # Values stay unchecked here; the calculator's own validation rejects wrong types and units.
    return ExtractedCalculationParameters(
        basis_article=extraction_output.pop("basis_article", None) or "",
        basis_quote=extraction_output.pop("basis_quote", None) or "",
        params=extraction_output,
    )


def coerce_numeric_strings_in_parameters(parameters: dict[str, Any]) -> dict[str, Any]:
    """Turn numbers the model sent as strings ('10000', '1,095', 'true') into numbers and booleans."""
    coerced_parameters: dict[str, Any] = {}
    for name, value in parameters.items():
        if isinstance(value, str):
            stripped_value = value.replace(",", "").strip()
            if INTEGER_STRING_PATTERN.fullmatch(stripped_value):
                value = int(stripped_value)
            elif DECIMAL_STRING_PATTERN.fullmatch(stripped_value):
                value = float(stripped_value)
            elif stripped_value.lower() in ("true", "false"):
                value = stripped_value.lower() == "true"
        coerced_parameters[name] = value

    return coerced_parameters


def drop_blank_parameters(parameters: dict[str, Any]) -> dict[str, Any]:
    """The model writes "" or null for values it did not find; treat them as absent."""
    return {
        name: value
        for name, value in parameters.items()
        if value is not None and not (isinstance(value, str) and not value.strip())
    }


def merge_extracted_parameters(
    question_parameters: dict[str, Any], document_parameters: dict[str, Any],
) -> dict[str, Any]:
    """Usable values only, numbers as numbers; what the customer stated wins over the document."""
    return coerce_numeric_strings_in_parameters(
        drop_blank_parameters(document_parameters) | drop_blank_parameters(question_parameters)
    )


def list_missing_parameters(calculator_spec: CalculatorSpec, parameters: dict[str, Any]) -> list[str]:
    """Required parameters without a value, including those another parameter's value makes required."""
    conditionally_required = [
        required_name
        for name, required_by_value in calculator_spec.required_when.items()
        for required_name in required_by_value.get(str(parameters.get(name)), [])
    ]

    return [name for name in [*calculator_spec.required, *conditionally_required] if name not in parameters]


def can_decide_without_required_parameters(calculator_spec: CalculatorSpec, parameters: dict[str, Any]) -> bool:
    """Whether the spec's required_unless group is complete (a fee waiver needs no amount or rate)."""
    return bool(calculator_spec.required_unless) and all(
        name in parameters for name in calculator_spec.required_unless
    )


def get_parameter_label(calculator_spec: CalculatorSpec, parameter_name: str) -> str:
    """Customer-facing name: the description up to its first ". "."""
    descriptions = calculator_spec.from_question | calculator_spec.from_document

    return descriptions.get(parameter_name, parameter_name).split(". ", 1)[0]


def build_missing_parameter_message(calculator_spec: CalculatorSpec, missing_parameters: list[str]) -> str:
    """A blank in the document comes first: asking the customer for amounts would not fill it."""
    abstain_messages = load_agent_policy().abstain
    missing_in_document = [name for name in missing_parameters if name in calculator_spec.from_document]

    message_template = abstain_messages.missing_parameter if missing_in_document else abstain_messages.missing_in_question
    parameter_labels = [
        get_parameter_label(calculator_spec, name) for name in missing_in_document or missing_parameters
    ]

    return message_template.format(field=", ".join(parameter_labels))


def run_calculator(calculator_spec: CalculatorSpec, parameters: dict[str, Any]) -> CalculationResult:
    """Call the calculator; arguments it rejects give a result with a reason, never an exception."""
    try:
        return get_calculator_function(calculator_spec)(**parameters)
    except ValidationError as error:
        rejected_names = dict.fromkeys(str(detail["loc"][0]) for detail in error.errors() if detail["loc"])
        rejected_labels = ", ".join(get_parameter_label(calculator_spec, name) for name in rejected_names)
        logger.warning("calculator %s rejected its arguments: %s", calculator_spec.function, error)
        return CalculationResult(abstain_reason=f"읽은 값이 계산 조건에 맞지 않아 계산하지 않았습니다: {rejected_labels}")
    except (ArithmeticError, ValueError) as error:
        logger.warning("calculator %s failed: %s", calculator_spec.function, error)
        return CalculationResult(abstain_reason=load_agent_policy().notices.calculation_unavailable)


def build_not_calculable_outcome(
    not_calculable_topic: str, calculation_specs: CalculationSpecs,
) -> CalculationOutcome | None:
    """Outcome for a topic the documents cannot answer by calculation; None for anything not in the specs."""
    topic_spec = calculation_specs.not_calculable.get(not_calculable_topic)
    if topic_spec is None:
        return None

    policy = load_agent_policy()
    reason = policy.notices.range_only if topic_spec.published_as_range else policy.abstain.out_of_document

    return CalculationOutcome(result=CalculationResult(abstain_reason=reason))


def calculate_from_extracted_parameters(
    calculation_case: CalculationCase, calculator_spec: CalculatorSpec, extracted_parameters: ExtractedCalculationParameters,
) -> CalculationOutcome:
    """Call the calculator when it has what it needs; otherwise say what is missing."""
    parameters = extracted_parameters.params
    missing_parameters = list_missing_parameters(calculator_spec, parameters)

    if missing_parameters and not can_decide_without_required_parameters(calculator_spec, parameters):
        result = CalculationResult(abstain_reason=build_missing_parameter_message(calculator_spec, missing_parameters))
    else:
        result = run_calculator(calculator_spec, parameters)

    return CalculationOutcome(
        case_label=calculation_case.label, tool=calculation_case.tool, tool_label=calculator_spec.label,
        params=parameters, missing=missing_parameters, result=result,
        basis_article=extracted_parameters.basis_article, basis_quote=extracted_parameters.basis_quote,
    )


def extract_case_parameters(
    question: str,
    calculation_case: CalculationCase,
    calculator_spec: CalculatorSpec,
    retrieved_chunks: list[RetrievedChunk],
    chat_model: BaseChatModel,
) -> ExtractedCalculationParameters:
    """Read the question and the evidence in parallel, merge, and look once more for missing document values."""
    document_descriptions = describe_document_parameters(calculator_spec)
    extract_from_document = partial(
        extract_parameters_from_document, question, calculation_case.label,
        select_chunks_of_case_generation(calculation_case.label, retrieved_chunks), calculator_spec,
        chat_model=chat_model,
    )
    question_parameters, document_extraction = run_functions_in_parallel([
        partial(extract_parameters_from_question, question, calculation_case.label, calculator_spec, chat_model),
        partial(extract_from_document, parameter_descriptions=document_descriptions),
    ])
    parameters = merge_extracted_parameters(question_parameters, document_extraction.params)

    # Nothing the document can add, or a waiver already settles the case.
    missing_descriptions = {
        name: document_descriptions[name]
        for name in list_missing_parameters(calculator_spec, parameters) if name in document_descriptions
    }
    if not missing_descriptions or can_decide_without_required_parameters(calculator_spec, parameters):
        return document_extraction.model_copy(update={"params": parameters})

    # Asking only for the missing values narrows the schema; the second quote then belongs to those values.
    second_extraction = extract_from_document(parameter_descriptions=missing_descriptions)
    second_parameters = drop_blank_parameters(second_extraction.params)
    basis_source = second_extraction if second_parameters else document_extraction

    return basis_source.model_copy(update={"params": merge_extracted_parameters(parameters, second_parameters)})


def calculate_case(
    question: str, calculation_case: CalculationCase, retrieved_chunks: list[RetrievedChunk], chat_model: BaseChatModel,
) -> CalculationOutcome:
    """Outcome of one case; a failed extraction is reported in it, so the other cases survive."""
    calculator_spec = load_calculation_specs().calculators[calculation_case.tool]
    try:
        extracted_parameters = extract_case_parameters(
            question, calculation_case, calculator_spec, retrieved_chunks, chat_model,
        )
        return calculate_from_extracted_parameters(calculation_case, calculator_spec, extracted_parameters)
    except Exception:
        logger.exception("calculation failed for case %s", calculation_case.label)
        return CalculationOutcome(
            case_label=calculation_case.label, tool=calculation_case.tool, tool_label=calculator_spec.label,
            result=CalculationResult(abstain_reason=load_agent_policy().notices.calculation_unavailable),
        )


def list_calculable_cases(calculation_plan: CalculationPlan) -> list[CalculationCase]:
    """Planned cases whose tool exists; the model sometimes names one that does not."""
    calculators = load_calculation_specs().calculators

    return [calculation_case for calculation_case in calculation_plan.cases if calculation_case.tool in calculators]


def calculate_planned_cases(
    question: str, calculation_plan: CalculationPlan, retrieved_chunks: list[RetrievedChunk], chat_model: BaseChatModel,
) -> list[CalculationOutcome]:
    """One outcome per case, in the order asked, then one for a topic that cannot be calculated."""
    max_cases = load_agent_policy().calculation.max_cases
    calculations = run_functions_in_parallel([
        partial(calculate_case, question, calculation_case, retrieved_chunks, chat_model)
        for calculation_case in list_calculable_cases(calculation_plan)[:max_cases]
    ])

    not_calculable_outcome = build_not_calculable_outcome(
        calculation_plan.not_calculable_topic, load_calculation_specs(),
    )
    if not_calculable_outcome is not None:
        calculations.append(not_calculable_outcome)

    return calculations


def list_calculation_notices(calculations: list[CalculationOutcome]) -> list[str]:
    """Warnings and reasons of every case; a reason names its case when there are several."""
    notices: list[str] = []
    for calculation in calculations:
        notices += calculation.result.warnings
        if calculation.result.uses_law_constants:
            notices.append(load_agent_policy().notices.law_constant)
        if calculation.result.abstain_reason:
            names_case = len(calculations) > 1 and calculation.case_label
            case_prefix = f"{calculation.case_label}: " if names_case else ""
            notices.append(case_prefix + calculation.result.abstain_reason)

    return notices


def calculate_with_extracted_parameters(state: AgentState) -> AgentState:
    """Graph node: add one outcome per asked value to the state; other questions pass through untouched."""
    question = state["question"]
    if not looks_like_calculation_question(question):
        return {"trace": ["calc"]}

    # Without a real model nothing can read the clauses.
    policy = load_agent_policy()
    chat_model = get_chat_model_for_role("extract", size="main")
    if is_fake_chat_model(chat_model):
        return {"trace": ["calc"], "notices": [policy.notices.calculation_unavailable]}

    # A failed plan only loses the calculation; the answer still uses the evidence.
    try:
        calculation_plan = plan_calculation_cases(question, chat_model)
        calculations = calculate_planned_cases(question, calculation_plan, state["retrieved_chunks"], chat_model)
    except Exception:
        logger.exception("calculation planning failed")
        return {"trace": ["calc"], "notices": [policy.notices.calculation_unavailable]}

    # A calculation-like question without a case may be a misjudged plan, so keep the plan's reason.
    if not calculations:
        logger.info("no calculation case planned: %s", calculation_plan.model_dump_json())
        return {"trace": ["calc"]}

    # Say so when cases beyond the limit were left out.
    notices = list_calculation_notices(calculations)
    max_cases = policy.calculation.max_cases
    if len(list_calculable_cases(calculation_plan)) > max_cases:
        notices.append(policy.notices.calculation_case_limit.format(max_cases=max_cases))

    return {"trace": ["calc"], "calculations": calculations, "notices": notices}
