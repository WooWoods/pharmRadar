"""Bilingual translation engine, glossary/salt matcher, protection rules, and lazy queue."""

from __future__ import annotations

import asyncio
import csv
import json
import logging
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.approvals.models import RegulatoryApproval
from src.drugs.models import Drug, Organization
from src.i18n import Locale
from src.intelligence.config import TranslationSettings, translation_settings
from src.intelligence.models import EvidenceDoc, RdEvent
from src.trials.models import ClinicalTrial

logger = logging.getLogger(__name__)

_DEFAULT_GLOSSARY_PATH = (
    Path(__file__).resolve().parents[2] / "data" / "glossary" / "inn_zh_map.csv"
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_RD_CODE_RE = re.compile(
    r"^(?:[A-Z]{1,6}[-_]?\d{2,6}[A-Z0-9-]*|[A-Z]{2,5}\d{3,}[A-Z0-9-]*)$",
    re.IGNORECASE,
)

# Ordered longest-first for suffix/prefix stripping
_SALT_PREFIXES: tuple[tuple[str, str], ...] = (
    ("liposomal ", "脂质体"),
    ("pegylated liposomal ", "聚乙二醇化脂质体"),
    ("pegylated ", "聚乙二醇化"),
    ("nab-", "白蛋白结合型"),
)

_SALT_SUFFIXES: tuple[tuple[str, str], ...] = (
    (" dihydrochloride", "二盐酸盐"),
    (" hydrochloride", "盐酸盐"),
    (" hcl", "盐酸盐"),
    (" dimaleate", "二马来酸盐"),
    (" maleate", "马来酸盐"),
    (" mesylate", "甲磺酸盐"),
    (" dimesylate", "二甲磺酸盐"),
    (" tosylate", "甲苯磺酸盐"),
    (" besylate", "苯磺酸盐"),
    (" disodium", "二钠"),
    (" sodium", "钠"),
    (" potassium", "钾"),
    (" calcium", "钙"),
    (" sulfate", "硫酸盐"),
    (" acetate", "醋酸盐"),
    (" phosphate", "磷酸盐"),
    (" citrate", "枸橼酸盐"),
    (" tartrate", "酒石酸盐"),
    (" succinate", "琥珀酸"),
    (" fumarate", "富马酸盐"),
    (" malate", "苹果酸盐"),
    (" lactate", "乳酸盐"),
    (" bromide", "溴化物"),
    (" chloride", "氯化物"),
    (" tromethamine", "氨丁三醇"),
    (" hydrate", "水合物"),
)

# Salts that are idiomatically prefixes in Chinese INN (e.g., 盐酸多柔比星 vs 奥沙利铂)
_PREFIX_STYLE_SALTS: dict[str, str] = {
    "盐酸盐": "盐酸",
    "二盐酸盐": "二盐酸",
    "甲磺酸盐": "甲磺酸",
    "二甲磺酸盐": "二甲磺酸",
    "马来酸盐": "马来酸",
    "二马来酸盐": "二马来酸",
    "甲苯磺酸盐": "甲苯磺酸",
    "苯磺酸盐": "苯磺酸",
    "硫酸盐": "硫酸",
    "醋酸盐": "醋酸",
    "磷酸盐": "磷酸",
    "枸橼酸盐": "枸橼酸",
    "酒石酸盐": "酒石酸",
    "富马酸盐": "富马酸",
    "苹果酸盐": "苹果酸",
    "乳酸盐": "乳酸",
}


class I18nSource(StrEnum):
    """Provenance tag for translated fields stored in extra_meta['i18n_source']."""

    OFFICIAL_INN = "OFFICIAL_INN"
    CURATED_INN = "CURATED_INN"
    ADMIN = "ADMIN"
    MINIMAX = "MINIMAX"
    SAME_LANG = "SAME_LANG"


PROTECTED_I18N_SOURCES: frozenset[str] = frozenset(
    {
        I18nSource.OFFICIAL_INN.value,
        I18nSource.CURATED_INN.value,
        I18nSource.ADMIN.value,
    }
)


def has_cjk(text: str | None) -> bool:
    """Return True when text contains at least one CJK Unified Ideograph."""
    return bool(text and _CJK_RE.search(text))


def is_rd_code(name: str | None) -> bool:
    """Return True if a drug name looks like an R&D code (e.g., AZD9291, SHR-1210, DS-8201)."""
    if not name:
        return False
    cleaned = name.strip()
    if " " in cleaned or has_cjk(cleaned):
        return False
    return bool(_RD_CODE_RE.match(cleaned))


def get_field_i18n_source(extra_meta: dict[str, Any] | None, field: str) -> str | None:
    """Read the recorded i18n source for a specific field from extra_meta."""
    if not isinstance(extra_meta, dict):
        return None
    mapping = extra_meta.get("i18n_source")
    if not isinstance(mapping, dict):
        return None
    raw = mapping.get(field)
    return str(raw) if raw is not None else None


def can_overwrite_field(
    extra_meta: dict[str, Any] | None,
    field: str,
    incoming_source: I18nSource | str,
) -> bool:
    """Enforce protection rules: automated sources never overwrite curated/official/admin locks."""
    incoming = str(incoming_source)
    if incoming == I18nSource.ADMIN.value:
        return True
    current = get_field_i18n_source(extra_meta, field)
    if current in PROTECTED_I18N_SOURCES:
        if (
            current == I18nSource.CURATED_INN.value
            and incoming == I18nSource.OFFICIAL_INN.value
        ):
            return True
        return False
    return True


def with_i18n_source(
    extra_meta: dict[str, Any] | None,
    field: str,
    source: I18nSource | str,
) -> dict[str, Any]:
    """Return a fresh extra_meta dict with extra_meta['i18n_source'][field] updated."""
    next_meta: dict[str, Any] = dict(extra_meta) if isinstance(extra_meta, dict) else {}
    existing_sources = next_meta.get("i18n_source")
    next_sources: dict[str, str] = (
        dict(existing_sources) if isinstance(existing_sources, dict) else {}
    )
    next_sources[field] = str(source)
    next_meta["i18n_source"] = next_sources
    return next_meta


@dataclass(frozen=True, slots=True)
class GlossaryMatch:
    zh_name: str
    source: I18nSource


class GlossaryMatcher:
    """Authoritative INN + salt-rule matcher backed by inn_zh_map.csv."""

    def __init__(self, glossary_path: Path = _DEFAULT_GLOSSARY_PATH) -> None:
        self._exact: dict[str, GlossaryMatch] = {}
        if glossary_path.exists():
            self._load(glossary_path)

    def _load(self, path: Path) -> None:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for row in reader:
                zh = (row.get("zh_name") or "").strip()
                if not zh:
                    continue
                src_raw = (row.get("source") or "").strip().upper()
                nmpa_verified = (row.get("nmpa_verified") or "").strip().lower() == "true"
                src = (
                    I18nSource.OFFICIAL_INN
                    if nmpa_verified or "NMPA" in src_raw or src_raw == "OFFICIAL_INN"
                    else I18nSource.CURATED_INN
                )
                match = GlossaryMatch(zh_name=zh, source=src)
                for key_col in ("en_name", "base_inn"):
                    raw_key = (row.get(key_col) or "").strip().lower()
                    if raw_key and raw_key not in self._exact:
                        self._exact[raw_key] = match

    @property
    def size(self) -> int:
        return len(self._exact)

    def match(self, en_name: str | None, inn_name: str | None = None) -> GlossaryMatch | None:
        """Match an English drug/INN name against exact entries and salt composition rules."""
        for candidate in (en_name, inn_name):
            if not candidate:
                continue
            cleaned = candidate.strip()
            if not cleaned or is_rd_code(cleaned):
                continue
            lowered = cleaned.lower()
            if lowered in self._exact:
                return self._exact[lowered]

            # Try prefix rules (e.g., liposomal doxorubicin -> 脂质体多柔比星)
            for prefix, zh_prefix in _SALT_PREFIXES:
                if lowered.startswith(prefix):
                    base = lowered[len(prefix) :].strip()
                    if base in self._exact:
                        base_match = self._exact[base]
                        return GlossaryMatch(
                            zh_name=f"{zh_prefix}{base_match.zh_name}",
                            source=base_match.source,
                        )

            # Try suffix salt rules (e.g., osimertinib mesylate -> 甲磺酸奥希替尼)
            for suffix, zh_salt in _SALT_SUFFIXES:
                if lowered.endswith(suffix):
                    base = lowered[: -len(suffix)].strip()
                    if base in self._exact:
                        base_match = self._exact[base]
                        prefix_form = _PREFIX_STYLE_SALTS.get(zh_salt)
                        if prefix_form:
                            zh_full = f"{prefix_form}{base_match.zh_name}"
                        else:
                            zh_full = f"{base_match.zh_name}{zh_salt}"
                        return GlossaryMatch(zh_name=zh_full, source=base_match.source)
        return None

    def extract_terms(self, text: str, limit: int = 12) -> dict[str, str]:
        """Find glossary drug names appearing in text for prompt injection."""
        if not text:
            return {}
        lowered = text.lower()
        found: dict[str, str] = {}
        for key, match in self._exact.items():
            if len(key) < 4:
                continue
            if key in lowered:
                found[key] = match.zh_name
                if len(found) >= limit:
                    break
        return found


def validate_translation_output(
    raw_content: str,
    target_locale: Locale,
) -> str | None:
    """Layer 3 guardrail: parse JSON payload and verify target language script ratio."""
    text = raw_content.strip()
    if not text:
        return None
    if text.startswith("```"):
        lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
        text = "\n".join(lines).strip()

    translated: str | None = None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            val = parsed.get("translated") or parsed.get("text") or parsed.get("translation")
            if isinstance(val, str):
                translated = val.strip()
    except ValueError:
        return None

    if not translated or len(translated) < 2:
        return None

    cjk_count = len(_CJK_RE.findall(translated))
    latin_count = len(_LATIN_RE.findall(translated))
    total_alpha = max(cjk_count + latin_count, 1)

    if target_locale == "zh":
        if cjk_count == 0 or (cjk_count / total_alpha) < 0.12:
            return None
    else:
        if latin_count == 0 or (cjk_count / total_alpha) > 0.15:
            return None
    return translated


class MiniMaxTranslator:
    """Async OpenAI-compatible MiniMax translator with 3-layer anti-hallucination guardrails."""

    def __init__(
        self,
        *,
        settings_override: TranslationSettings | None = None,
        glossary: GlossaryMatcher | None = None,
    ) -> None:
        self._cfg = settings_override or translation_settings
        self._glossary = glossary or GlossaryMatcher()

    async def translate_text(
        self,
        client: httpx.AsyncClient,
        *,
        text: str,
        source_locale: Locale,
        target_locale: Locale,
        domain_hint: str = "oncology R&D",
        extra_glossary: dict[str, str] | None = None,
        target_symbols: list[str] | None = None,
    ) -> str | None:
        """Translate a single string with glossary injection and structured validation."""
        cleaned = text.strip()
        if not cleaned or source_locale == target_locale:
            return None
        if not self._cfg.is_ready:
            return None

        # Layer 1: Dynamic glossary injection
        merged_glossary = self._glossary.extract_terms(cleaned)
        if extra_glossary:
            merged_glossary.update(extra_glossary)

        glossary_block = (
            json.dumps(merged_glossary, ensure_ascii=False)
            if merged_glossary
            else "{}"
        )
        symbols_block = ", ".join(target_symbols[:10]) if target_symbols else "None"

        # Layer 2: Hard anti-hallucination prompt constraint
        target_lang_name = "Simplified Chinese" if target_locale == "zh" else "English"
        system_prompt = (
            "You are a precise pharmaceutical & oncology R&D translator.\n"
            f"Translate the input into {target_lang_name} ({domain_hint}).\n"
            "STRICT RULES:\n"
            "1. Use the provided glossary mappings verbatim.\n"
            "2. NEVER transliterate or invent Chinese names for unmapped English drug names, "
            "R&D codes (e.g. AZD9291, SHR-1210, DS-8201), or HGNC target symbols "
            "(e.g. EGFR, HER2); keep them in their original English/alphanumeric form.\n"
            '3. Output ONLY a valid JSON object: {"translated": "<result>"}. No extra text.'
        )
        user_prompt = (
            f"Glossary: {glossary_block}\n"
            f"Protected target symbols: {symbols_block}\n"
            f"Input:\n{cleaned[:3000]}"
        )

        endpoint_url = f"{self._cfg.translation_base_url.rstrip('/')}/chat/completions"
        payload = {
            "model": self._cfg.translation_model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self._cfg.translation_api_key}",
            "Content-Type": "application/json",
        }
        timeout = httpx.Timeout(self._cfg.translation_timeout_seconds, connect=10.0)
        try:
            response = await client.post(
                endpoint_url,
                json=payload,
                headers=headers,
                timeout=timeout,
            )
            if response.status_code >= 400:
                logger.warning(
                    "Translation API returned HTTP %s: %s",
                    response.status_code,
                    response.text[:200],
                )
                return None
            data = response.json()
            choices = data.get("choices") or []
            if not choices:
                return None
            content = (choices[0].get("message") or {}).get("content")
            if not isinstance(content, str):
                return None
            # Layer 3: Structured JSON + script ratio validation
            return validate_translation_output(content, target_locale)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Translation request failed: %s", exc)
            return None


