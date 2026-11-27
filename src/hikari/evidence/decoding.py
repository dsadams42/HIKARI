"""Strict, bounded text decoding for scientific evidence."""

from __future__ import annotations

import codecs

from pydantic import BaseModel, ConfigDict, Field


class DecodingModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TextDecodingPolicy(DecodingModel):
    max_bytes: int = Field(default=25_000_000, gt=0)
    declared_encoding: str | None = None
    allowed_declared_encodings: tuple[str, ...] = (
        "utf-8",
        "utf-8-sig",
        "utf-16-le",
        "utf-16-be",
        "windows-1252",
        "iso-8859-1",
    )


class DecodedText(DecodingModel):
    text: str
    encoding: str
    replacement_count: int = Field(default=0, ge=0)
    bom_present: bool = False


def decode_text(content: bytes, policy: TextDecodingPolicy) -> DecodedText:
    if len(content) > policy.max_bytes:
        raise ValueError(f"evidence exceeds decoding byte limit ({policy.max_bytes})")

    bom_present = False
    if content.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
        bom_present = True
    elif content.startswith(codecs.BOM_UTF16_LE):
        encoding = "utf-16-le"
        content = content[len(codecs.BOM_UTF16_LE) :]
        bom_present = True
    elif content.startswith(codecs.BOM_UTF16_BE):
        encoding = "utf-16-be"
        content = content[len(codecs.BOM_UTF16_BE) :]
        bom_present = True
    elif policy.declared_encoding is not None:
        encoding = policy.declared_encoding.lower()
        if encoding not in policy.allowed_declared_encodings:
            raise ValueError(f"declared encoding is not allowed: {encoding}")
    else:
        encoding = "utf-8"
    try:
        text = content.decode(encoding, errors="strict")
    except (UnicodeDecodeError, LookupError) as exc:
        raise ValueError(f"evidence is not valid UTF-8 or declared encoding: {exc}") from exc
    return DecodedText(
        text=text,
        encoding=encoding,
        replacement_count=0,
        bom_present=bom_present,
    )


__all__ = ["DecodedText", "TextDecodingPolicy", "decode_text"]
