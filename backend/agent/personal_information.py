"""Mask personal information in a question before it reaches search, the LLM or traces."""

import re

from agent.policy import load_agent_policy
from agent.schemas import MaskedQuestion


def mask_personal_information(question: str) -> MaskedQuestion:
    masked_text = question
    detected_kinds: list[str] = []
    for kind, pattern in load_agent_policy().personal_information.patterns.items():
        masked_text, replacement_count = re.subn(pattern, f"[{kind}]", masked_text)
        if replacement_count:
            detected_kinds.append(kind)

    return MaskedQuestion(text=masked_text, detected_kinds=detected_kinds)
