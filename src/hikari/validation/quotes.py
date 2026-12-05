"""Verify literal passages against cited, archived source fragments."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation

from hikari.evidence.models import EvidenceFragment, SourceArtifact
from hikari.validation.models import QuoteCheck

_NUMBER = re.compile(
    r"(?<![\w.,+\-−])[-+−]?\d+(?:\.\d+)?(?:[eE][-+−]?\d+)?(?!\w|[.,]\d)"
)

_ENGLISH_GROUPED_NUMBER = re.compile(
    r"(?<![\w.,+\-−])[-+−]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\w|[.,]\d)"
)


def verify_quote(
    quote: object,
    cited_fragments: Iterable[EvidenceFragment],
    *,
    require_literal_value: bool = False,
    value: object = None,
    source_artifacts: Mapping[str, SourceArtifact] | None = None,
) -> QuoteCheck:
    if not isinstance(quote, str) or not quote.strip() or len(quote) > 4000:
        return QuoteCheck(literal_value_found=False if require_literal_value else None)
    sources = source_artifacts or {}
    matches = tuple(
        fragment for fragment in cited_fragments
        if quote in fragment.content and not _provisional(sources.get(fragment.artifact_id))
    )
    fragment_ids = tuple(dict.fromkeys(fragment.fragment_id for fragment in matches))
    english_grouping = any(
        (artifact.language or "").replace("_", "-").split("-")[0].casefold() == "en"
        for fragment in matches if (artifact := sources.get(fragment.artifact_id)) is not None
    )
    return QuoteCheck(
        quote_fragment_ids=fragment_ids,
        quoted_excerpt=quote if fragment_ids else None,
        literal_value_found=(
            bool(fragment_ids) and _literal_occurs(value, quote, english_grouping=english_grouping)
            if require_literal_value
            else None
        ),
    )


def _provisional(artifact: SourceArtifact | None) -> bool:
    if artifact is None:
        return False
    provider_metadata = artifact.metadata.get("provider_metadata")
    return (
        artifact.metadata.get("snapshot_fidelity") == "model_mediated_provisional"
        or isinstance(provider_metadata, dict)
        and provider_metadata.get("snapshot_fidelity") == "model_mediated_provisional"
    )


def _literal_occurs(value: object, quote: str, *, english_grouping: bool = False) -> bool:
    if isinstance(value, str) and value.strip():
        return re.search(rf"(?<!\w){re.escape(value)}(?!\w)", quote) is not None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    expected = Decimal(str(value))
    if not expected.is_finite():
        return False
    numbers = [match.group() for match in _NUMBER.finditer(quote)]
    if english_grouping:
        numbers.extend(match.group().replace(",", "") for match in _ENGLISH_GROUPED_NUMBER.finditer(quote))
    for number in numbers:
        try:
            candidate = Decimal(number.replace("−", "-"))
        except InvalidOperation:
            continue
        if candidate == expected:
            return True
    return False
