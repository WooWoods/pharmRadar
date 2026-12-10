"""Shared locale resolution and bilingual text selection helpers."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import Depends, Header, Query

Locale = Literal["zh", "en"]
DEFAULT_LOCALE: Locale = "zh"


def parse_locale(
    lang: str | None = None,
    accept_language: str | None = None,
) -> Locale:
    """Resolve request locale ('zh' or 'en') from explicit query param or Accept-Language."""
    if lang:
        normalized = lang.strip().lower()
        if normalized == "en" or normalized.startswith("en-"):
            return "en"
        if normalized == "zh" or normalized.startswith("zh-"):
            return "zh"

    if accept_language:
        for raw_part in accept_language.split(","):
            tag = raw_part.split(";", 1)[0].strip().lower()
            if not tag:
                continue
            if tag == "en" or tag.startswith("en-"):
                return "en"
            if tag == "zh" or tag.startswith("zh-"):
                return "zh"

    return DEFAULT_LOCALE


def get_request_locale(
    lang: Annotated[str | None, Query(max_length=16)] = None,
    accept_language: Annotated[str | None, Header(alias="Accept-Language")] = None,
) -> Locale:
    """FastAPI dependency returning the resolved request locale."""
    return parse_locale(lang=lang, accept_language=accept_language)


LocaleDep = Annotated[Locale, Depends(get_request_locale)]


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return value if stripped else None


def pick_localized_text(
    locale: Locale,
    *,
    zh: str | None,
    en: str | None,
    fallback: str | None = None,
) -> str | None:
    """Pick localized text for the target locale with graceful fallback."""
    candidates = (
        (_clean_text(zh), _clean_text(fallback), _clean_text(en))
        if locale == "zh"
        else (_clean_text(en), _clean_text(fallback), _clean_text(zh))
    )
    for item in candidates:
        if item is not None:
            return item
    return None


def pick_required_text(
    locale: Locale,
    *,
    zh: str | None,
    en: str | None,
    fallback: str,
) -> str:
    """Pick localized text for the target locale, guaranteed to return a string."""
    picked = pick_localized_text(locale, zh=zh, en=en, fallback=fallback)
    return picked if picked is not None else fallback
