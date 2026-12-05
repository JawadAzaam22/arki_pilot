"""Create missing application tables.

Revision ID: 0001
Revises:
Create Date: 2026-11-18
"""

from importlib import import_module

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    from app.db import Base
    import_module("app.models")

    tables = [table for table in Base.metadata.sorted_tables if table.name != "training_samples"]
    Base.metadata.create_all(bind, tables=tables)


def downgrade() -> None:
    pass
