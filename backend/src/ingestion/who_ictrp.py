import asyncio
import csv
import io
import logging
import re
import xml.etree.ElementTree as ET
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.ingestion import service as ingestion_service
from src.ingestion.constants import SyncStatus
from src.ingestion.models import DataSource, SyncRun
from src.models import utc_now
from src.trials import service as trial_service

logger = logging.getLogger(__name__)

SOURCE_CODE = "who_ictrp"
ADV_SEARCH_URL = "https://trialsearch.who.int/AdvSearch.aspx"
TRIAL_DETAIL_URL = "https://trialsearch.who.int/Trial2.aspx?TrialID={trial_id}"
DEFAULT_CONDITION_QUERY = (
    "cancer OR carcinoma OR tumor OR lymphoma OR leukemia "
    "OR myeloma OR melanoma OR sarcoma OR glioma OR neoplasm"
)
DEFAULT_CHUNK_DAYS = 7
DEFAULT_DELAY_SECONDS = 3.0
DEFAULT_FRESH_LOOKBACK_DAYS = 7
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_BACKOFF_SECONDS = 3.0
STEP_HTTP_TIMEOUT = httpx.Timeout(connect=20.0, read=45.0, write=20.0, pool=20.0)
DEFAULT_HTTP_TIMEOUT = httpx.Timeout(connect=20.0, read=90.0, write=20.0, pool=20.0)

BLOCKED_STATUS_CODES = frozenset({403, 429, 503})
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
ProgressCallback = Callable[[str], None]

_ROMAN_TO_PHASE: dict[str, str] = {
    "I": "PHASE1",
    "II": "PHASE2",
    "III": "PHASE3",
    "IV": "PHASE4",
    "1": "PHASE1",
    "2": "PHASE2",
    "3": "PHASE3",
    "4": "PHASE4",
}

_STATUS_MAP: dict[str, str] = {
    "recruiting": "RECRUITING",
    "not recruiting": "NOT_YET_RECRUITING",
    "not yet recruiting": "NOT_YET_RECRUITING",
    "pending": "NOT_YET_RECRUITING",
    "active, not recruiting": "ACTIVE_NOT_RECRUITING",
    "active not recruiting": "ACTIVE_NOT_RECRUITING",
    "ongoing": "ACTIVE_NOT_RECRUITING",
    "completed": "COMPLETED",
    "terminated": "TERMINATED",
    "withdrawn": "WITHDRAWN",
    "suspended": "SUSPENDED",
}


@dataclass(slots=True)
class WhoIctrpSummary:
    """Outcome summary for one WHO ICTRP ingestion run."""

    status: SyncStatus
    run_id: int
    mode: str
    window_from: date | None
    window_to: date | None
    chunks: int = 0
    fetched: int = 0
    filtered_out: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    events: int = 0
    error: str | None = None


