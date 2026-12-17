"""Calculation node: the LLM only extracts parameters; pure functions do the arithmetic.

Asking a model to "calculate" yields plausible wrong numbers: one early-termination rate has
three formulas, and truncation and month rules differ by bank. So the model's job is narrowed
to reading rates, bands, minimum rates, truncation rules and the basis article from the
retrieved clauses. When a required parameter is missing from the document (a rate printed as
'( )%'), we do not calculate.

The model works in two steps: pick a calculator from the question, then fill that calculator's
parameters from the evidence.
"""

import inspect
import logging
import re
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from pydantic import Field, ValidationError, create_model

from agent.evidence_context import format_retrieved_chunks_as_evidence_context
from agent.llm import get_chat_model_for_role, is_fake_chat_model
from agent.policy import load_agent_policy
from agent.schemas import (
    AgentState,
    CalculationOutcome,
    CalculationToolChoice,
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

# Numbers that are not calculation values: years and dates (2014년 7월 1일, 2021.03) and article numbers (제7조 제2항).
NON_VALUE_NUMBER_PATTERN = re.compile(
    r"\d{4}\s*년(\s*\d{1,2}\s*월(\s*\d{1,2}\s*일)?)?"
    r"|\d{4}\s*[.\-/]\s*\d{1,2}(\s*[.\-/]\s*\d{1,2})?"
    r"|\d{1,2}\s*월\s*\d{1,2}\s*일"
    r"|제\s*\d+\s*(조|항|호)|\d+\s*(항|호|조)"
)
NUMBER_PATTERN = re.compile(r"\d[\d,]*(?:\.\d+)?")
INTEGER_STRING_PATTERN = re.compile(r"-?\d+")
DECIMAL_STRING_PATTERN = re.compile(r"-?\d+\.\d+")


def looks_like_calculation_question(question: str) -> bool:
    return bool(CALCULATION_QUESTION_PATTERN.search(question))


def question_gives_calculation_values(question: str) -> bool:
    """Whether the question supplies values (amount, period, rate); years, dates and article numbers do not count.

    Even when told not to, the model sometimes copies the document's worked example
    (1억 원, 2년 뒤) as if the question gave it, so the code checks again.
    """
    return bool(NUMBER_PATTERN.search(NON_VALUE_NUMBER_PATTERN.sub(" ", question)))


@lru_cache
def build_tool_choice_prompt() -> ChatPromptTemplate:
    calculation_specs = load_calculation_specs()
    calculator_lines = "\n".join(f"- {name}: {spec.label}" for name, spec in calculation_specs.calculators.items())
    not_calculable_lines = "\n".join(
        f"- {topic}: {spec.reason}" for topic, spec in calculation_specs.not_calculable.items()
    )

    system_message = (
        "너는 한국 금융문서 질문에 어떤 계산 Tool 이 필요한지 고르는 분류기다. 계산도 답변도 하지 마라.\n\n"
        f"쓸 수 있는 Tool:\n{calculator_lines}\n\n"
        f"계산하면 안 되는 것(tool 을 비우고 not_calculable_topic 에 그 항목 이름을 적어라):\n{not_calculable_lines}\n\n"
        "규칙:\n"
        "1. 질문이 준 금액·기간·요율로 새 값을 산출해야 하거나, 수수료가 붙는지 같은 부과·면제를 판정해야 할 때 tool 을 고른다.\n"
        "2. 문서에 적힌 값을 그대로 묻는 질문이면 tool 을 비운다"
        "(예: '가산이자율과 상한은?', '설명서에 적힌 수수료율은 몇 %?', '만기 후 이율은?').\n"
        "3. 용어의 뜻, 절차, 보험금이 나오는지 같은 보장 여부를 묻는 질문이면 tool 과 not_calculable_topic 을 모두 비운다."
    )

    return ChatPromptTemplate.from_messages([("system", system_message), ("human", "질문: {question}")])


def choose_calculation_tool(question: str, chat_model: BaseChatModel) -> CalculationToolChoice:
    """Decide from the question alone; worked examples in the evidence tempt the model to calculate."""
    tool_choice_chain = build_tool_choice_prompt() | chat_model.with_structured_output(
        CalculationToolChoice, method="function_calling"
    )

    return CalculationToolChoice.model_validate(tool_choice_chain.invoke({"question": question}))


PARAMETER_EXTRACTION_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "너는 한국 금융문서에서 계산 파라미터를 뽑는 추출기다. 계산은 하지 마라.\n\n"
               "계산 종류: {calculator_label}\n\n"
               "규칙:\n"
               "1. 질문과 근거에서 실제로 읽은 값만 넣는다. 추측하거나 일반 상식으로 채우지 마라. 못 찾은 항목은 null 이다.\n"
               "2. 요율이 '( )%' 처럼 비어 있고 질문도 요율을 주지 않으면 null 이다. 근거의 '(예시)' 계산에 쓰인 요율은 "
               "실제 요율이 아니다.\n"
               "3. 질문이 주는 금액·기간·요율은 모두 넣는다. 기간은 항목이 요구하는 단위로 환산한다"
               "(예: '3년 만기 중 2년 뒤 상환' → days_remaining 365, days_total 1095).\n"
               "4. 질문이 금액·기간을 주지 않으면 근거의 예시값으로 대신하지 마라. null 로 둔다.\n"
               "5. basis_quote 는 근거 원문을 그대로 옮긴다. 요약하지 마라."),
    ("human", "질문: {question}\n\n--- 근거 시작 ---\n{context}\n--- 근거 끝 ---"),
])


def get_calculator_function(calculator_spec: CalculatorSpec) -> Callable[..., CalculationResult]:
    return getattr(financial_calculators, calculator_spec.function.split(".")[-1])


