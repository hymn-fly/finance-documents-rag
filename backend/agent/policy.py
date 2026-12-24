"""Typed access to policy.yaml: customer-facing messages, retrieval sizes and masking patterns."""

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

AGENT_POLICY_PATH = Path(__file__).parent / "policy.yaml"


class PolicySection(BaseModel):
    """A misspelled or leftover key in policy.yaml fails at load time."""

    model_config = ConfigDict(extra="forbid")


class RetrievalPolicy(PolicySection):
    candidates: int
    top_k: int
    min_context_chars: int


class AbstainMessages(PolicySection):
    no_evidence: str
    insufficient: str
    out_of_document: str
    missing_parameter: str
    missing_in_question: str


class CalculationPolicy(PolicySection):
    max_cases: int


class EscalationPolicy(PolicySection):
    triggers: list[str]
    message: str


class NoticeMessages(PolicySection):
    ai_generated: str
    masked_personal_information: str
    filters_relaxed: str
    expired_document: str
    synthetic: str
    law_constant: str
    range_only: str
    calculation_case_limit: str
    calculation_unavailable: str


class PersonalInformationPolicy(PolicySection):
    # Kind shown to the customer → regular expression, applied in order.
    patterns: dict[str, str]


class AgentPolicy(PolicySection):
    policy_version: str
    retrieval: RetrievalPolicy
    abstain: AbstainMessages
    calculation: CalculationPolicy
    escalation: EscalationPolicy
    notices: NoticeMessages
    personal_information: PersonalInformationPolicy


@lru_cache
def load_agent_policy() -> AgentPolicy:
    return AgentPolicy.model_validate(yaml.safe_load(AGENT_POLICY_PATH.read_text(encoding="utf-8")))
