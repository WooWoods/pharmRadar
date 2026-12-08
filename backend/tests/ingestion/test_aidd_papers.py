import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.ingestion.aidd_papers import (
    AIDD_PAPER_FEEDS,
    AiddFeedSpec,
    run_aidd_papers_sync,
    select_aidd_feeds,
)
from src.ingestion.constants import SyncStatus
from src.ingestion.importer import parse_feed_xml, sync_rss_feed
from src.intelligence.ai_pharma import score_aidd_paper
from src.intelligence.constants import DocType, EventSeverity, EvidenceTier
from src.intelligence.models import EvidenceDoc, RdEvent


def test_aidd_feed_registry_uses_rss_only() -> None:
    codes = [spec.code for spec in AIDD_PAPER_FEEDS]
    assert len(codes) == len(set(codes))
    groups = {spec.source_group for spec in AIDD_PAPER_FEEDS}
    assert groups == {"arxiv", "biorxiv", "medrxiv", "journal"}
    for spec in AIDD_PAPER_FEEDS:
        assert spec.url.startswith("https://")
        assert "/api/" not in spec.url
        assert "export.arxiv.org" not in spec.url

    arxiv_feeds = select_aidd_feeds(source_groups=["arxiv"])
    assert len(arxiv_feeds) == 4


def test_score_aidd_paper_subtopics_exclusions_and_bonuses() -> None:
    hit = score_aidd_paper(
        "DiffDock-Oncology: Blind Docking and Binding Affinity Prediction in Cancer",
        "We train an equivariant diffusion model for protein-ligand virtual screening "
        "in EGFR lung cancer with open-source GitHub benchmark weights.",
        is_peer_reviewed=True,
    )
    assert hit.is_relevant is True
    assert hit.is_excluded is False
    assert hit.has_oncology_context is True
    assert "aidd_docking_affinity" in hit.subtopics
    assert "ai_pharma" in hit.ai_tags
    assert hit.score >= 70

    # Excluded scientific domains (astronomy / plant) must be rejected cleanly
    astro = score_aidd_paper(
        "Machine learning age predictor for transiting exoplanet host stars",
        "Photometry and asteroseismology of solar-type stars using TESS light curves.",
    )
    assert astro.is_relevant is False
    assert astro.is_excluded is True
    assert astro.score == 0

    plant = score_aidd_paper(
        "Protein language model for Arabidopsis chloroplast protein localization",
        "Crop yield and photosynthesis prediction across plant genomes.",
    )
    assert plant.is_relevant is False
    assert plant.is_excluded is True

    # Ensure word boundaries do not exclude valid AIDD terms containing 'rice' or 'plant'
    valid_word_boundary = score_aidd_paper(
        "Generative protein design for transplant immunology at low compute price",
        "De novo antibody design targeting oncology biomarkers.",
    )
    assert valid_word_boundary.is_excluded is False
    assert valid_word_boundary.is_relevant is True

    # Generic ML paper with no biological or pharmaceutical context must be rejected
    generic_ml = score_aidd_paper(
        "Fast transformer KV-cache compression for long-context reasoning",
        "Reinforcement learning improves throughput on synthetic text benchmarks.",
    )
    assert generic_ml.is_relevant is False
    assert generic_ml.is_excluded is False
    assert generic_ml.score == 0


