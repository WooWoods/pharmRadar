import asyncio
import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html import unescape

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.drugs.constants import EntityType, ReviewStatus
from src.drugs.models import EntityAlias, Organization
from src.intelligence import extractor as llm_extractor
from src.intelligence.ai_pharma import classify_ai_pharma_signal
from src.intelligence.config import IntelligenceSettings, intelligence_settings
from src.intelligence.constants import DocType, EventSeverity, EventType, EvidenceTier
from src.intelligence.models import DocEntityLink, EvidenceDoc, RdEvent
from src.intelligence.translator import translate_new_records_if_enabled
from src.models import utc_now
from src.trials.models import ClinicalResult, ClinicalTrial

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_NCT_RE = re.compile(r"\b(NCT\d{8})\b", re.IGNORECASE)

_RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
_RSS1_NS = "http://purl.org/rss/1.0/"
_DC_NS = "http://purl.org/dc/elements/1.1/"
_PRISM_NS = "http://purl.org/rss/1.0/modules/prism/"

_RSS_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})
_RSS_ACCEPT_HEADER = (
    "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8"
)

ONCOLOGY_KEYWORDS: tuple[str, ...] = (
    "cancer",
    "tumor",
    "tumour",
    "carcinoma",
    "leukemia",
    "lymphoma",
    "myeloma",
    "melanoma",
    "sarcoma",
    "oncology",
    "bispecific",
    "antibody-drug conjugate",
    "protac",
    "radioligand",
    "mrna",
    "kras",
    "claudin",
    "trop2",
    "btk",
    "bcl-2",
    "vegf",
    "肿瘤",
    "抗癌",
    "癌症",
    "肺癌",
    "乳腺癌",
    "胃癌",
    "肝癌",
    "结直肠癌",
    "前列腺癌",
    "卵巢癌",
    "胰腺癌",
    "实体瘤",
    "血液瘤",
    "白血病",
    "淋巴瘤",
    "骨髓瘤",
    "adc",
    "双抗",
    "双特异性抗体",
    "偶联药物",
    "细胞治疗",
    "肿瘤疫苗",
    "car-t",
    "pd-1",
    "pd-l1",
    "egfr",
    "her2",
)


@dataclass(slots=True)
class ImportArticleResult:
    """Result of importing one manual or RSS article."""

    created: bool
    doc_id: int
    event_created: bool
    matched_drugs: int = 0
    endpoints_inserted: int = 0


@dataclass(slots=True)
class RssSyncResult:
    """Summary of synchronizing one RSS/Atom XML feed."""

    items_parsed: int = 0
    matched_oncology: int = 0
    created: int = 0
    skipped: int = 0


def _strip_html(raw: str) -> str:
    return re.sub(r"\s+", " ", unescape(_HTML_TAG_RE.sub(" ", raw))).strip()


def _article_external_id(title: str, content: str, url: str | None) -> str:
    if url and url.strip():
        return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()[:40]
    raw = f"{title.strip()}\n{content.strip()[:500]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def _parse_rss_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    cleaned = raw.strip()
    try:
        dt = parsedate_to_datetime(cleaned)
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except ValueError:
        return None


def _elem_text(parent: ET.Element, *tags: str) -> str:
    """Return flattened text from the first matching child tag (supports nested markup)."""
    for tag in tags:
        node = parent.find(tag)
        if node is not None:
            raw = "".join(node.itertext()).strip()
            if raw:
                return raw
    return ""


