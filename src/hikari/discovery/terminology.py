"""Ground local search vocabulary in a seed response before expanding a query."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict

from hikari.acquisition.models import SearchResponse, SearchTerminologySuggestion


_WITHOUT_WORD_SPACES = re.compile(
    r"[\u0e00-\u0fff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]"
)
_SEARCH_OPERATORS = {"and", "or", "not"}
_QUERY_ONLY_ROLES = {"target_concept", "target_measurement"}
_QUOTATION_PAIRS = {'"': '"', "'": "'", "“": "”", "‘": "’", "«": "»", "„": "“", "「": "」", "『": "』"}


def normalized_text(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def contains_phrase(text: str, phrase: str) -> bool:
    text, phrase = normalized_text(text), normalized_text(phrase)
    if not phrase:
        return False
    if _WITHOUT_WORD_SPACES.search(phrase):
        return phrase in text
    return bool(re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text))


def grounded_suggestions(
    response: SearchResponse, seeds: tuple[str, ...],
) -> tuple[SearchTerminologySuggestion, ...]:
    """Keep short phrases visibly attested in the cited seed title or snippet."""
    available = {
        item.uri: (normalized_text(item.title), normalized_text(item.snippet))
        for item in response.candidates
    }
    seed_terms = {normalized_text(seed) for seed in seeds}
    selected = []
    seen = set()
    for item in response.terminology_suggestions:
        term = normalized_text(item.term)
        replacement = normalized_text(item.replaces)
        excerpt = item.excerpt.strip()
        if len(excerpt) > 2 and _QUOTATION_PAIRS.get(excerpt[0]) == excerpt[-1]:
            excerpt = excerpt[1:-1].strip()
        words = term.split()
        if (
            not words or len(words) > 8 or set(words) & _SEARCH_OPERATORS
            or not all(
                char.isalnum() or unicodedata.category(char).startswith("M") or char in " -’'"
                for char in term
            )
            or term in seed_terms
            or (replacement and replacement not in seed_terms)
            or not contains_phrase(excerpt, item.term)
            or not any(normalized_text(excerpt) in text for text in available.get(item.source_uri, ()))
        ):
            continue
        key = (item.language, term, replacement, item.role)
        if key in seen:
            continue
        seen.add(key)
        selected.append(item.model_copy(update={"term": " ".join(item.term.split()), "excerpt": excerpt}))
    return tuple(selected)


def localized_queries(
    terminology: tuple[str, ...],
    geographic_constraints: tuple[str, ...],
    temporal_constraints: tuple[str, ...],
    suggestions: tuple[SearchTerminologySuggestion, ...],
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Return scoped query variants and their localized relevance terms."""
    by_language = defaultdict(list)
    for item in suggestions:
        if item.role in _QUERY_ONLY_ROLES:
            by_language[item.language].append(item)
    queries = []
    for items in by_language.values():
        alternatives: dict[str, list[str]] = defaultdict(list)
        extras = []
        for item in items:
            if item.replaces:
                alternatives[normalized_text(item.replaces)].append(item.term)
            else:
                extras.append(item.term)
        primary = {seed: terms[0] for seed, terms in alternatives.items()}
        variants = [primary]
        variants.extend(
            primary | {seed: alternate}
            for seed, options in alternatives.items() for alternate in options[1:]
        )
        for replacements in variants:
            terms = tuple(replacements.get(normalized_text(term), term) for term in terminology)
            query = " ".join(dict.fromkeys((*terms, *extras, *geographic_constraints, *temporal_constraints)))
            if 0 < len(query) <= 500:
                queries.append((query, tuple(dict.fromkeys((*terms, *extras)))))
    return tuple(queries)