def test_parse_feed_xml_supports_rdf_and_arxiv_rss() -> None:
    biorxiv_rdf = """<?xml version="1.0" encoding="UTF-8"?>
    <rdf:RDF
      xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
      xmlns="http://purl.org/rss/1.0/"
      xmlns:dc="http://purl.org/dc/elements/1.1/"
      xmlns:prism="http://purl.org/rss/1.0/modules/prism/">
      <channel rdf:about="https://www.biorxiv.org">
        <title>bioRxiv Bioinformatics</title>
      </channel>
      <item rdf:about="https://www.biorxiv.org/content/10.1101/2026.12.01.600001v1">
        <title><![CDATA[Boltz-Pro: Co-folding <i>de novo</i> antibody complexes]]></title>
        <link>https://www.biorxiv.org/content/10.1101/2026.12.01.600001v1</link>
        <description>
          <![CDATA[<p>Protein structure prediction with Boltz-1 and ADMET scoring.</p>]]>
        </description>
        <dc:creator>Alice Zhang</dc:creator>
        <dc:creator>Bob Li</dc:creator>
        <dc:identifier>doi:10.1101/2026.12.01.600001</dc:identifier>
        <prism:publicationDate>2026-12-01</prism:publicationDate>
      </item>
    </rdf:RDF>"""

    rdf_entries = parse_feed_xml(biorxiv_rdf)
    assert len(rdf_entries) == 1
    assert rdf_entries[0]["title"] == "Boltz-Pro: Co-folding de novo antibody complexes"
    assert rdf_entries[0]["doi"] == "10.1101/2026.12.01.600001"
    assert rdf_entries[0]["authors"] == "Alice Zhang; Bob Li"
    assert rdf_entries[0]["published"] == "2026-12-01"

    arxiv_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
      <channel>
        <title>q-bio.BM updates on arXiv.org</title>
        <item>
          <title>Retrosynthesis route planning with chemical language models</title>
          <link>https://arxiv.org/abs/2612.01234</link>
          <description>
            arXiv:2612.01234v1 Announce Type: new Abstract: ChemBERTa retrosynthesis model for
            small molecule synthesis.
          </description>
          <pubDate>Tue, 08 Dec 2026 05:00:00 +0000</pubDate>
          <dc:creator>Jane Doe</dc:creator>
        </item>
      </channel>
    </rss>"""

    rss_entries = parse_feed_xml(arxiv_rss)
    assert len(rss_entries) == 1
    assert rss_entries[0]["url"] == "https://arxiv.org/abs/2612.01234"
    assert rss_entries[0]["authors"] == "Jane Doe"


async def test_run_aidd_papers_sync_dedup_isolation_and_idempotency(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    custom_feeds = (
        AiddFeedSpec(
            code="arxiv_qbio",
            name="arXiv q-bio.BM",
            url="https://mock.local/arxiv_qbio.xml",
            source_group="arxiv",
            doc_type=DocType.PREPRINT,
            evidence_tier=EvidenceTier.L3,
            is_preprint=True,
        ),
        AiddFeedSpec(
            code="arxiv_cslg",
            name="arXiv cs.LG",
            url="https://mock.local/arxiv_cslg.xml",
            source_group="arxiv",
            doc_type=DocType.PREPRINT,
            evidence_tier=EvidenceTier.L3,
            is_preprint=True,
        ),
        AiddFeedSpec(
            code="nature_mi",
            name="Nature Machine Intelligence",
            url="https://mock.local/natmi.xml",
            source_group="journal",
            doc_type=DocType.PUBMED,
            evidence_tier=EvidenceTier.L2,
            is_preprint=False,
            is_peer_reviewed=True,
        ),
        AiddFeedSpec(
            code="broken_feed",
            name="Broken Feed",
            url="https://mock.local/broken.xml",
            source_group="journal",
            doc_type=DocType.PUBMED,
            evidence_tier=EvidenceTier.L2,
            is_preprint=False,
            is_peer_reviewed=True,
        ),
    )

    shared_arxiv_item = """
      <item>
        <title>Pocket-conditioned molecular generation for KRAS oncology inhibitors</title>
        <link>https://arxiv.org/abs/2612.01234</link>
        <description>
          arXiv:2612.01234v1 Announce Type: new Abstract: Structure-based drug design and
          binding affinity prediction for KRAS cancer targets on GitHub.
        </description>
        <pubDate>Tue, 08 Dec 2026 05:00:00 +0000</pubDate>
        <dc:creator>Lin Chen</dc:creator>
      </item>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://mock.local/arxiv_qbio.xml":
            return httpx.Response(
                200,
                text=(
                    '<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>'
                    "<title>arXiv</title>"
                    f"{shared_arxiv_item}"
                    "<item><title>Exoplanet transit light curve neural network</title>"
                    "<link>https://arxiv.org/abs/2612.09999</link>"
                    "<description>arXiv:2612.09999v1 Announce Type: new Abstract: "
                    "Exoplanet radial velocity model.</description></item>"
                    "</channel></rss>"
                ),
            )
        if url == "https://mock.local/arxiv_cslg.xml":
            # Same arXiv paper cross-listed in cs.LG + an empty/non-bio ML paper
            return httpx.Response(
                200,
                text=(
                    '<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>'
                    "<title>arXiv cs.LG</title>"
                    f"{shared_arxiv_item}"
                    "<item><title>LLM quantization kernels</title>"
                    "<link>https://arxiv.org/abs/2612.08888</link>"
                    "<description>GPU matrix multiplication optimization.</description></item>"
                    "</channel></rss>"
                ),
            )
        if url == "https://mock.local/natmi.xml":
            return httpx.Response(
                200,
                text="""<?xml version="1.0" encoding="UTF-8"?>
                <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
                         xmlns="http://purl.org/rss/1.0/"
                         xmlns:dc="http://purl.org/dc/elements/1.1/"
                         xmlns:prism="http://purl.org/rss/1.0/modules/prism/">
                  <item rdf:about="https://www.nature.com/articles/s42256-026-0001">
                    <title>ADMET and CYP2D6 toxicity prediction via foundation models</title>
                    <link>https://www.nature.com/articles/s42256-026-0001</link>
                    <description>
                      Drug metabolism and pharmacokinetics benchmark dataset.
                    </description>
                    <prism:doi>10.1038/s42256-026-0001</prism:doi>
                    <prism:publicationDate>2026-12-07</prism:publicationDate>
                  </item>
                </rdf:RDF>""",
            )
        return httpx.Response(503, text="unavailable")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        first = await run_aidd_papers_sync(
            session_factory,
            client,
            feeds=custom_feeds,
            request_delay=0.0,
        )
        assert first.status == SyncStatus.PARTIAL
        assert first.feeds_succeeded == 3
        assert first.feeds_failed == 1
        assert first.total_excluded == 1
        # 2 distinct papers inserted: 1 cross-listed arXiv paper + 1 Nature MI paper
        assert first.total_inserted == 2
        assert first.total_skipped == 1
        assert first.events_created == 2

        # Second run across working feeds must be strictly idempotent
        second = await run_aidd_papers_sync(
            session_factory,
            client,
            feeds=custom_feeds[:3],
            request_delay=0.0,
        )
        assert second.status == SyncStatus.SUCCESS
        assert second.total_inserted == 0
        assert second.events_created == 0

    async with session_factory() as session:
        docs = list((await session.execute(select(EvidenceDoc))).scalars())
        assert len(docs) == 2
        by_ext = {d.external_id: d for d in docs}
        assert "arxiv:2612.01234" in by_ext
        assert "doi:10.1038/s42256-026-0001" in by_ext

        arxiv_doc = by_ext["arxiv:2612.01234"]
        assert arxiv_doc.is_preprint is True
        assert arxiv_doc.evidence_tier == EvidenceTier.L3
        assert arxiv_doc.extra_meta is not None
        assert "aidd_molecule_gen" in arxiv_doc.extra_meta["aidd_subtopics"]
        assert arxiv_doc.extra_meta["aidd_score"] >= 70
        assert "Announce Type:" not in (arxiv_doc.abstract or "")

        events = list((await session.execute(select(RdEvent))).scalars())
        assert len(events) == 2
        assert all(ev.is_ai_pharma for ev in events)
        assert any(ev.severity == EventSeverity.P1 for ev in events)


