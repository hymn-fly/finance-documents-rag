"""Text of a chunk as embedding, BM25 and reranking see it."""


def build_search_text(section_title: str, text: str) -> str:
    """Prefix the title of the terms: the clauses of 특별약관1 and 특별약관2 are otherwise nearly identical."""
    return f"[{section_title}] {text}" if section_title else text
