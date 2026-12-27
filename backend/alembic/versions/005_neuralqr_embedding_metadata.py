"""Add NeuralQR embedding metadata columns to qr_generation_jobs and qr_units.

Revision ID: 005_neuralqr_embedding_metadata
Revises: 004_tier_topology_and_sales_caps
Create Date: 2026-12-23 17:18:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "005_neuralqr_embedding_metadata"
down_revision: str | Sequence[str] | None = "004_tier_topology_and_sales_caps"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "qr_generation_jobs",
        sa.Column(
            "embedding_profile",
            sa.Text(),
            server_default=sa.text("'A0'"),
            nullable=False,
        ),
    )
    op.add_column(
        "qr_generation_jobs",
        sa.Column("printer_profile_id", sa.Text(), nullable=True),
    )
    op.add_column(
        "qr_generation_jobs",
        sa.Column("cdp_key_version", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_qr_jobs_embedding_profile",
        "qr_generation_jobs",
        "embedding_profile IN ('A0', 'A1', 'A2')",
    )
    op.add_column(
        "qr_units",
        sa.Column("template_hash", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("qr_units", "template_hash")
    op.drop_constraint("ck_qr_jobs_embedding_profile", "qr_generation_jobs", type_="check")
    op.drop_column("qr_generation_jobs", "cdp_key_version")
    op.drop_column("qr_generation_jobs", "printer_profile_id")
    op.drop_column("qr_generation_jobs", "embedding_profile")