def parse_ictrp_date(value: str | None) -> date | None:
    """Parse WHO ICTRP date variants (YYYYMMDD, DD/MM/YYYY, YYYY-MM-DD, DD Month YYYY)."""
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    for fmt in ("%Y%m%d", "%d/%m/%Y", "%Y-%m-%d", "%Y/%m/%d", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        try:
            return datetime.strptime(text[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def normalize_phase(raw: str | None) -> str | None:
    """Normalize WHO ICTRP phase descriptions to PHASE_RANK-compatible tokens."""
    if not raw:
        return None
    text = " ".join(raw.strip().split())
    low = text.lower()
    if low in {"", "n/a", "na", "not applicable", "retrospective study", "0", "none"}:
        return None

    # EU CTIS format: "Human pharmacology (Phase I): No Therapeutic exploratory (Phase II): Yes ..."
    ctis_matches = re.findall(
        r"\(phase\s*(iv|iii|ii|i|1|2|3|4)\)\s*:\s*yes",
        low,
    )
    if ctis_matches:
        phases: list[str] = []
        for token in ctis_matches:
            mapped = _ROMAN_TO_PHASE.get(token.upper())
            if mapped and mapped not in phases:
                phases.append(mapped)
        return "/".join(phases) if phases else None

    if "early phase 1" in low or "phase 0" in low:
        return "EARLY_PHASE1"

    tokens = re.findall(r"\b(?:phase\s*)?(iv|iii|ii|i|[1-4])\b", low)
    if tokens:
        mapped_tokens: list[str] = []
        for token in tokens:
            mapped = _ROMAN_TO_PHASE.get(token.upper())
            if mapped and mapped not in mapped_tokens:
                mapped_tokens.append(mapped)
        if mapped_tokens:
            return "/".join(mapped_tokens)

    return text[:64]


def normalize_status(raw: str | None) -> str | None:
    """Normalize WHO ICTRP recruitment status strings."""
    if not raw:
        return None
    text = " ".join(raw.strip().split())
    if not text:
        return None
    low = text.lower()
    if low in _STATUS_MAP:
        return _STATUS_MAP[low]
    return re.sub(r"[^A-Z0-9]+", "_", text.upper()).strip("_")[:64] or None


def normalize_study_type(raw: str | None) -> str | None:
    """Normalize WHO ICTRP study type to INTERVENTIONAL / OBSERVATIONAL when recognized."""
    if not raw:
        return None
    text = " ".join(raw.strip().split())
    if not text:
        return None
    low = text.lower()
    if "interventional" in low:
        return "INTERVENTIONAL"
    if "observational" in low or "retrospective" in low:
        return "OBSERVATIONAL"
    return text[:64]


def parse_target_size(raw: str | None) -> int | None:
    """Parse integer target enrollment, summing ChiCTR multi-arm strings if needed."""
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    if text.isdigit():
        val = int(text)
        return val if val > 0 else None

    arm_nums = re.findall(r":\s*(\d+)", text)
    nums = arm_nums or re.findall(r"\b(\d+)\b", text)
    if not nums:
        return None
    total = sum(int(n) for n in nums)
    return total if total > 0 else None


def _split_list_field(raw: str | None, *, split_commas: bool = False) -> list[str]:
    if not raw:
        return []
    cleaned = re.sub(r"<[^>]+>", ";", raw)
    pattern = r"[;\r\n,]+" if split_commas else r"[;\r\n]+"
    items: list[str] = []
    seen: set[str] = set()
    for part in re.split(pattern, cleaned):
        item = " ".join(part.split()).strip()
        low = item.lower()
        if not item or low in {"none", "n/a", "na", "nil", "-"}:
            continue
        if item not in seen:
            seen.add(item)
            items.append(item)
    return items


def _row_lookup(row: dict[str, str]) -> dict[str, str]:
    normalized: dict[str, str] = {}
    for key, value in row.items():
        if key is None:
            continue
        norm_key = re.sub(r"[\s_]+", "_", key.strip().lower())
        normalized[norm_key] = (value or "").strip()
    return normalized


def parse_ictrp_row(row: dict[str, str]) -> trial_service.TrialRecord | None:
    """Map one WHO ICTRP XML/CSV trial dict to a normalized TrialRecord."""
    data = _row_lookup(row)
    trial_id = data.get("trialid", "").strip()
    if not trial_id:
        return None
    nct_id = trial_id[:32]

    source_register = data.get("source_register") or "WHO ICTRP"
    public_title = data.get("public_title")
    scientific_title = data.get("scientific_title")
    brief_title = public_title or scientific_title or nct_id

    start_date = (
        parse_ictrp_date(data.get("date_enrollement"))
        or parse_ictrp_date(data.get("date_enrollment"))
        or parse_ictrp_date(data.get("date_registration3"))
        or parse_ictrp_date(data.get("date_registration"))
    )
    last_updated = (
        parse_ictrp_date(data.get("last_refreshed_on"))
        or parse_ictrp_date(data.get("date_registration3"))
        or parse_ictrp_date(data.get("date_registration"))
    )

    has_results = bool(
        data.get("results_date_posted")
        or data.get("results_url_link")
        or data.get("results_date_first_publication")
    )

    conditions = _split_list_field(data.get("condition"))
    interventions = [
        {"type": "OTHER", "name": name, "other_names": []}
        for name in _split_list_field(data.get("intervention"))
    ]
    primary_outcomes = [
        {"measure": measure} for measure in _split_list_field(data.get("primary_outcome"))
    ]
    countries = sorted(_split_list_field(data.get("countries"), split_commas=True))
    web_address = data.get("web_address") or TRIAL_DETAIL_URL.format(trial_id=nct_id)
    primary_sponsor = data.get("primary_sponsor")

    return trial_service.TrialRecord(
        nct_id=nct_id,
        brief_title=brief_title,
        official_title=scientific_title or None,
        study_type=normalize_study_type(data.get("study_type")),
        phase=normalize_phase(data.get("phase")),
        overall_status=normalize_status(data.get("recruitment_status")),
        enrollment_count=parse_target_size(data.get("target_size")),
        start_date=start_date,
        last_update_posted_date=last_updated,
        has_results=has_results,
        lead_sponsor_name=primary_sponsor[:255] if primary_sponsor else None,
        conditions=conditions,
        interventions=interventions,
        primary_outcomes=primary_outcomes,
        countries=countries,
        registry_name=source_register[:64],
        source_url=web_address[:512],
    )


def parse_ictrp_xml(xml_bytes: bytes) -> list[dict[str, str]]:
    """Parse WHO ICTRP XML export payload into flat field dicts."""
    text = xml_bytes.decode("utf-8-sig", errors="replace").strip()
    if not text:
        return []
    if not text.startswith("<"):
        raise ValueError(f"Expected WHO ICTRP XML response, got: {text[:160]}")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"Failed to parse WHO ICTRP XML ({exc}): {text[:160]}") from exc

    rows: list[dict[str, str]] = []
    for trial_el in list(root):
        row = {child.tag: (child.text or "").strip() for child in trial_el}
        if row:
            rows.append(row)
    return rows


def parse_ictrp_csv(csv_text: str) -> list[dict[str, str]]:
    """Parse WHO ICTRP CSV export text into flat field dicts."""
    cleaned = csv_text.lstrip("\ufeff")
    if not cleaned.strip():
        return []
    reader = csv.DictReader(io.StringIO(cleaned))
    return [
        {k: (v or "").strip() for k, v in row.items() if k is not None}
        for row in reader
        if any((v or "").strip() for v in row.values())
    ]


def _extract_aspnet_form(html: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    data: dict[str, str] = {}
    for inp in soup.find_all("input"):
        name = inp.get("name")
        input_type = (inp.get("type") or "text").lower()
        if not name or input_type in {"submit", "image", "button", "checkbox", "radio"}:
            continue
        data[name] = inp.get("value", "")
    for sel in soup.find_all("select"):
        name = sel.get("name")
        if not name:
            continue
        option = sel.find("option", selected=True) or sel.find("option")
        if option and option.get("value") is not None:
            data[name] = option.get("value")
    return data


def _check_not_blocked(response: httpx.Response) -> None:
    if response.status_code in BLOCKED_STATUS_CODES or response.status_code >= 400:
        raise httpx.HTTPStatusError(
            f"WHO ICTRP request failed with HTTP {response.status_code}",
            request=response.request,
            response=response,
        )


class _TransientIctrpError(RuntimeError):
    """Transient WHO ICTRP HTML error page or unexpected non-XML response."""


def _check_not_error_page(response: httpx.Response) -> None:
    if "errorpage.aspx" in str(response.url).lower() or re.search(
        r"<title>\s*error\s+page\s*</title>",
        response.text,
        re.IGNORECASE,
    ):
        raise _TransientIctrpError(f"WHO ICTRP returned ASP.NET Error Page ({response.url})")


def _is_retryable_error(exc: Exception) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError, _TransientIctrpError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in RETRYABLE_STATUS_CODES
    return False


async def _fetch_ictrp_xml_window_once(
    client: httpx.AsyncClient,
    *,
    condition: str,
    date_from: date,
    date_to: date,
) -> bytes:
    """Execute one 4-step ASP.NET WebForms flow on trialsearch.who.int and return XML bytes."""
    client.cookies.clear()
    close_headers = {"Connection": "close"}
    r1 = await client.get(ADV_SEARCH_URL, headers=close_headers, timeout=STEP_HTTP_TIMEOUT)
    _check_not_blocked(r1)
    _check_not_error_page(r1)

    search_data = _extract_aspnet_form(r1.text)
    search_data["ctl00$ContentPlaceHolder1$txtCondition"] = condition
    search_data["ctl00$ContentPlaceHolder1$txtDateStart"] = date_from.strftime("%d/%m/%Y")
    search_data["ctl00$ContentPlaceHolder1$txtDateEnd"] = date_to.strftime("%d/%m/%Y")
    search_data["ctl00$ContentPlaceHolder1$btnSearch"] = "Search"

    r2 = await client.post(
        str(r1.url), data=search_data, headers=close_headers, timeout=STEP_HTTP_TIMEOUT
    )
    _check_not_blocked(r2)
    _check_not_error_page(r2)
    if (
        "ctl00$ContentPlaceHolder1$btnExport" not in r2.text
        and "ctl00$ContentPlaceHolder1$btnLaunchDialogTerms" not in r2.text
    ):
        return b"<Trials_downloaded_from_ICTRP/>"

    agree_data = _extract_aspnet_form(r2.text)
    agree_data["ctl00$ContentPlaceHolder1$btnExport"] = "I agree"
    r3 = await client.post(
        str(r2.url), data=agree_data, headers=close_headers, timeout=STEP_HTTP_TIMEOUT
    )
    _check_not_blocked(r3)
    _check_not_error_page(r3)

    if "ctl00$ContentPlaceHolder1$ucExportDefault$butExportAllTrials" not in r3.text:
        return b"<Trials_downloaded_from_ICTRP/>"

    export_data = _extract_aspnet_form(r3.text)
    export_data["ctl00$ContentPlaceHolder1$ucExportDefault$butExportAllTrials"] = (
        "Export all trials to XML"
    )
    r4 = await client.post(
        str(r3.url), data=export_data, headers=close_headers, timeout=DEFAULT_HTTP_TIMEOUT
    )
    _check_not_blocked(r4)
    _check_not_error_page(r4)

    content_type = (r4.headers.get("content-type") or "").lower()
    if "xml" not in content_type and not r4.text.lstrip().startswith("<Trials_downloaded"):
        msg = (
            f"WHO ICTRP export returned unexpected content-type '{content_type}': "
            f"{r4.text[:200]}"
        )
        if "<html" in r4.text[:300].lower():
            raise _TransientIctrpError(msg)
        raise ValueError(msg)
    return r4.content


async def fetch_ictrp_xml_window(
    client: httpx.AsyncClient,
    *,
    condition: str,
    date_from: date,
    date_to: date,
    max_retries: int = DEFAULT_MAX_RETRIES,
    retry_backoff: float = DEFAULT_RETRY_BACKOFF_SECONDS,
    progress: ProgressCallback | None = None,
) -> bytes:
    """Execute the 4-step ASP.NET WebForms flow on trialsearch.who.int with retries."""
    attempts = max(1, max_retries)
    for attempt in range(1, attempts + 1):
        try:
            return await _fetch_ictrp_xml_window_once(
                client,
                condition=condition,
                date_from=date_from,
                date_to=date_to,
            )
        except Exception as exc:
            if attempt >= attempts or not _is_retryable_error(exc):
                raise
            detail = str(exc).strip()
            err_label = f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__
            logger.warning(
                "WHO ICTRP window %s..%s attempt %d/%d failed (%s); retrying",
                date_from,
                date_to,
                attempt,
                attempts,
                err_label,
            )
            if progress is not None:
                progress(
                    f"WHO ICTRP chunk {date_from}..{date_to} attempt {attempt}/{attempts} "
                    f"failed ({err_label}), retrying..."
                )
            if retry_backoff > 0:
                await asyncio.sleep(retry_backoff * attempt)
    raise RuntimeError("Unreachable retry loop exit")


def _iter_date_chunks(start: date, end: date, chunk_days: int) -> list[tuple[date, date]]:
    if start > end:
        return []
    step = max(1, chunk_days)
    chunks: list[tuple[date, date]] = []
    cur = start
    while cur <= end:
        chunk_end = min(end, cur + timedelta(days=step - 1))
        chunks.append((cur, chunk_end))
        cur = chunk_end + timedelta(days=1)
    return chunks


def _filter_records(
    records: list[trial_service.TrialRecord],
    *,
    registry: str | None,
    country: str | None,
    exclude_nct: bool,
    interventional_only: bool,
) -> tuple[list[trial_service.TrialRecord], int]:
    kept: list[trial_service.TrialRecord] = []
    filtered_out = 0
    reg_filter = registry.strip().lower() if registry else None
    country_filter = country.strip().lower() if country else None

    for record in records:
        if exclude_nct and (
            record.registry_name.strip().lower() == "clinicaltrials.gov"
            or record.nct_id.upper().startswith("NCT")
        ):
            filtered_out += 1
            continue
        if reg_filter and reg_filter not in record.registry_name.lower():
            filtered_out += 1
            continue
        if country_filter and not any(country_filter in c.lower() for c in record.countries):
            filtered_out += 1
            continue
        if interventional_only and record.study_type == "OBSERVATIONAL":
            filtered_out += 1
            continue
        kept.append(record)
    return kept, filtered_out


def _load_ictrp_file(file_path: Path) -> list[dict[str, str]]:
    if not file_path.exists():
        raise FileNotFoundError(f"ICTRP file not found: {file_path}")
    if file_path.suffix.lower() == ".csv":
        return parse_ictrp_csv(file_path.read_text(encoding="utf-8-sig"))
    return parse_ictrp_xml(file_path.read_bytes())


async def run_who_ictrp_sync(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient | None = None,
    *,
    days: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    condition: str = DEFAULT_CONDITION_QUERY,
    registry: str | None = None,
    country: str | None = None,
    exclude_nct: bool = True,
    interventional_only: bool = True,
    file_path: Path | None = None,
    chunk_days: int = DEFAULT_CHUNK_DAYS,
    delay_seconds: float = DEFAULT_DELAY_SECONDS,
    max_retries: int = DEFAULT_MAX_RETRIES,
    retry_backoff: float | None = None,
    progress: ProgressCallback | None = None,
) -> WhoIctrpSummary:
    """Sync multi-registry clinical trials (including ChiCTR) from WHO ICTRP XML/CSV."""
    emit = progress or (lambda _msg: None)
    mode = "file" if file_path is not None else "web_export"

    async with session_factory() as session:
        source = await ingestion_service.get_source_by_code(session, SOURCE_CODE)
        if source is None:
            raise RuntimeError(
                f"Data source '{SOURCE_CODE}' is not registered; run `seed-sources` first."
            )

        today = utc_now().date()
        effective_days = days
        if mode == "web_export" and effective_days is None and date_from is None:
            if source.last_synced_at is None:
                effective_days = DEFAULT_FRESH_LOOKBACK_DAYS

        if mode == "file":
            window_from, window_to = None, None
        else:
            window_from, window_to = ingestion_service.resolve_sync_window(
                today=today,
                last_synced_at=source.last_synced_at,
                days=effective_days,
                date_from=date_from,
                date_to=date_to,
            )

        cursor_state: dict[str, Any] = {
            "mode": mode,
            "condition": condition if mode == "web_export" else str(file_path),
            "window_from": window_from.isoformat() if window_from else None,
            "window_to": window_to.isoformat() if window_to else None,
            "registry": registry,
            "country": country,
            "exclude_nct": exclude_nct,
            "interventional_only": interventional_only,
        }
        run = await ingestion_service.start_sync_run(session, source, cursor_state)
        await session.commit()
        run_id, source_id, started_at = run.id, source.id, run.started_at

    summary = WhoIctrpSummary(
        status=SyncStatus.RUNNING,
        run_id=run_id,
        mode=mode,
        window_from=window_from,
        window_to=window_to,
    )

    try:
        if file_path is not None:
            raw_rows = await asyncio.to_thread(_load_ictrp_file, file_path)
            parsed = [rec for row in raw_rows if (rec := parse_ictrp_row(row)) is not None]
            kept, skipped = _filter_records(
                parsed,
                registry=registry,
                country=country,
                exclude_nct=exclude_nct,
                interventional_only=interventional_only,
            )
            summary.chunks = 1
            summary.fetched = len(raw_rows)
            summary.filtered_out = skipped
            async with session_factory() as session:
                stats = await trial_service.upsert_trials(session, kept, sync_run_id=run_id)
                summary.inserted = stats.inserted
                summary.updated = stats.updated
                summary.unchanged = stats.unchanged
                summary.events = stats.events
                run_row = await session.get(SyncRun, run_id)
                run_row.records_fetched = summary.fetched
                run_row.records_inserted = summary.inserted
                run_row.records_updated = summary.updated
                run_row.events_generated = summary.events
                await ingestion_service.finish_sync_run(
                    session, run_row, status=SyncStatus.SUCCESS
                )
                await session.commit()
            summary.status = SyncStatus.SUCCESS
            emit(
                f"Imported file {file_path.name}: fetched={summary.fetched} "
                f"kept={len(kept)} inserted={summary.inserted} updated={summary.updated} "
                f"unchanged={summary.unchanged} events={summary.events}"
            )
            return summary

        assert window_from is not None
        effective_end = window_to or today
        pending_chunks = deque(_iter_date_chunks(window_from, effective_end, chunk_days))
        effective_backoff = (
            retry_backoff
            if retry_backoff is not None
            else min(delay_seconds, DEFAULT_RETRY_BACKOFF_SECONDS)
        )

        owns_client = client is None
        active_client = client or httpx.AsyncClient(
            timeout=DEFAULT_HTTP_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        try:
            request_idx = 0
            while pending_chunks:
                c_start, c_end = pending_chunks.popleft()
                if request_idx > 0 and delay_seconds > 0:
                    await asyncio.sleep(delay_seconds)
                request_idx += 1
                emit(
                    f"Fetching WHO ICTRP XML chunk {summary.chunks + 1} "
                    f"(remaining {len(pending_chunks) + 1}): {c_start}..{c_end}"
                )
                try:
                    xml_bytes = await fetch_ictrp_xml_window(
                        active_client,
                        condition=condition,
                        date_from=c_start,
                        date_to=c_end,
                        max_retries=max_retries,
                        retry_backoff=effective_backoff,
                        progress=emit,
                    )
                except httpx.TimeoutException:
                    span_days = (c_end - c_start).days
                    if span_days >= 1:
                        mid = c_start + timedelta(days=span_days // 2)
                        pending_chunks.appendleft((mid + timedelta(days=1), c_end))
                        pending_chunks.appendleft((c_start, mid))
                        emit(
                            f"Chunk {c_start}..{c_end} timed out; splitting into "
                            f"{c_start}..{mid} and {mid + timedelta(days=1)}..{c_end}"
                        )
                        continue
                    raise
                raw_rows = parse_ictrp_xml(xml_bytes)
                parsed = [rec for row in raw_rows if (rec := parse_ictrp_row(row)) is not None]
                kept, skipped = _filter_records(
                    parsed,
                    registry=registry,
                    country=country,
                    exclude_nct=exclude_nct,
                    interventional_only=interventional_only,
                )
                async with session_factory() as session:
                    stats = await trial_service.upsert_trials(session, kept, sync_run_id=run_id)
                    summary.chunks += 1
                    summary.fetched += len(raw_rows)
                    summary.filtered_out += skipped
                    summary.inserted += stats.inserted
                    summary.updated += stats.updated
                    summary.unchanged += stats.unchanged
                    summary.events += stats.events
                    run_row = await session.get(SyncRun, run_id)
                    run_row.records_fetched = summary.fetched
                    run_row.records_inserted = summary.inserted
                    run_row.records_updated = summary.updated
                    run_row.events_generated = summary.events
                    run_row.cursor_state = {
                        **cursor_state,
                        "chunks": summary.chunks,
                        "last_chunk_end": c_end.isoformat(),
                    }
                    await session.commit()
                emit(
                    f"chunk {c_start}..{c_end}: raw={len(raw_rows)} kept={len(kept)} "
                    f"+{stats.inserted} new, ~{stats.updated} changed, "
                    f"={stats.unchanged} unchanged, {stats.events} events"
                )
        finally:
            if owns_client:
                await active_client.aclose()

        async with session_factory() as session:
            run_row = await session.get(SyncRun, run_id)
            await ingestion_service.finish_sync_run(session, run_row, status=SyncStatus.SUCCESS)
            if window_to is None:
                src_row = await session.get(DataSource, source_id)
                src_row.last_synced_at = started_at
            await session.commit()
        summary.status = SyncStatus.SUCCESS
        return summary

    except Exception as exc:
        logger.exception("WHO ICTRP sync failed")
        detail = str(exc).strip()
        error_text = f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__
        summary.status = SyncStatus.FAILED
        summary.error = error_text
        async with session_factory() as session:
            run_row = await session.get(SyncRun, run_id)
            if run_row is not None:
                await ingestion_service.finish_sync_run(
                    session,
                    run_row,
                    status=SyncStatus.FAILED,
                    error_message=error_text,
                )
                await session.commit()
        return summary
