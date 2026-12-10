"""add_bilingual_columns_and_fts5

Revision ID: d4f8a2c91e03
Revises: b389b0cb2e72
Create Date: 2026-12-10 17:15:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4f8a2c91e03"
down_revision: str | Sequence[str] | None = "b389b0cb2e72"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _drop_fts_objects() -> None:
    for trg in (
        "drug_ai",
        "drug_ad",
        "drug_au",
        "clinical_trial_ai",
        "clinical_trial_ad",
        "clinical_trial_au",
        "evidence_doc_ai",
        "evidence_doc_ad",
        "evidence_doc_au",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trg};")
    for tbl in ("drug_fts", "clinical_trial_fts", "evidence_doc_fts"):
        op.execute(f"DROP TABLE IF EXISTS {tbl};")


def _create_bilingual_fts_objects() -> None:
    op.execute(
        """
        CREATE VIRTUAL TABLE drug_fts USING fts5(
            canonical_name,
            inn_name,
            zh_name,
            description,
            zh_description,
            content='drug',
            content_rowid='id',
            tokenize='unicode61'
        );
        """
    )
    op.execute(
        """
        CREATE TRIGGER drug_ai AFTER INSERT ON drug BEGIN
            INSERT INTO drug_fts(rowid, canonical_name, inn_name, zh_name, description, zh_description)
            VALUES (
                new.id,
                new.canonical_name,
                coalesce(new.inn_name, ''),
                coalesce(new.zh_name, ''),
                coalesce(new.description, ''),
                coalesce(new.zh_description, '')
            );
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER drug_ad AFTER DELETE ON drug BEGIN
            INSERT INTO drug_fts(drug_fts, rowid, canonical_name, inn_name, zh_name, description, zh_description)
            VALUES (
                'delete',
                old.id,
                old.canonical_name,
                coalesce(old.inn_name, ''),
                coalesce(old.zh_name, ''),
                coalesce(old.description, ''),
                coalesce(old.zh_description, '')
            );
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER drug_au AFTER UPDATE ON drug BEGIN
            INSERT INTO drug_fts(drug_fts, rowid, canonical_name, inn_name, zh_name, description, zh_description)
            VALUES (
                'delete',
                old.id,
                old.canonical_name,
                coalesce(old.inn_name, ''),
                coalesce(old.zh_name, ''),
                coalesce(old.description, ''),
                coalesce(old.zh_description, '')
            );
            INSERT INTO drug_fts(rowid, canonical_name, inn_name, zh_name, description, zh_description)
            VALUES (
                new.id,
                new.canonical_name,
                coalesce(new.inn_name, ''),
                coalesce(new.zh_name, ''),
                coalesce(new.description, ''),
                coalesce(new.zh_description, '')
            );
        END;
        """
    )
    op.execute("INSERT INTO drug_fts(drug_fts) VALUES('rebuild');")

    op.execute(
        """
        CREATE VIRTUAL TABLE clinical_trial_fts USING fts5(
            nct_id,
            brief_title,
            zh_brief_title,
            official_title,
            lead_sponsor_name,
            content='clinical_trial',
            content_rowid='id',
            tokenize='unicode61'
        );
        """
    )
    op.execute(
        """
        CREATE TRIGGER clinical_trial_ai AFTER INSERT ON clinical_trial BEGIN
            INSERT INTO clinical_trial_fts(rowid, nct_id, brief_title, zh_brief_title, official_title, lead_sponsor_name)
            VALUES (
                new.id,
                new.nct_id,
                new.brief_title,
                coalesce(new.zh_brief_title, ''),
                coalesce(new.official_title, ''),
                coalesce(new.lead_sponsor_name, '')
            );
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER clinical_trial_ad AFTER DELETE ON clinical_trial BEGIN
            INSERT INTO clinical_trial_fts(clinical_trial_fts, rowid, nct_id, brief_title, zh_brief_title, official_title, lead_sponsor_name)
            VALUES (
                'delete',
                old.id,
                old.nct_id,
                old.brief_title,
                coalesce(old.zh_brief_title, ''),
                coalesce(old.official_title, ''),
                coalesce(old.lead_sponsor_name, '')
            );
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER clinical_trial_au AFTER UPDATE ON clinical_trial BEGIN
            INSERT INTO clinical_trial_fts(clinical_trial_fts, rowid, nct_id, brief_title, zh_brief_title, official_title, lead_sponsor_name)
            VALUES (
                'delete',
                old.id,
                old.nct_id,
                old.brief_title,
                coalesce(old.zh_brief_title, ''),
                coalesce(old.official_title, ''),
                coalesce(old.lead_sponsor_name, '')
            );
            INSERT INTO clinical_trial_fts(rowid, nct_id, brief_title, zh_brief_title, official_title, lead_sponsor_name)
            VALUES (
                new.id,
                new.nct_id,
                new.brief_title,
                coalesce(new.zh_brief_title, ''),
                coalesce(new.official_title, ''),
                coalesce(new.lead_sponsor_name, '')
            );
        END;
        """
    )
    op.execute("INSERT INTO clinical_trial_fts(clinical_trial_fts) VALUES('rebuild');")

    op.execute(
        """
        CREATE VIRTUAL TABLE evidence_doc_fts USING fts5(
            title,
            en_title,
            zh_title,
            abstract,
            en_summary,
            zh_summary,
            content='evidence_doc',
            content_rowid='id',
            tokenize='unicode61'
        );
        """
    )
    op.execute(
        """
        CREATE TRIGGER evidence_doc_ai AFTER INSERT ON evidence_doc BEGIN
            INSERT INTO evidence_doc_fts(rowid, title, en_title, zh_title, abstract, en_summary, zh_summary)
            VALUES (
                new.id,
                new.title,
                coalesce(new.en_title, ''),
                coalesce(new.zh_title, ''),
                coalesce(new.abstract, ''),
                coalesce(new.en_summary, ''),
                coalesce(new.zh_summary, '')
            );
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER evidence_doc_ad AFTER DELETE ON evidence_doc BEGIN
            INSERT INTO evidence_doc_fts(evidence_doc_fts, rowid, title, en_title, zh_title, abstract, en_summary, zh_summary)
            VALUES (
                'delete',
                old.id,
                old.title,
                coalesce(old.en_title, ''),
                coalesce(old.zh_title, ''),
                coalesce(old.abstract, ''),
                coalesce(old.en_summary, ''),
                coalesce(old.zh_summary, '')
            );
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER evidence_doc_au AFTER UPDATE ON evidence_doc BEGIN
            INSERT INTO evidence_doc_fts(evidence_doc_fts, rowid, title, en_title, zh_title, abstract, en_summary, zh_summary)
            VALUES (
                'delete',
                old.id,
                old.title,
                coalesce(old.en_title, ''),
                coalesce(old.zh_title, ''),
                coalesce(old.abstract, ''),
                coalesce(old.en_summary, ''),
                coalesce(old.zh_summary, '')
            );
            INSERT INTO evidence_doc_fts(rowid, title, en_title, zh_title, abstract, en_summary, zh_summary)
            VALUES (
                new.id,
                new.title,
                coalesce(new.en_title, ''),
                coalesce(new.zh_title, ''),
                coalesce(new.abstract, ''),
                coalesce(new.en_summary, ''),
                coalesce(new.zh_summary, '')
            );
        END;
        """
    )
    op.execute("INSERT INTO evidence_doc_fts(evidence_doc_fts) VALUES('rebuild');")


def _create_original_fts_objects() -> None:
    op.execute(
        """
        CREATE VIRTUAL TABLE drug_fts USING fts5(
            canonical_name,
            inn_name,
            description,
            content='drug',
            content_rowid='id',
            tokenize='unicode61'
        );
        """
    )
    op.execute(
        """
        CREATE TRIGGER drug_ai AFTER INSERT ON drug BEGIN
            INSERT INTO drug_fts(rowid, canonical_name, inn_name, description)
            VALUES (new.id, new.canonical_name, coalesce(new.inn_name, ''), coalesce(new.description, ''));
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER drug_ad AFTER DELETE ON drug BEGIN
            INSERT INTO drug_fts(drug_fts, rowid, canonical_name, inn_name, description)
            VALUES ('delete', old.id, old.canonical_name, coalesce(old.inn_name, ''), coalesce(old.description, ''));
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER drug_au AFTER UPDATE ON drug BEGIN
            INSERT INTO drug_fts(drug_fts, rowid, canonical_name, inn_name, description)
            VALUES ('delete', old.id, old.canonical_name, coalesce(old.inn_name, ''), coalesce(old.description, ''));
            INSERT INTO drug_fts(rowid, canonical_name, inn_name, description)
            VALUES (new.id, new.canonical_name, coalesce(new.inn_name, ''), coalesce(new.description, ''));
        END;
        """
    )
    op.execute("INSERT INTO drug_fts(drug_fts) VALUES('rebuild');")

    op.execute(
        """
        CREATE VIRTUAL TABLE clinical_trial_fts USING fts5(
            nct_id,
            brief_title,
            official_title,
            lead_sponsor_name,
            content='clinical_trial',
            content_rowid='id',
            tokenize='unicode61'
        );
        """
    )
    op.execute(
        """
        CREATE TRIGGER clinical_trial_ai AFTER INSERT ON clinical_trial BEGIN
            INSERT INTO clinical_trial_fts(rowid, nct_id, brief_title, official_title, lead_sponsor_name)
            VALUES (new.id, new.nct_id, new.brief_title, coalesce(new.official_title, ''), coalesce(new.lead_sponsor_name, ''));
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER clinical_trial_ad AFTER DELETE ON clinical_trial BEGIN
            INSERT INTO clinical_trial_fts(clinical_trial_fts, rowid, nct_id, brief_title, official_title, lead_sponsor_name)
            VALUES ('delete', old.id, old.nct_id, old.brief_title, coalesce(old.official_title, ''), coalesce(old.lead_sponsor_name, ''));
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER clinical_trial_au AFTER UPDATE ON clinical_trial BEGIN
            INSERT INTO clinical_trial_fts(clinical_trial_fts, rowid, nct_id, brief_title, official_title, lead_sponsor_name)
            VALUES ('delete', old.id, old.nct_id, old.brief_title, coalesce(old.official_title, ''), coalesce(old.lead_sponsor_name, ''));
            INSERT INTO clinical_trial_fts(rowid, nct_id, brief_title, official_title, lead_sponsor_name)
            VALUES (new.id, new.nct_id, new.brief_title, coalesce(new.official_title, ''), coalesce(new.lead_sponsor_name, ''));
        END;
        """
    )
    op.execute("INSERT INTO clinical_trial_fts(clinical_trial_fts) VALUES('rebuild');")

    op.execute(
        """
        CREATE VIRTUAL TABLE evidence_doc_fts USING fts5(
            title,
            zh_title,
            abstract,
            zh_summary,
            content='evidence_doc',
            content_rowid='id',
            tokenize='unicode61'
        );
        """
    )
    op.execute(
        """
        CREATE TRIGGER evidence_doc_ai AFTER INSERT ON evidence_doc BEGIN
            INSERT INTO evidence_doc_fts(rowid, title, zh_title, abstract, zh_summary)
            VALUES (new.id, new.title, coalesce(new.zh_title, ''), coalesce(new.abstract, ''), coalesce(new.zh_summary, ''));
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER evidence_doc_ad AFTER DELETE ON evidence_doc BEGIN
            INSERT INTO evidence_doc_fts(evidence_doc_fts, rowid, title, zh_title, abstract, zh_summary)
            VALUES ('delete', old.id, old.title, coalesce(old.zh_title, ''), coalesce(old.abstract, ''), coalesce(old.zh_summary, ''));
        END;
        """
    )
    op.execute(
        """
        CREATE TRIGGER evidence_doc_au AFTER UPDATE ON evidence_doc BEGIN
            INSERT INTO evidence_doc_fts(evidence_doc_fts, rowid, title, zh_title, abstract, zh_summary)
            VALUES ('delete', old.id, old.title, coalesce(old.zh_title, ''), coalesce(old.abstract, ''), coalesce(old.zh_summary, ''));
            INSERT INTO evidence_doc_fts(rowid, title, zh_title, abstract, zh_summary)
            VALUES (new.id, new.title, coalesce(new.zh_title, ''), coalesce(new.abstract, ''), coalesce(new.zh_summary, ''));
        END;
        """
    )
    op.execute("INSERT INTO evidence_doc_fts(evidence_doc_fts) VALUES('rebuild');")


def upgrade() -> None:
    """Add nullable bilingual columns and rebuild SQLite FTS5 indexes."""
    op.add_column("drug", sa.Column("zh_name", sa.String(length=255), nullable=True))
    op.add_column("drug", sa.Column("zh_description", sa.Text(), nullable=True))

    op.add_column("clinical_trial", sa.Column("zh_brief_title", sa.Text(), nullable=True))

    op.add_column("regulatory_approval", sa.Column("zh_indication_summary", sa.Text(), nullable=True))

    op.add_column("evidence_doc", sa.Column("en_title", sa.Text(), nullable=True))
    op.add_column("evidence_doc", sa.Column("en_summary", sa.Text(), nullable=True))

    op.add_column("rd_event", sa.Column("en_title", sa.Text(), nullable=True))
    op.add_column("rd_event", sa.Column("en_summary", sa.Text(), nullable=True))

    op.add_column("data_source", sa.Column("en_name", sa.String(length=255), nullable=True))
    op.add_column("data_source", sa.Column("en_category", sa.String(length=128), nullable=True))
    op.add_column("data_source", sa.Column("en_description", sa.Text(), nullable=True))

    if op.get_bind().dialect.name == "sqlite":
        _drop_fts_objects()
        _create_bilingual_fts_objects()


def downgrade() -> None:
    """Restore original FTS5 indexes and remove bilingual columns."""
    if op.get_bind().dialect.name == "sqlite":
        _drop_fts_objects()
        _create_original_fts_objects()

    op.drop_column("data_source", "en_description")
    op.drop_column("data_source", "en_category")
    op.drop_column("data_source", "en_name")

    op.drop_column("rd_event", "en_summary")
    op.drop_column("rd_event", "en_title")

    op.drop_column("evidence_doc", "en_summary")
    op.drop_column("evidence_doc", "en_title")

    op.drop_column("regulatory_approval", "zh_indication_summary")

    op.drop_column("clinical_trial", "zh_brief_title")

    op.drop_column("drug", "zh_description")
    op.drop_column("drug", "zh_name")