def build_parameter_extraction_schema(calculator_spec: CalculatorSpec) -> dict[str, Any]:
    """JSON schema with one required, nullable property per described parameter, typed by the function signature.

    With a free-form dict the model silently left parameters out; a required key makes it state null.
    """
    function_parameters = inspect.signature(get_calculator_function(calculator_spec)).parameters
    parameter_fields = {
        name: (function_parameters[name].annotation | None, Field(description=description))
        for name, description in (calculator_spec.from_question | calculator_spec.from_document).items()
    }

    extraction_model = create_model(
        "CalculationParameters",
        __doc__=f"{calculator_spec.label} 계산 재료",
        basis_article=(str, Field(description="근거 조항 번호 또는 근거 번호")),
        basis_quote=(str, Field(description="근거가 된 원문 한 문장(요약 금지)")),
        **parameter_fields,
    )

    return extraction_model.model_json_schema()


def extract_calculation_parameters_with_llm(
    question: str,
    retrieved_chunks: list[RetrievedChunk],
    calculator_spec: CalculatorSpec,
    chat_model: BaseChatModel,
) -> ExtractedCalculationParameters:
    extraction_chain = PARAMETER_EXTRACTION_PROMPT | chat_model.with_structured_output(
        build_parameter_extraction_schema(calculator_spec), method="function_calling"
    )
    extraction_output = dict(extraction_chain.invoke({
        "calculator_label": calculator_spec.label,
        "question": question,
        "context": format_retrieved_chunks_as_evidence_context(retrieved_chunks),
    }))

    # Values stay unchecked here; the calculator's own validation rejects wrong types and units.
    return ExtractedCalculationParameters(
        basis_article=extraction_output.pop("basis_article", None) or "",
        basis_quote=extraction_output.pop("basis_quote", None) or "",
        params=extraction_output,
    )


def list_required_parameters_given_by_question(calculator_spec: CalculatorSpec) -> list[str]:
    """Required parameters the document never gives (amount, period) must come from the question."""
    return [name for name in calculator_spec.required if name not in calculator_spec.from_document]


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


def normalize_calculation_parameters(
    parameters: dict[str, Any], question: str, calculator_spec: CalculatorSpec,
) -> dict[str, Any]:
    """Keep usable values only: no blanks, numbers as numbers, and no amount copied from a worked example."""
    normalized_parameters = coerce_numeric_strings_in_parameters(drop_blank_parameters(parameters))

    # A question without values means any amount in params is the document's worked example.
    if not question_gives_calculation_values(question):
        for name in list_required_parameters_given_by_question(calculator_spec):
            normalized_parameters.pop(name, None)

    return normalized_parameters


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
    tool_name: str, calculator_spec: CalculatorSpec, extracted_parameters: ExtractedCalculationParameters, question: str,
) -> CalculationOutcome:
    """Call the calculator when it has what it needs; otherwise say what is missing."""
    parameters = normalize_calculation_parameters(extracted_parameters.params, question, calculator_spec)
    missing_parameters = [name for name in calculator_spec.required if name not in parameters]

    if missing_parameters and not can_decide_without_required_parameters(calculator_spec, parameters):
        result = CalculationResult(abstain_reason=build_missing_parameter_message(calculator_spec, missing_parameters))
    else:
        result = run_calculator(calculator_spec, parameters)

    return CalculationOutcome(
        tool=tool_name, tool_label=calculator_spec.label, params=parameters, missing=missing_parameters,
        result=result,
        basis_article=extracted_parameters.basis_article, basis_quote=extracted_parameters.basis_quote,
    )


def calculate_for_question(
    question: str, retrieved_chunks: list[RetrievedChunk], chat_model: BaseChatModel,
) -> CalculationOutcome | None:
    """Choose a calculator, read its parameters from the evidence, and run it; None when none is needed."""
    # No tool: either a topic documents never give a value for, or not a calculation question.
    calculation_specs = load_calculation_specs()
    tool_choice = choose_calculation_tool(question, chat_model)
    calculator_spec = calculation_specs.calculators.get(tool_choice.tool)
    if calculator_spec is None:
        return build_not_calculable_outcome(tool_choice.not_calculable_topic, calculation_specs)

    extracted_parameters = extract_calculation_parameters_with_llm(
        question, retrieved_chunks, calculator_spec, chat_model,
    )

    return calculate_from_extracted_parameters(tool_choice.tool, calculator_spec, extracted_parameters, question)


def list_calculation_notices(calculation_result: CalculationResult) -> list[str]:
    notices = list(calculation_result.warnings)
    if calculation_result.uses_law_constants:
        notices.append(load_agent_policy().notices.law_constant)
    if calculation_result.abstain_reason:
        notices.append(calculation_result.abstain_reason)

    return notices


def calculate_with_extracted_parameters(state: AgentState) -> AgentState:
    """Graph node: add a calculation outcome to the state; other questions pass through untouched."""
    question = state["question"]
    if not looks_like_calculation_question(question):
        return {"trace": ["calc"]}

    # Without a real model nothing can read the clauses.
    chat_model = get_chat_model_for_role("extract", size="main")
    if is_fake_chat_model(chat_model):
        return {"trace": ["calc"], "notices": [load_agent_policy().notices.calculation_unavailable]}

    # A failed extraction only loses the calculation; the answer still uses the evidence.
    try:
        calculation_outcome = calculate_for_question(question, state["retrieved_chunks"], chat_model)
    except Exception:
        logger.exception("calculation parameter extraction failed")
        return {"trace": ["calc"], "notices": [load_agent_policy().notices.calculation_unavailable]}

    if calculation_outcome is None:
        return {"trace": ["calc"]}

    return {
        "trace": ["calc"],
        "calculation": calculation_outcome,
        "notices": list_calculation_notices(calculation_outcome.result),
    }
