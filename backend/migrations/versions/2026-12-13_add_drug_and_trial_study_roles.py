"""add_drug_and_trial_study_roles

Revision ID: f8b2d4e61a09
Revises: e7a1c3f49b12
Create Date: 2026-12-13 11:15:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f8b2d4e61a09"
down_revision: str | Sequence[str] | None = "e7a1c3f49b12"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add drug_role to drug and study_role to trial_drug."""
    op.add_column(
        "drug",
        sa.Column(
            "drug_role",
            sa.String(length=32),
            nullable=False,
            server_default="INNOVATIVE",
        ),
    )
    op.create_index("ix_drug_drug_role", "drug", ["drug_role"], unique=False)

    op.add_column(
        "trial_drug",
        sa.Column("study_role", sa.String(length=32), nullable=True),
    )
    op.create_index("ix_trial_drug_study_role", "trial_drug", ["study_role"], unique=False)


def downgrade() -> None:
    """Drop study_role from trial_drug and drug_role from drug."""
    op.drop_index("ix_trial_drug_study_role", table_name="trial_drug")
    op.drop_column("trial_drug", "study_role")

    op.drop_index("ix_drug_drug_role", table_name="drug")
    op.drop_column("drug", "drug_role")