async def test_sync_rss_feed_retains_non_oncology_aidd_news(
    db_session: AsyncSession,
) -> None:
    xml = """<?xml version="1.0" encoding="UTF-8" ?>
    <rss version="2.0">
      <channel>
        <title>Biotech Wire</title>
        <item>
          <title>Generate:Biomedicines expands generative protein collaboration</title>
          <link>https://mock.local/news/aidd-bd</link>
          <description>Strategic partnership using AI-driven antibody design platform.</description>
          <pubDate>Tue, 08 Dec 2026 09:00:00 GMT</pubDate>
        </item>
        <item>
          <title>Dental clinic software vendor reports Q3 revenue</title>
          <link>https://mock.local/news/noise</link>
          <description>Practice management SaaS revenue update.</description>
          <pubDate>Tue, 08 Dec 2026 08:00:00 GMT</pubDate>
        </item>
      </channel>
    </rss>"""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=xml)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await sync_rss_feed(
            db_session,
            client,
            feed_url="https://mock.local/rss.xml",
            source_name="Biotech Wire",
            evidence_tier=EvidenceTier.L4,
            oncology_only=True,
        )

    assert res.items_parsed == 2
    assert res.matched_oncology == 1
    assert res.created == 1
    doc = (await db_session.execute(select(EvidenceDoc))).scalar_one()
    assert (doc.extra_meta or {}).get("is_ai_pharma") is True
    tags = (doc.extra_meta or {}).get("ai_tags") or []
    assert "ai_bd_deal" in tags
    assert "aidd_protein_design" in tags

    ev = (await db_session.execute(select(RdEvent))).scalar_one()
    assert ev.is_ai_pharma is True
    assert "aidd_protein_design" in ev.ai_tags