@dataclass(frozen=True, slots=True)
class TranslationJob:
    entity_type: str  # "rd_event" | "evidence_doc" | "clinical_trial" | "regulatory_approval"
    entity_id: int
    target_locale: Locale


class LazyTranslationQueue:
    """Deduplicated background queue for lazy online translation + DB write-back."""

    def __init__(self, maxsize: int = 512) -> None:
        self._maxsize = maxsize
        self._queue: asyncio.Queue[TranslationJob] | None = None
        self._inflight: set[TranslationJob] = set()
        self._workers: list[asyncio.Task[None]] = []
        self._session_factory: async_sessionmaker[AsyncSession] | None = None
        self._http_client: httpx.AsyncClient | None = None

    def start(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        http_client: httpx.AsyncClient,
        concurrency: int | None = None,
    ) -> None:
        if self._workers:
            return
        self._queue = asyncio.Queue(maxsize=self._maxsize)
        self._session_factory = session_factory
        self._http_client = http_client
        worker_count = max(1, min(concurrency or translation_settings.translation_concurrency, 8))
        self._workers = [
            asyncio.create_task(self._worker_loop(), name=f"lazy-i18n-{idx}")
            for idx in range(worker_count)
        ]

    async def stop(self) -> None:
        for task in self._workers:
            task.cancel()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        self._inflight.clear()
        self._queue = None

    def enqueue(
        self,
        entity_type: str,
        entity_id: int,
        target_locale: Locale,
    ) -> bool:
        """Schedule a non-blocking lazy translation job if translation is enabled."""
        if not translation_settings.is_ready or self._queue is None:
            return False
        job = TranslationJob(
            entity_type=entity_type,
            entity_id=entity_id,
            target_locale=target_locale,
        )
        if job in self._inflight:
            return False
        try:
            self._queue.put_nowait(job)
            self._inflight.add(job)
            return True
        except asyncio.QueueFull:
            return False

    async def _worker_loop(self) -> None:
        assert self._queue is not None
        translator = MiniMaxTranslator()
        while True:
            job = await self._queue.get()
            try:
                if self._session_factory is not None and self._http_client is not None:
                    async with self._session_factory() as session:
                        await process_translation_job(
                            session,
                            self._http_client,
                            translator,
                            job,
                        )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("Lazy translation job %s failed: %s", job, exc)
            finally:
                self._inflight.discard(job)
                self._queue.task_done()


