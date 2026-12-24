"""Keyword retrieval: score Qdrant chunk payloads with BM25 over Kiwi morpheme tokens."""

import re
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cache

import numpy as np
from kiwipiepy import Kiwi, Token
from rank_bm25 import BM25Okapi

from index.qdrant_store import DEFAULT_COLLECTION_NAME, load_all_chunk_payloads
from index.schemas import ChunkPointPayload, RetrievedChunk
from index.search_text import build_search_text
from retrieval.dense_search import DEFAULT_TOP_K, get_local_qdrant_client
from retrieval.query_filters import chunk_payload_matches_query_filters
from retrieval.schemas import QueryFilters

ARTICLE_NUMBER_PATTERN = re.compile(r"제\s*(\d+)\s*조(?:\s*의\s*(\d+))?")
# Content morphemes only: nouns, numerals, verb/adjective stems, roots, foreign/Hanja/number symbols.
BM25_KEPT_POS_TAGS = frozenset({"NNG", "NNP", "NR", "VV", "VA", "XR", "SL", "SN", "SH"})
EMPTY_DOCUMENT_PLACEHOLDER_TOKEN = "<empty>"


@dataclass(frozen=True)
class Bm25ChunkIndex:
    """BM25 scorer whose document positions line up with chunk_payloads."""

    chunk_payloads: list[ChunkPointPayload]
    bm25: BM25Okapi


@cache
def get_kiwi_tokenizer() -> Kiwi:
    return Kiwi(num_workers=-1)


def build_canonical_article_token(article_match: re.Match[str]) -> str:
    article_number, sub_article_number = article_match.groups()
    canonical_article_token = f"제{int(article_number)}조"

    if sub_article_number is None:
        return canonical_article_token

    return f"{canonical_article_token}의{int(sub_article_number)}"


def extract_article_tokens_and_remaining_text(text: str) -> tuple[list[str], str]:
    article_tokens = [build_canonical_article_token(match) for match in ARTICLE_NUMBER_PATTERN.finditer(text)]
    remaining_text = ARTICLE_NUMBER_PATTERN.sub(" ", text)

    return article_tokens, remaining_text


def select_bm25_terms_from_kiwi_tokens(kiwi_tokens: Iterable[Token]) -> list[str]:
    # Irregular stems carry a suffix (VV-I, VA-R), so compare the base tag.
    bm25_terms: list[str] = []
    for kiwi_token in kiwi_tokens:
        base_tag = kiwi_token.tag.split("-")[0]
        if base_tag not in BM25_KEPT_POS_TAGS:
            continue

        bm25_terms.append(kiwi_token.form.rstrip(".") if base_tag == "SN" else kiwi_token.form)

    return bm25_terms


def tokenize_korean_texts_for_bm25(texts: Sequence[str]) -> list[list[str]]:
    # Pull article numbers out first so Kiwi does not split their digits again.
    article_tokens_and_remaining_texts = [extract_article_tokens_and_remaining_text(text) for text in texts]
    remaining_texts = [remaining_text for _, remaining_text in article_tokens_and_remaining_texts]

    # Tokenize the rest in one Kiwi batch and keep content morphemes.
    kiwi_token_lists = get_kiwi_tokenizer().tokenize(remaining_texts)

    return [
        article_tokens + select_bm25_terms_from_kiwi_tokens(kiwi_tokens)
        for (article_tokens, _), kiwi_tokens in zip(article_tokens_and_remaining_texts, kiwi_token_lists, strict=True)
    ]


def tokenize_korean_text_for_bm25(text: str) -> list[str]:
    return tokenize_korean_texts_for_bm25([text])[0]


def build_bm25_chunk_index(chunk_payloads: list[ChunkPointPayload]) -> Bm25ChunkIndex:
    tokenized_chunk_texts = tokenize_korean_texts_for_bm25([
        build_search_text(chunk_payload.section_title, chunk_payload.text) for chunk_payload in chunk_payloads
    ])
    bm25_documents = [tokens or [EMPTY_DOCUMENT_PLACEHOLDER_TOKEN] for tokens in tokenized_chunk_texts]

    return Bm25ChunkIndex(chunk_payloads=chunk_payloads, bm25=BM25Okapi(bm25_documents))


@cache
def get_bm25_chunk_index(collection_name: str = DEFAULT_COLLECTION_NAME) -> Bm25ChunkIndex:
    start_time = time.perf_counter()
    chunk_payloads = load_all_chunk_payloads(get_local_qdrant_client(), collection_name)
    bm25_chunk_index = build_bm25_chunk_index(chunk_payloads)

    elapsed_seconds = time.perf_counter() - start_time
    print(f"[BM25] indexed {len(chunk_payloads)} chunks from {collection_name} in {elapsed_seconds:.1f}s")

    return bm25_chunk_index


def rank_chunks_in_bm25_index(
    bm25_chunk_index: Bm25ChunkIndex,
    query: str,
    top_k: int,
    query_filters: QueryFilters | None = None,
) -> list[RetrievedChunk]:
    """Score every chunk, then walk down the ranking keeping positive-score chunks that pass the filters."""
    bm25_scores = bm25_chunk_index.bm25.get_scores(tokenize_korean_text_for_bm25(query))

    ranked_chunks: list[RetrievedChunk] = []
    for position in np.argsort(-bm25_scores, kind="stable"):
        if len(ranked_chunks) == top_k or bm25_scores[position] <= 0:
            break

        chunk_payload = bm25_chunk_index.chunk_payloads[position]
        if query_filters is None or chunk_payload_matches_query_filters(chunk_payload, query_filters):
            ranked_chunks.append(RetrievedChunk(score=float(bm25_scores[position]), payload=chunk_payload))

    return ranked_chunks


def search_chunks_by_bm25(
    query: str,
    top_k: int = DEFAULT_TOP_K,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    query_filters: QueryFilters | None = None,
) -> list[RetrievedChunk]:
    return rank_chunks_in_bm25_index(get_bm25_chunk_index(collection_name), query, top_k, query_filters)
