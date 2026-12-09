from datetime import date
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.ingestion.constants import SyncStatus
from src.ingestion.seeder import seed_sources_from_excel
from src.ingestion.who_ictrp import (
    SOURCE_CODE,
    normalize_phase,
    normalize_status,
    normalize_study_type,
    parse_ictrp_csv,
    parse_ictrp_date,
    parse_ictrp_row,
    parse_ictrp_xml,
    parse_target_size,
    run_who_ictrp_sync,
)
from src.intelligence.models import RdEvent
from src.trials.models import ClinicalTrial, TrialChangelog

SEARCH_PAGE_HTML = """
<html><body><form>
<input type="hidden" name="__VIEWSTATE" value="vs1" />
<input type="text" name="ctl00$ContentPlaceHolder1$txtCondition" value="" />
<input type="text" name="ctl00$ContentPlaceHolder1$txtDateStart" value="" />
<input type="text" name="ctl00$ContentPlaceHolder1$txtDateEnd" value="" />
<select name="ctl00$ContentPlaceHolder1$ddlTitle">
  <option selected="selected" value="0">All</option>
</select>
<input type="submit" name="ctl00$ContentPlaceHolder1$btnSearch" value="Search" />
</form></body></html>
"""

RESULTS_PAGE_HTML = """
<html><body><form>
<input type="hidden" name="__VIEWSTATE" value="vs2" />
<span>3 records for 3 trials found!</span>
<input type="submit" name="ctl00$ContentPlaceHolder1$btnExport" value="I agree" />
</form></body></html>
"""

EXPORT_PAGE_HTML = """
<html><body><form>
<input type="hidden" name="__VIEWSTATE" value="vs3" />
<input type="submit"
       name="ctl00$ContentPlaceHolder1$ucExportDefault$butExportAllTrials"
       value="Export all trials to XML" />
</form></body></html>
"""

SAMPLE_XML_TMPL = """<?xml version="1.0" encoding="utf-8"?>
<Trials_downloaded_from_ICTRP>
  <Trial>
    <TrialID>ChiCTR2600121800</TrialID>
    <Source_Register>ChiCTR</Source_Register>
    <Public_title>Phase II Study of Drug-A in NSCLC</Public_title>
    <Scientific_title>A Multicenter Study of Drug-A</Scientific_title>
    <Primary_sponsor>Beijing Cancer Hospital</Primary_sponsor>
    <Date_registration3>20260403</Date_registration3>
    <Date_registration>2026-04-03</Date_registration>
    <Last_Refreshed_on>14 April 2026</Last_Refreshed_on>
    <Date_enrollement>2026-04-05</Date_enrollement>
    <Phase>Phase 2</Phase>
    <Recruitment_Status>{status}</Recruitment_Status>
    <Target_size>Case group:60;Control group:60;</Target_size>
    <Study_type>Interventional study</Study_type>
    <Countries>China</Countries>
    <Condition>Non-small cell lung cancer</Condition>
    <Intervention>Drug-A;Placebo</Intervention>
    <Primary_outcome>ORR;PFS</Primary_outcome>
    <web_address>https://www.chictr.org.cn/showproj.html?proj=314300</web_address>
  </Trial>
  <Trial>
    <TrialID>ChiCTR2600121846</TrialID>
    <Source_Register>ChiCTR</Source_Register>
    <Public_title>Retrospective Study of Oral Squamous Cell Carcinoma</Public_title>
    <Primary_sponsor>Capital Medical University</Primary_sponsor>
    <Date_registration>2026-04-03</Date_registration>
    <Phase>N/A</Phase>
    <Recruitment_Status>Recruiting</Recruitment_Status>
    <Target_size>Case group:2500;</Target_size>
    <Study_type>Observational study</Study_type>
    <Countries>China</Countries>
    <Condition>Oral squamous cell carcinoma</Condition>
    <Intervention>Case group:none;</Intervention>
    <web_address>https://www.chictr.org.cn/showproj.html?proj=314372</web_address>
  </Trial>
  <Trial>
    <TrialID>NCT07527143</TrialID>
    <Source_Register>ClinicalTrials.gov</Source_Register>
    <Public_title>Endometrial Cancer Screening</Public_title>
    <Date_registration>07/04/2026</Date_registration>
    <Phase>N/A</Phase>
    <Recruitment_Status>Recruiting</Recruitment_Status>
    <Study_type>Interventional</Study_type>
    <Countries>United States</Countries>
    <Condition>Endometrial Cancer</Condition>
    <web_address>https://clinicaltrials.gov/study/NCT07527143</web_address>
  </Trial>
  <Trial>
    <TrialID>CTIS2025-522757-19-00</TrialID>
    <Source_Register>Clinical Trials Information System</Source_Register>
    <Public_title>Phase II trial of CY-101 in adrenocortical cancer</Public_title>
    <Primary_sponsor>Cancer Research UK</Primary_sponsor>
    <Date_registration>07/04/2026</Date_registration>
    <Last_Refreshed_on>9 November 2026</Last_Refreshed_on>
    <Phase>Human pharmacology (Phase I): No Therapeutic exploratory (Phase II): Yes</Phase>
    <Recruitment_Status>Recruiting</Recruitment_Status>
    <Target_size>41</Target_size>
    <Study_type>Interventional clinical trial of medicinal product</Study_type>
    <Countries>United Kingdom;France</Countries>
    <Condition>ADRENOCORTICAL CARCINOMA &lt;br&gt;MedDRA version: 20.0</Condition>
    <Intervention>Product Name: CY-101</Intervention>
    <Primary_outcome>ORR</Primary_outcome>
    <web_address>https://euclinicaltrials.eu/search?EUCT=2025-522757-19-00</web_address>
  </Trial>
</Trials_downloaded_from_ICTRP>
"""


