"""Schemas for the calculator specs in calc_specs.yaml and for calculator results."""

from typing import Any

from pydantic import BaseModel, ConfigDict


class CalculationResult(BaseModel):
    """What a calculator returns: a value with its steps, or no value and the reason."""

    value: int | float | None = None
    unit: str = ""
    steps: list[str] = []
    # Options that changed the result (truncation, month rule, waiver), for the trace.
    rules: dict[str, Any] = {}
    warnings: list[str] = []
    abstain_reason: str | None = None
    # A rate came from law_constants, not from the retrieved document.
    uses_law_constants: bool = False


class CalculatorSpec(BaseModel):
    """One calculator tool: its function and which parameters the question or document must give.

    Parameter descriptions read "이름(단위). 설명"; the part before ". " is shown to customers.
    """

    model_config = ConfigDict(extra="ignore")

    label: str
    function: str
    required: list[str] = []
    from_question: dict[str, str] = {}
    from_document: dict[str, str] = {}
    # from_question names the document also states; read there when the question leaves them out.
    document_fallback: list[str] = []
    # from_document names never read from the question alone, where the model guesses them.
    document_only: list[str] = []
    # Parameter → its value → parameters that value makes required (inpatient needs payout_pct).
    required_when: dict[str, dict[str, list[str]]] = {}
    # When all of these are known the function can decide without the required parameters.
    required_unless: list[str] = []


class NotCalculableTopic(BaseModel):
    reason: str
    correct_answer: str
    # The document publishes a range (rates by credit score), so only the personal value is unknown.
    published_as_range: bool = False


class CalculationSpecs(BaseModel):
    calculators: dict[str, CalculatorSpec]
    not_calculable: dict[str, NotCalculableTopic]