async def process_translation_job(
    session: AsyncSession,
    client: httpx.AsyncClient,
    translator: MiniMaxTranslator,
    job: TranslationJob,
) -> bool:
    """Translate missing localized field(s) for one record, respecting protection rules."""
    if job.entity_type == "rd_event":
        ev = await session.get(RdEvent, job.entity_id)
        if ev is None:
            return False
        changed = False
        if job.target_locale == "en" and not (ev.en_title or "").strip():
            if can_overwrite_field(ev.extra_meta, "en_title", I18nSource.MINIMAX):
                src_text = ev.zh_title or ev.title
                if not has_cjk(src_text):
                    ev.en_title = src_text
                    ev.extra_meta = with_i18n_source(
                        ev.extra_meta, "en_title", I18nSource.SAME_LANG
                    )
                    changed = True
                else:
                    translated = await translator.translate_text(
                        client,
                        text=src_text,
                        source_locale="zh",
                        target_locale="en",
                        domain_hint="oncology R&D event headline",
                    )
                    if translated:
                        ev.en_title = translated
                        ev.extra_meta = with_i18n_source(
                            ev.extra_meta, "en_title", I18nSource.MINIMAX
                        )
                        changed = True
        elif job.target_locale == "zh" and not (ev.zh_title or "").strip():
            if can_overwrite_field(ev.extra_meta, "zh_title", I18nSource.MINIMAX):
                translated = await translator.translate_text(
                    client,
                    text=ev.en_title or ev.title,
                    source_locale="en",
                    target_locale="zh",
                    domain_hint="oncology R&D event headline",
                )
                if translated:
                    ev.zh_title = translated
                    ev.extra_meta = with_i18n_source(
                        ev.extra_meta, "zh_title", I18nSource.MINIMAX
                    )
                    changed = True
        if changed:
            await session.commit()
        return changed

    if job.entity_type == "evidence_doc":
        doc = await session.get(EvidenceDoc, job.entity_id)
        if doc is None:
            return False
        changed = False
        if job.target_locale == "en" and not (doc.en_title or "").strip():
            if can_overwrite_field(doc.extra_meta, "en_title", I18nSource.MINIMAX):
                src_text = doc.title
                if not has_cjk(src_text):
                    doc.en_title = src_text
                    doc.extra_meta = with_i18n_source(
                        doc.extra_meta, "en_title", I18nSource.SAME_LANG
                    )
                    changed = True
                else:
                    translated = await translator.translate_text(
                        client,
                        text=src_text,
                        source_locale="zh",
                        target_locale="en",
                        domain_hint="biomedical literature title",
                    )
                    if translated:
                        doc.en_title = translated
                        doc.extra_meta = with_i18n_source(
                            doc.extra_meta, "en_title", I18nSource.MINIMAX
                        )
                        changed = True
        elif job.target_locale == "zh" and not (doc.zh_title or "").strip():
            if can_overwrite_field(doc.extra_meta, "zh_title", I18nSource.MINIMAX):
                translated = await translator.translate_text(
                    client,
                    text=doc.en_title or doc.title,
                    source_locale="en",
                    target_locale="zh",
                    domain_hint="biomedical literature title",
                )
                if translated:
                    doc.zh_title = translated
                    doc.extra_meta = with_i18n_source(
                        doc.extra_meta, "zh_title", I18nSource.MINIMAX
                    )
                    changed = True
        if changed:
            await session.commit()
        return changed

    if job.entity_type == "clinical_trial":
        trial = await session.get(ClinicalTrial, job.entity_id)
        if trial is None or job.target_locale != "zh":
            return False
        if (trial.zh_brief_title or "").strip():
            return False
        if not can_overwrite_field(trial.extra_meta, "zh_brief_title", I18nSource.MINIMAX):
            return False
        translated = await translator.translate_text(
            client,
            text=trial.brief_title,
            source_locale="en",
            target_locale="zh",
            domain_hint="clinical trial brief title",
        )
        if not translated:
            return False
        trial.zh_brief_title = translated
        trial.extra_meta = with_i18n_source(
            trial.extra_meta, "zh_brief_title", I18nSource.MINIMAX
        )
        await session.commit()
        return True

    if job.entity_type == "regulatory_approval":
        app = await session.get(RegulatoryApproval, job.entity_id)
        if app is None or job.target_locale != "zh" or not app.indication_summary:
            return False
        if (app.zh_indication_summary or "").strip():
            return False
        if not can_overwrite_field(app.extra_meta, "zh_indication_summary", I18nSource.MINIMAX):
            return False
        translated = await translator.translate_text(
            client,
            text=app.indication_summary,
            source_locale="en",
            target_locale="zh",
            domain_hint="regulatory approval indication summary",
        )
        if not translated:
            return False
        app.zh_indication_summary = translated
        app.extra_meta = with_i18n_source(
            app.extra_meta, "zh_indication_summary", I18nSource.MINIMAX
        )
        await session.commit()
        return True

    if job.entity_type == "organization":
        org = await session.get(Organization, job.entity_id)
        if org is None or job.target_locale != "zh" or (org.zh_name or "").strip():
            return False
        if not can_overwrite_field(org.extra_meta, "zh_name", I18nSource.MINIMAX):
            return False
        translated = await translator.translate_text(
            client,
            text=org.name,
            source_locale="en",
            target_locale="zh",
            domain_hint="pharmaceutical organization name",
        )
        if not translated:
            return False
        org.zh_name = translated
        org.extra_meta = with_i18n_source(org.extra_meta, "zh_name", I18nSource.MINIMAX)
        await session.commit()
        return True

    return False


