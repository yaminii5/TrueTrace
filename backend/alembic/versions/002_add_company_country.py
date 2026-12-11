"""Add nullable country column to companies table.

Revision ID: 002_add_company_country
Revises: 001_initial_schema
Create Date: 2026-12-11 09:50:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "002_add_company_country"
down_revision: str | Sequence[str] | None = "001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("country", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("companies", "country")
