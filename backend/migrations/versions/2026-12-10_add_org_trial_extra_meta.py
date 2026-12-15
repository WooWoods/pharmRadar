"""add_org_trial_extra_meta

Revision ID: e7a1c3f49b12
Revises: d4f8a2c91e03
Create Date: 2026-12-10 20:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7a1c3f49b12"
down_revision: str | Sequence[str] | None = "d4f8a2c91e03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add nullable extra_meta JSON columns to organization and clinical_trial."""
    op.add_column("organization", sa.Column("extra_meta", sa.JSON(), nullable=True))
    op.add_column("clinical_trial", sa.Column("extra_meta", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Drop extra_meta JSON columns from clinical_trial and organization."""
    op.drop_column("clinical_trial", "extra_meta")
    op.drop_column("organization", "extra_meta")
