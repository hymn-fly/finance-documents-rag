"""Calculation node: the LLM only extracts parameters; pure functions do the arithmetic.

Asking a model to "calculate" yields plausible wrong numbers: one early-termination rate has
three formulas, and truncation and month rules differ by bank. So the model's job is narrowed
to reading rates, bands, minimum rates, truncation rules and the basis article from the
retrieved clauses. When a required parameter is missing from the document (a rate printed as
'( )%'), we do not calculate.
"""

import re
from functools import lru_cache
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate

from agent.schemas import ExtractedCalculationParameters
from calculation.calculation_specs import load_calculation_specs
from calculation.schemas import CalculationSpecs, CalculatorSpec
from index.schemas import RetrievedChunk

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

EVIDENCE_CONTEXT_CHUNK_LIMIT = 6
EVIDENCE_CONTEXT_CHARS_PER_CHUNK = 900


def looks_like_calculation_question(question: str) -> bool:
    return bool(CALCULATION_QUESTION_PATTERN.search(question))


def question_gives_calculation_values(question: str) -> bool:
    """Whether the question supplies values (amount, period, rate); years, dates and article numbers do not count.

    Even when told not to, the model sometimes copies the document's worked example
    (1억 원, 2년 뒤) as if the question gave it, so the code checks again.
    """
    return bool(NUMBER_PATTERN.search(NON_VALUE_NUMBER_PATTERN.sub(" ", question)))


def format_calculators_for_prompt(calculation_specs: CalculationSpecs) -> str:
    calculator_lines = []
    for tool_name, calculator_spec in calculation_specs.calculators.items():
        line = f"- {tool_name}: {calculator_spec.label}  필수={calculator_spec.required}"
        if calculator_spec.from_document:
            line += f"  그 밖에={list(calculator_spec.from_document)}"
        calculator_lines.append(line)

    return "\n".join(calculator_lines)


def format_not_calculable_topics_for_prompt(calculation_specs: CalculationSpecs) -> str:
    return "\n".join(f"- {topic}: {spec.reason}" for topic, spec in calculation_specs.not_calculable.items())


@lru_cache
def build_parameter_extraction_prompt() -> ChatPromptTemplate:
    calculation_specs = load_calculation_specs()

    system_message = (
        "너는 한국 금융문서에서 계산 파라미터를 뽑는 추출기다. 계산은 하지 마라.\n\n"
        f"쓸 수 있는 Tool:\n{format_calculators_for_prompt(calculation_specs)}\n\n"
        "계산하면 안 되는 것(tool 을 비우고 missing 에 이유를 적어라):\n"
        f"{format_not_calculable_topics_for_prompt(calculation_specs)}\n\n"
        "규칙:\n"
        "1. params 에는 근거에서 실제로 읽은 값만 넣는다. 추측하거나 일반 상식으로 채우지 마라.\n"
        "2. 요율이 '( )%' 처럼 비어 있으면 그 이름을 missing 에 넣는다.\n"
        "3. 질문이 주는 값(금액·기간)은 params 에 넣어도 된다. 기간은 함수가 받는 단위로 환산한다"
        "(예: '3년 만기 중 2년 뒤 상환' → days_remaining 365, days_total 1095). 숫자는 숫자형으로 넣는다.\n"
        "4. basis_quote 는 근거 원문을 그대로 옮긴다. 요약하지 마라.\n"
        "5. 질문이 금액·기간을 주지 않으면 근거의 예시값으로 대신하지 마라. 그 이름을 missing 에 넣는다."
    )

    return ChatPromptTemplate.from_messages(
        [
            ("system", system_message),
            ("human", "질문: {question}\n\n--- 근거 시작 ---\n{context}\n--- 근거 끝 ---"),
        ]
    )


def format_retrieved_chunks_as_evidence_context(retrieved_chunks: list[RetrievedChunk]) -> str:
    return "\n\n".join(
        f"[{position}] {chunk.payload.doc_id} {chunk.payload.article} (p{chunk.payload.page_start})\n"
        f"{chunk.payload.text[:EVIDENCE_CONTEXT_CHARS_PER_CHUNK]}"
        for position, chunk in enumerate(retrieved_chunks[:EVIDENCE_CONTEXT_CHUNK_LIMIT], start=1)
    )


def extract_calculation_parameters_with_llm(
    question: str,
    retrieved_chunks: list[RetrievedChunk],
    chat_model: BaseChatModel,
) -> ExtractedCalculationParameters:
    # Free-form params dict is not allowed by strict json_schema, so force a tool call instead.
    extraction_chain = build_parameter_extraction_prompt() | chat_model.with_structured_output(
        ExtractedCalculationParameters, method="function_calling"
    )

    extraction_output = extraction_chain.invoke(
        {"question": question, "context": format_retrieved_chunks_as_evidence_context(retrieved_chunks)}
    )

    return ExtractedCalculationParameters.model_validate(extraction_output)


def list_required_parameters_given_by_question(calculator_spec: CalculatorSpec) -> list[str]:
    """Required parameters the document never gives (amount, period) must come from the question."""
    return [name for name in calculator_spec.required if name not in calculator_spec.from_document]


def narrow_missing_to_required_parameters(calculator_spec: CalculatorSpec, missing_descriptions: list[str]) -> list[str]:
    """Map the model's free-text missing entries to required parameter names; drop everything else.

    The model writes sentences ("윤년이 끼는 경우 days_remaining"). Optional from_document
    parameters must not block the calculation; the calculator reports them itself if needed.
    """
    required_missing: list[str] = []
    for description in missing_descriptions:
        for required_name in calculator_spec.required:
            if required_name in description and required_name not in required_missing:
                required_missing.append(required_name)

    return required_missing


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


def normalize_extracted_calculation_parameters(
    extracted_parameters: ExtractedCalculationParameters,
    question: str,
    calculation_specs: CalculationSpecs,
) -> ExtractedCalculationParameters:
    """Restrict missing to known required names, flag question values the question never gave, and coerce params.

    An empty or unknown tool is returned unchanged; the caller abstains on it.
    """
    calculator_spec = calculation_specs.calculators.get(extracted_parameters.tool)
    if calculator_spec is None:
        return extracted_parameters

    # Keep only missing entries that name a required parameter.
    missing_parameters = narrow_missing_to_required_parameters(calculator_spec, extracted_parameters.missing)

    # A question without values means any amount in params is the document's worked example.
    parameters_from_question = list_required_parameters_given_by_question(calculator_spec)
    if parameters_from_question and not question_gives_calculation_values(question):
        missing_parameters = sorted(set(missing_parameters) | set(parameters_from_question))

    return extracted_parameters.model_copy(
        update={
            "missing": missing_parameters,
            "params": coerce_numeric_strings_in_parameters(extracted_parameters.params),
        }
    )