def _extract_doi(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.lower().startswith("doi:"):
        return cleaned[4:].strip()
    return cleaned


def parse_feed_xml(xml_text: str) -> list[dict[str, str]]:
    """Parse RSS 2.0, Atom, or RDF 1.0 XML text into normalized item dicts."""
    root = ET.fromstring(xml_text.lstrip("\ufeff").strip())
    items: list[dict[str, str]] = []

    # RSS 2.0: <rss><channel><item>...</item></channel></rss>
    for item_el in root.findall("./channel/item"):
        title = _strip_html(_elem_text(item_el, "title"))
        link = _elem_text(item_el, "link")
        desc = _strip_html(
            _elem_text(item_el, "description", f"{{{_DC_NS}}}description")
        )
        pub_date = _elem_text(
            item_el,
            "pubDate",
            f"{{{_DC_NS}}}date",
            f"{{{_PRISM_NS}}}publicationDate",
        )
        authors = "; ".join(
            _strip_html("".join(el.itertext()))
            for el in item_el.findall(f"{{{_DC_NS}}}creator")
            if "".join(el.itertext()).strip()
        )
        doi = _extract_doi(
            _elem_text(item_el, f"{{{_DC_NS}}}identifier", f"{{{_PRISM_NS}}}doi")
        )
        if title:
            items.append(
                {
                    "title": title,
                    "url": link,
                    "content": desc or title,
                    "published": pub_date,
                    "authors": authors,
                    "doi": doi,
                }
            )

    if items:
        return items

    # RDF 1.0 (bioRxiv / medRxiv / Nature): <rdf:RDF><item>...</item></rdf:RDF>
    rdf_items = root.findall(f"{{{_RSS1_NS}}}item") or root.findall("item")
    if rdf_items or root.tag == f"{{{_RDF_NS}}}RDF":
        for item_el in rdf_items:
            title = _strip_html(
                _elem_text(item_el, f"{{{_RSS1_NS}}}title", f"{{{_DC_NS}}}title", "title")
            )
            link = (
                _elem_text(item_el, f"{{{_RSS1_NS}}}link", "link")
                or item_el.attrib.get(f"{{{_RDF_NS}}}about", "")
            ).strip()
            desc = _strip_html(
                _elem_text(
                    item_el,
                    f"{{{_RSS1_NS}}}description",
                    f"{{{_DC_NS}}}description",
                    "description",
                )
            )
            pub_date = _elem_text(
                item_el,
                f"{{{_PRISM_NS}}}publicationDate",
                f"{{{_PRISM_NS}}}coverDate",
                f"{{{_DC_NS}}}date",
                "pubDate",
            )
            authors = "; ".join(
                _strip_html("".join(el.itertext()))
                for el in (
                    item_el.findall(f"{{{_DC_NS}}}creator") or item_el.findall("creator")
                )
                if "".join(el.itertext()).strip()
            )
            doi = _extract_doi(
                _elem_text(
                    item_el,
                    f"{{{_PRISM_NS}}}doi",
                    f"{{{_DC_NS}}}identifier",
                    "identifier",
                )
            )
            if title:
                items.append(
                    {
                        "title": title,
                        "url": link,
                        "content": desc or title,
                        "published": pub_date,
                        "authors": authors,
                        "doi": doi,
                    }
                )
        return items

    # Atom: <feed xmlns="http://www.w3.org/2005/Atom"><entry>...</entry></feed>
    ns_uri = root.tag.split("}")[0].lstrip("{") if "}" in root.tag else ""
    prefix = f"{{{ns_uri}}}" if ns_uri else ""
    for entry_el in root.findall(f"{prefix}entry"):
        title = _strip_html(_elem_text(entry_el, f"{prefix}title"))
        link = ""
        link_el = entry_el.find(f"{prefix}link")
        if link_el is not None:
            link = (link_el.attrib.get("href") or link_el.text or "").strip()
        body = _strip_html(
            _elem_text(entry_el, f"{prefix}summary", f"{prefix}content")
        )
        pub_date = _elem_text(entry_el, f"{prefix}published", f"{prefix}updated")
        authors = "; ".join(
            _strip_html("".join(name_el.itertext()))
            for auth_el in entry_el.findall(f"{prefix}author")
            for name_el in [auth_el.find(f"{prefix}name")]
            if name_el is not None and "".join(name_el.itertext()).strip()
        )
        if title:
            items.append(
                {
                    "title": title,
                    "url": link,
                    "content": body or title,
                    "published": pub_date,
                    "authors": authors,
                    "doi": "",
                }
            )

    return items


async def import_manual_article(
    session: AsyncSession,
    *,
    title: str,
    source_name: str,
    content: str,
    url: str | None = None,
    evidence_tier: EvidenceTier = EvidenceTier.L4,
    published_at: datetime | None = None,
    use_llm: bool = False,
    client: httpx.AsyncClient | None = None,
    llm_settings: IntelligenceSettings | None = None,
    organization_id: int | None = None,
) -> ImportArticleResult:
    """Import one manually pasted article or feed item with entity linking and optional LLM."""
    ext_id = _article_external_id(title, content, url)
    existing = (
        await session.execute(
            select(EvidenceDoc).where(
                EvidenceDoc.doc_type == DocType.WECHAT_NEWS,
                EvidenceDoc.external_id == ext_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return ImportArticleResult(created=False, doc_id=existing.id, event_created=False)

    clean_title = title.strip()
    clean_body = content.strip()
    zh_title = clean_title
    zh_summary = clean_body[:240]
    severity = EventSeverity.P2
    endpoints_to_add: list[llm_extractor.ExtractedEndpoint] = []

    is_ai_org = False
    if organization_id is not None:
        org_type = (
            await session.execute(
                select(Organization.org_type).where(Organization.id == organization_id)
            )
        ).scalar_one_or_none()
        is_ai_org = org_type == "AI_BIOTECH"

    is_ai_pharma, ai_tags, suggested_event_type = classify_ai_pharma_signal(
        clean_title,
        clean_body,
        is_ai_org=is_ai_org,
    )
    event_type = suggested_event_type or EventType.DISCOVERY

    cfg = llm_settings or intelligence_settings
    if use_llm and client is not None and cfg.is_configured:
        analysis = await llm_extractor.analyze_text_with_llm(
            client,
            title=clean_title,
            text=clean_body,
            settings_override=cfg,
        )
        zh_title = analysis.zh_title
        zh_summary = analysis.zh_summary
        severity = analysis.severity
        endpoints_to_add = analysis.endpoints
        if analysis.is_ai_pharma:
            is_ai_pharma = True
        for tag in analysis.ai_tags:
            if tag not in ai_tags:
                ai_tags.append(tag)
        if is_ai_pharma and "ai_pharma" not in ai_tags:
            ai_tags.insert(0, "ai_pharma")
        if analysis.event_type is not None:
            event_type = analysis.event_type
    elif is_ai_pharma and suggested_event_type == EventType.BD_DEAL:
        severity = EventSeverity.P1

    ai_meta: dict[str, object] | None = (
        {"is_ai_pharma": True, "ai_tags": ai_tags} if is_ai_pharma else None
    )

    pub_dt = published_at or utc_now()
    doc = EvidenceDoc(
        doc_type=DocType.WECHAT_NEWS,
        source_name=source_name.strip()[:128] or "人工导入",
        external_id=ext_id,
        title=clean_title,
        zh_title=zh_title,
        abstract=clean_body[:4000],
        zh_summary=zh_summary,
        published_at=pub_dt,
        url=url.strip()[:512] if url and url.strip() else None,
        evidence_tier=evidence_tier,
        is_preprint=False,
        extra_meta=ai_meta,
    )
    session.add(doc)
    await session.flush()

    if organization_id is not None:
        session.add(
            DocEntityLink(
                doc_type=DocType.WECHAT_NEWS,
                doc_id=doc.id,
                entity_type=EntityType.ORGANIZATION,
                entity_id=organization_id,
                relation_role="PUBLISHER",
                extracted_by="PHARMA_WATCHLIST",
            )
        )

    # Auto-link mentioned drugs via entity_alias
    haystack = f"{clean_title}\n{clean_body}".lower()
    alias_rows = (
        await session.execute(
            select(EntityAlias.alias, EntityAlias.entity_id).where(
                EntityAlias.entity_type == EntityType.DRUG
            )
        )
    ).all()
    linked_drug_ids: list[int] = []
    seen_drugs: set[int] = set()
    for alias_text, did in alias_rows:
        if len(alias_text) < 4 or did in seen_drugs:
            continue
        if alias_text.lower() in haystack:
            seen_drugs.add(did)
            linked_drug_ids.append(did)
            session.add(
                DocEntityLink(
                    doc_type=DocType.WECHAT_NEWS,
                    doc_id=doc.id,
                    entity_type=EntityType.DRUG,
                    entity_id=did,
                    relation_role="MENTIONED",
                    extracted_by="IMPORTER_TEXT_MATCH",
                )
            )
            if len(linked_drug_ids) >= 10:
                break

    # Link first mentioned NCT trial if present in DB
    linked_trial_id: int | None = None
    nct_match = _NCT_RE.search(f"{clean_title} {clean_body}")
    if nct_match:
        trial = (
            await session.execute(
                select(ClinicalTrial).where(ClinicalTrial.nct_id == nct_match.group(1).upper())
            )
        ).scalar_one_or_none()
        if trial is not None:
            linked_trial_id = trial.id
            session.add(
                DocEntityLink(
                    doc_type=DocType.WECHAT_NEWS,
                    doc_id=doc.id,
                    entity_type="CLINICAL_TRIAL",
                    entity_id=trial.id,
                    relation_role="MENTIONED",
                    extracted_by="IMPORTER_NCT_MATCH",
                )
            )

    endpoints_inserted = 0
    if linked_trial_id is not None and endpoints_to_add:
        for ep in endpoints_to_add:
            session.add(
                ClinicalResult(
                    clinical_trial_id=linked_trial_id,
                    endpoint_type=ep.endpoint_type,
                    endpoint_title=ep.endpoint_title,
                    arm_group=ep.arm_group,
                    population_desc=ep.population_desc,
                    metric_value=ep.metric_value,
                    unit=ep.unit,
                    hazard_ratio=ep.hazard_ratio,
                    p_value=ep.p_value,
                    evidence_doc_id=doc.id,
                    raw_excerpt=zh_summary,
                )
            )
            endpoints_inserted += 1

    fp = hashlib.sha256(f"MANUAL|{ext_id}".encode()).hexdigest()
    existing_fp = (
        await session.execute(select(RdEvent.id).where(RdEvent.fingerprint == fp))
    ).scalar_one_or_none()
    event_created = False
    new_event: RdEvent | None = None
    if existing_fp is None:
        new_event = RdEvent(
            event_type=event_type,
            severity=severity,
            title=clean_title,
            zh_title=zh_title,
            zh_summary=zh_summary,
            event_date=pub_dt.date(),
            drug_id=linked_drug_ids[0] if linked_drug_ids else None,
            clinical_trial_id=linked_trial_id,
            evidence_doc_id=doc.id,
            evidence_tier=evidence_tier,
            source_url=doc.url,
            fingerprint=fp,
            review_status=ReviewStatus.AUTO,
            extra_meta=dict(ai_meta) if ai_meta is not None else None,
        )
        session.add(new_event)
        event_created = True

    await session.commit()
    await translate_new_records_if_enabled(
        session,
        client,
        doc_id=doc.id,
        event_id=new_event.id if new_event is not None else None,
    )
    return ImportArticleResult(
        created=True,
        doc_id=doc.id,
        event_created=event_created,
        matched_drugs=len(linked_drug_ids),
        endpoints_inserted=endpoints_inserted,
    )


async def _fetch_rss_with_retry(
    client: httpx.AsyncClient,
    feed_url: str,
    *,
    max_retries: int = 2,
    backoff_base: float = 0.5,
) -> httpx.Response:
    """GET an RSS/Atom feed with Accept header and bounded retry on 429/502-504/transport."""
    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        retry_after: float | None = None
        try:
            resp = await client.get(
                feed_url,
                headers={"Accept": _RSS_ACCEPT_HEADER},
                follow_redirects=True,
                timeout=30.0,
            )
            if resp.status_code in _RSS_RETRYABLE_STATUS_CODES:
                raw_retry = resp.headers.get("Retry-After")
                if raw_retry:
                    try:
                        retry_after = min(max(float(raw_retry), 0.0), 5.0)
                    except ValueError:
                        retry_after = None
                raise httpx.HTTPStatusError(
                    f"retryable status {resp.status_code}",
                    request=resp.request,
                    response=resp,
                )
            resp.raise_for_status()
            return resp
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in _RSS_RETRYABLE_STATUS_CODES:
                raise
            last_error = exc
        except httpx.TransportError as exc:
            last_error = exc

        if attempt < max_retries:
            delay = (
                retry_after
                if retry_after is not None
                else backoff_base * (2**attempt)
            )
            if delay > 0:
                await asyncio.sleep(delay)

    assert last_error is not None
    raise last_error


async def sync_rss_feed(
    session: AsyncSession,
    client: httpx.AsyncClient,
    *,
    feed_url: str,
    source_name: str,
    evidence_tier: EvidenceTier = EvidenceTier.L4,
    oncology_only: bool = True,
    use_llm: bool = False,
    organization_id: int | None = None,
    max_retries: int = 2,
    backoff_base: float = 0.5,
) -> RssSyncResult:
    """Fetch an RSS/Atom XML feed and import oncology-relevant items idempotently."""
    resp = await _fetch_rss_with_retry(
        client,
        feed_url,
        max_retries=max_retries,
        backoff_base=backoff_base,
    )
    entries = parse_feed_xml(resp.text)

    alias_terms: list[str] = []
    if oncology_only:
        alias_terms = [
            a.lower()
            for a in (
                await session.execute(
                    select(EntityAlias.alias).where(EntityAlias.entity_type == EntityType.DRUG)
                )
            ).scalars()
            if len(a) >= 5
        ][:500]

    result = RssSyncResult(items_parsed=len(entries))
    for entry in entries:
        text_lower = f"{entry['title']}\n{entry['content']}".lower()
        if oncology_only:
            is_ai_pharma, _, _ = classify_ai_pharma_signal(entry["title"], entry["content"])
            hit = (
                is_ai_pharma
                or any(kw in text_lower for kw in ONCOLOGY_KEYWORDS)
                or any(term in text_lower for term in alias_terms)
            )
            if not hit:
                continue

        result.matched_oncology += 1
        imported = await import_manual_article(
            session,
            title=entry["title"],
            source_name=source_name,
            content=entry["content"],
            url=entry["url"] or None,
            evidence_tier=evidence_tier,
            published_at=_parse_rss_datetime(entry.get("published")),
            use_llm=use_llm,
            client=client,
            organization_id=organization_id,
        )
        if imported.created:
            result.created += 1
        else:
            result.skipped += 1

    return result
