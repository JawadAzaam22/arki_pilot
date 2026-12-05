"""Add special soil feature notes to farms.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-19
"""

from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "farms" in inspector.get_table_names() and "soil_notes" not in {
        column["name"] for column in inspector.get_columns("farms")
    }:
        op.add_column("farms", sa.Column("soil_notes", sa.String(length=120), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "farms" in inspector.get_table_names() and "soil_notes" in {
        column["name"] for column in inspector.get_columns("farms")
    }:
        op.drop_column("farms", "soil_notes")