async def translate_new_records_if_enabled(
    session: AsyncSession,
    client: httpx.AsyncClient | None,
    *,
    doc_id: int | None = None,
    event_id: int | None = None,
) -> None:
    """Translate newly ingested doc/event in both directions when MiniMax is enabled."""
    if not translation_settings.is_ready or client is None:
        return
    translator = MiniMaxTranslator()
    if doc_id is not None:
        doc = await session.get(EvidenceDoc, doc_id)
        if doc is not None:
            target: Locale = "en" if has_cjk(doc.title) else "zh"
            await process_translation_job(
                session,
                client,
                translator,
                TranslationJob("evidence_doc", doc_id, target),
            )
    if event_id is not None:
        ev = await session.get(RdEvent, event_id)
        if ev is not None:
            target_ev: Locale = "en" if has_cjk(ev.title) else "zh"
            await process_translation_job(
                session,
                client,
                translator,
                TranslationJob("rd_event", event_id, target_ev),
            )


async def match_and_fill_drug_zh_names(
    session: AsyncSession,
    matcher: GlossaryMatcher | None = None,
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    """Idempotently fill drug.zh_name from inn_zh_map.csv + salt rules."""
    gm = matcher or GlossaryMatcher()
    drugs = list((await session.execute(select(Drug))).scalars())
    stats = {"total": len(drugs), "updated": 0, "skipped_protected": 0, "unmatched": 0}
    for drug in drugs:
        matched = gm.match(drug.canonical_name, drug.inn_name)
        if matched is None:
            stats["unmatched"] += 1
            continue
        if not can_overwrite_field(drug.extra_meta, "zh_name", matched.source):
            stats["skipped_protected"] += 1
            continue
        if drug.zh_name == matched.zh_name and (
            get_field_i18n_source(drug.extra_meta, "zh_name") == matched.source.value
        ):
            continue
        if not dry_run:
            drug.zh_name = matched.zh_name
            drug.extra_meta = with_i18n_source(drug.extra_meta, "zh_name", matched.source)
        stats["updated"] += 1
    if not dry_run and stats["updated"] > 0:
        await session.commit()
    return stats


lazy_translation_queue = LazyTranslationQueue()
