"""Exact language-tag mapping for the pinned M2M-100 tokenizer."""

from __future__ import annotations


M2M100_LANGUAGE_CODES = frozenset(
    {
        "af", "am", "ar", "ast", "az", "ba", "be", "bg", "bn", "br",
        "bs", "ca", "ceb", "cs", "cy", "da", "de", "el", "en", "es",
        "et", "fa", "ff", "fi", "fr", "fy", "ga", "gd", "gl", "gu",
        "ha", "he", "hi", "hr", "ht", "hu", "hy", "id", "ig", "ilo",
        "is", "it", "ja", "jv", "ka", "kk", "km", "kn", "ko", "lb",
        "lg", "ln", "lo", "lt", "lv", "mg", "mk", "ml", "mn", "mr",
        "ms", "my", "ne", "nl", "no", "ns", "oc", "or", "pa", "pl",
        "ps", "pt", "ro", "ru", "sd", "si", "sk", "sl", "so", "sq",
        "sr", "ss", "su", "sv", "sw", "ta", "th", "tl", "tn", "tr",
        "uk", "ur", "uz", "vi", "wo", "xh", "yi", "yo", "zh", "zu",
    }
)


def m2m100_language_code(language_tag: str) -> str:
    """Return an exact model code; regional or approximate fallback is forbidden."""

    if language_tag not in M2M100_LANGUAGE_CODES:
        raise ValueError(f"unsupported M2M-100 language tag: {language_tag}")
    return language_tag


__all__ = ["M2M100_LANGUAGE_CODES", "m2m100_language_code"]
