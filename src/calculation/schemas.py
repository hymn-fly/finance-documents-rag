"""Schemas for the calculator specs in calc_specs.yaml."""

from pydantic import BaseModel, ConfigDict


class CalculatorSpec(BaseModel):
    """One calculator tool: its function and which parameters the question or document must give."""

    model_config = ConfigDict(extra="ignore")

    label: str
    function: str
    required: list[str] = []
    from_document: dict[str, str] = {}


class NotCalculableTopic(BaseModel):
    reason: str
    correct_answer: str


class CalculationSpecs(BaseModel):
    calculators: dict[str, CalculatorSpec]
    not_calculable: dict[str, NotCalculableTopic]
