"""Verify literal passages against cited, archived source fragments."""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation

from hikari.evidence.models import EvidenceFragment
from hikari.validation.models import QuoteCheck


_NUMBER = re.compile(
    r"(?<![\w.,+\-−])[-+−]?\d+(?:\.\d+)?(?:[eE][-+−]?\d+)?(?!\w|[.,]\d)"
)


def verify_quote(
    quote: object,
    cited_fragments: Iterable[EvidenceFragment],
    *,
    require_literal_value: bool = False,
    value: object = None,
) -> QuoteCheck:
    if not isinstance(quote, str) or not quote.strip() or len(quote) > 4000:
        return QuoteCheck(literal_value_found=False if require_literal_value else None)
    fragment_ids = tuple(
        dict.fromkeys(
            fragment.fragment_id for fragment in cited_fragments if quote in fragment.content
        )
    )
    return QuoteCheck(
        quote_fragment_ids=fragment_ids,
        quoted_excerpt=quote if fragment_ids else None,
        literal_value_found=(
            bool(fragment_ids) and _literal_occurs(value, quote)
            if require_literal_value
            else None
        ),
    )


def _literal_occurs(value: object, quote: str) -> bool:
    if isinstance(value, str) and value.strip():
        return re.search(rf"(?<!\w){re.escape(value)}(?!\w)", quote) is not None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    expected = Decimal(str(value))
    if not expected.is_finite():
        return False
    for match in _NUMBER.finditer(quote):
        try:
            candidate = Decimal(match.group().replace("−", "-"))
        except InvalidOperation:
            continue
        if candidate == expected:
            return True
    return False