class FakeIctrpPortal:
    """MockTransport simulating WHO ICTRP 4-step ASP.NET WebForms XML export."""

    def __init__(self, status: str = "Recruiting") -> None:
        self.status = status
        self.steps: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            self.steps.append("GET")
            return httpx.Response(200, text=SEARCH_PAGE_HTML)

        body = request.content.decode("utf-8")
        if "btnSearch=Search" in body:
            self.steps.append("SEARCH")
            return httpx.Response(200, text=RESULTS_PAGE_HTML)
        if "btnExport=I+agree" in body:
            self.steps.append("AGREE")
            return httpx.Response(200, text=EXPORT_PAGE_HTML)
        if "butExportAllTrials" in body:
            self.steps.append("EXPORT")
            xml = SAMPLE_XML_TMPL.format(status=self.status).encode("utf-8")
            return httpx.Response(
                200,
                content=xml,
                headers={"content-type": "application/xml; charset=utf-8"},
            )
        return httpx.Response(400, text="Unexpected form step")

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self), follow_redirects=True)


@pytest.fixture
async def seeded(session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as session:
        await seed_sources_from_excel(session, Path("数据信息源汇总.xlsx"))


def test_parse_ictrp_helpers() -> None:
    assert parse_ictrp_date("20260403") == date(2026, 4, 3)
    assert parse_ictrp_date("07/04/2026") == date(2026, 4, 7)
    assert parse_ictrp_date("2026-04-05") == date(2026, 4, 5)
    assert parse_ictrp_date("14 April 2026") == date(2026, 4, 14)
    assert parse_ictrp_date("invalid") is None
    assert parse_ictrp_date(None) is None

    assert (
        normalize_phase("Human pharmacology (Phase I): No Therapeutic exploratory (Phase II): Yes")
        == "PHASE2"
    )
    assert normalize_phase("Phase 1/Phase 2") == "PHASE1/PHASE2"
    assert normalize_phase("3") == "PHASE3"
    assert normalize_phase("N/A") is None
    assert normalize_phase("Retrospective study") is None

    assert normalize_status("Recruiting") == "RECRUITING"
    assert normalize_status("Not recruiting") == "NOT_YET_RECRUITING"
    assert normalize_status("Terminated") == "TERMINATED"

    assert normalize_study_type("Interventional clinical trial of medicinal product") == (
        "INTERVENTIONAL"
    )
    assert normalize_study_type("Observational study") == "OBSERVATIONAL"

    assert parse_target_size("41") == 41
    assert parse_target_size("Case group:2500;Control group:500;") == 3000
    assert parse_target_size("") is None


def test_parse_ictrp_xml_and_csv() -> None:
    rows = parse_ictrp_xml(SAMPLE_XML_TMPL.format(status="Recruiting").encode("utf-8"))
    assert len(rows) == 4

    chictr = parse_ictrp_row(rows[0])
    assert chictr is not None
    assert chictr.nct_id == "ChiCTR2600121800"
    assert chictr.registry_name == "ChiCTR"
    assert chictr.enrollment_count == 120
    assert chictr.phase == "PHASE2"
    assert chictr.overall_status == "RECRUITING"
    assert chictr.countries == ["China"]
    assert chictr.source_url == "https://www.chictr.org.cn/showproj.html?proj=314300"

    ctis = parse_ictrp_row(rows[3])
    assert ctis is not None
    assert ctis.registry_name == "Clinical Trials Information System"
    assert ctis.phase == "PHASE2"
    assert ctis.countries == ["France", "United Kingdom"]

    csv_text = (
        "\ufeffTrialID,Source Register,Public title,Recruitment Status,Study type,Countries\n"
        "ChiCTR2600999999,ChiCTR,CAR-T in Lymphoma,Recruiting,Interventional,China\n"
    )
    csv_rows = parse_ictrp_csv(csv_text)
    assert len(csv_rows) == 1
    csv_rec = parse_ictrp_row(csv_rows[0])
    assert csv_rec is not None
    assert csv_rec.nct_id == "ChiCTR2600999999"
    assert csv_rec.registry_name == "ChiCTR"


@pytest.mark.usefixtures("seeded")
async def test_who_ictrp_web_sync_filters_dedups_and_audits(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    portal = FakeIctrpPortal(status="Recruiting")
    async with portal.client() as client:
        first = await run_who_ictrp_sync(
            session_factory,
            client,
            date_from=date(2026, 4, 1),
            date_to=date(2026, 4, 7),
            registry="ChiCTR",
            exclude_nct=True,
            interventional_only=True,
            delay_seconds=0,
        )
        assert portal.steps == ["GET", "SEARCH", "AGREE", "EXPORT"]
        assert first.status is SyncStatus.SUCCESS
        assert first.fetched == 4
        # Observational ChiCTR + NCT + CTIS (filtered by registry='ChiCTR') = 3 filtered out
        assert first.filtered_out == 3
        assert first.inserted == 1

        # Second identical run is completely idempotent
        second = await run_who_ictrp_sync(
            session_factory,
            client,
            date_from=date(2026, 4, 1),
            date_to=date(2026, 4, 7),
            registry="ChiCTR",
            exclude_nct=True,
            interventional_only=True,
            delay_seconds=0,
        )
        assert (second.inserted, second.updated, second.unchanged) == (0, 0, 1)

        # Status change triggers TrialChangelog and RdEvent with ChiCTR source_url
        portal.status = "Terminated"
        third = await run_who_ictrp_sync(
            session_factory,
            client,
            date_from=date(2026, 4, 1),
            date_to=date(2026, 4, 7),
            registry="ChiCTR",
            exclude_nct=True,
            interventional_only=True,
            delay_seconds=0,
        )
        assert (third.updated, third.events) == (1, 1)

    async with session_factory() as session:
        trial = (await session.execute(select(ClinicalTrial))).scalar_one()
        assert trial.nct_id == "ChiCTR2600121800"
        assert trial.registry_name == "ChiCTR"
        changelog = (await session.execute(select(TrialChangelog))).scalar_one()
        assert changelog.field_name == "overall_status"
        assert changelog.new_value == "TERMINATED"
        event = (await session.execute(select(RdEvent))).scalar_one()
        assert event.source_url == "https://www.chictr.org.cn/showproj.html?proj=314300"


@pytest.mark.usefixtures("seeded")
async def test_who_ictrp_file_import_mode(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    xml_file = tmp_path / "ictrp_export.xml"
    xml_file.write_text(SAMPLE_XML_TMPL.format(status="Recruiting"), encoding="utf-8")

    summary = await run_who_ictrp_sync(
        session_factory,
        file_path=xml_file,
        exclude_nct=True,
        interventional_only=True,
    )
    assert summary.status is SyncStatus.SUCCESS
    assert summary.mode == "file"
    assert summary.fetched == 4
    # NCT07527143 + observational ChiCTR2600121846 excluded; keeps ChiCTR2600121800 + CTIS
    assert summary.filtered_out == 2
    assert summary.inserted == 2

    async with session_factory() as session:
        rows = list((await session.execute(select(ClinicalTrial))).scalars())
        assert {row.nct_id for row in rows} == {"ChiCTR2600121800", "CTIS2025-522757-19-00"}
        assert SOURCE_CODE == "who_ictrp"


@pytest.mark.usefixtures("seeded")
async def test_who_ictrp_retries_transient_read_timeout(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    portal = FakeIctrpPortal(status="Recruiting")
    search_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal search_calls
        if request.method == "POST" and b"btnSearch=Search" in request.content:
            search_calls += 1
            if search_calls == 1:
                raise httpx.ReadTimeout("simulated timeout", request=request)
        return portal(request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    ) as client:
        summary = await run_who_ictrp_sync(
            session_factory,
            client,
            date_from=date(2026, 4, 1),
            date_to=date(2026, 4, 7),
            registry="ChiCTR",
            exclude_nct=True,
            interventional_only=True,
            delay_seconds=0,
            max_retries=2,
            retry_backoff=0,
        )

    assert summary.status is SyncStatus.SUCCESS
    assert search_calls == 2
    assert summary.inserted == 1


@pytest.mark.usefixtures("seeded")
async def test_who_ictrp_bisects_timed_out_multi_day_chunk(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    portal = FakeIctrpPortal(status="Recruiting")
    requested_ranges: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and b"btnSearch=Search" in request.content:
            params = parse_qs(request.content.decode("utf-8"))
            d_start = params["ctl00$ContentPlaceHolder1$txtDateStart"][0]
            d_end = params["ctl00$ContentPlaceHolder1$txtDateEnd"][0]
            requested_ranges.append((d_start, d_end))
            if (d_start, d_end) == ("01/04/2026", "04/04/2026"):
                raise httpx.ReadTimeout("window too large", request=request)
        return portal(request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    ) as client:
        summary = await run_who_ictrp_sync(
            session_factory,
            client,
            date_from=date(2026, 4, 1),
            date_to=date(2026, 4, 4),
            registry="ChiCTR",
            exclude_nct=True,
            interventional_only=True,
            chunk_days=7,
            delay_seconds=0,
            max_retries=2,
            retry_backoff=0,
        )

    assert summary.status is SyncStatus.SUCCESS
    assert summary.chunks == 2
    assert requested_ranges == [
        ("01/04/2026", "04/04/2026"),
        ("01/04/2026", "04/04/2026"),
        ("01/04/2026", "02/04/2026"),
        ("03/04/2026", "04/04/2026"),
    ]
    assert summary.inserted == 1


@pytest.mark.usefixtures("seeded")
async def test_who_ictrp_single_day_timeout_fails_cleanly(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    portal = FakeIctrpPortal(status="Recruiting")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and b"btnSearch=Search" in request.content:
            raise httpx.ReadTimeout("", request=request)
        return portal(request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    ) as client:
        summary = await run_who_ictrp_sync(
            session_factory,
            client,
            date_from=date(2026, 4, 1),
            date_to=date(2026, 4, 1),
            registry="ChiCTR",
            delay_seconds=0,
            max_retries=2,
            retry_backoff=0,
        )

    assert summary.status is SyncStatus.FAILED
    assert summary.error == "ReadTimeout"


@pytest.mark.usefixtures("seeded")
async def test_who_ictrp_retries_transient_aspnet_error_page(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    portal = FakeIctrpPortal(status="Recruiting")
    export_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal export_calls
        if request.method == "POST" and b"butExportAllTrials" in request.content:
            export_calls += 1
            if export_calls == 1:
                return httpx.Response(
                    200,
                    text=(
                        "<html><head><title>Error Page</title></head>"
                        "<body>Server error</body></html>"
                    ),
                    headers={"content-type": "text/html; charset=utf-8"},
                )
        return portal(request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        follow_redirects=True,
    ) as client:
        summary = await run_who_ictrp_sync(
            session_factory,
            client,
            date_from=date(2026, 4, 1),
            date_to=date(2026, 4, 7),
            registry="ChiCTR",
            exclude_nct=True,
            interventional_only=True,
            delay_seconds=0,
            max_retries=2,
            retry_backoff=0,
        )

    assert summary.status is SyncStatus.SUCCESS
    assert export_calls == 2
    assert summary.inserted == 1
