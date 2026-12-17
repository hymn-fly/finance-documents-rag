"""Expand a question with document vocabulary; the search query when no LLM can rewrite it."""

# Words customers use → words the documents use.
DOCUMENT_TERMS_BY_CUSTOMER_TERM: dict[str, list[str]] = {
    "자기부담금": ["공제금액", "본인부담금", "면책금액"],
    "본인부담": ["공제금액", "자기부담률"],
    "리볼빙": ["일부결제금액이월약정", "회전결제"],
    "중도해지금리": ["중도해지이율", "중도해지이자율"],
    "중도상환수수료": ["중도상환해약금", "조기상환수수료"],
    "연체금리": ["연체이자율", "지연배상금률", "지연배상금"],
    "대출금리": ["약정이자율", "적용금리"],
    "해지환급금": ["해약환급금", "환급금"],
    "만기금리": ["만기후이율", "만기후금리"],
    "가입금액": ["보험가입금액", "계약금액"],
    "알릴의무": ["고지의무", "계약 전 알릴 의무"],
    "현금서비스": ["단기카드대출"],
    "카드론": ["장기카드대출"],
}


def expand_query_terms_with_aliases(question: str) -> str:
    """Append the aliases of every known term in the question, in both directions."""
    alias_terms: list[str] = []
    for customer_term, document_terms in DOCUMENT_TERMS_BY_CUSTOMER_TERM.items():
        if customer_term in question:
            alias_terms += document_terms
        if any(document_term in question for document_term in document_terms):
            alias_terms.append(customer_term)

    # Terms already in the question add nothing.
    new_terms = [term for term in dict.fromkeys(alias_terms) if term not in question]

    return " ".join([question, *new_terms])
