"""Plan snapshots: every season-plan prediction is stored and later linked to the actual harvest.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-28
"""

from alembic import op
import sqlalchemy as sa


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "plan_snapshots" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "plan_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=False, index=True),
        sa.Column("season_id", sa.Integer(), sa.ForeignKey("crop_seasons.id"), nullable=True, index=True),
        sa.Column("crop", sa.String(30), nullable=False),
        sa.Column("governorate", sa.String(30), nullable=False),
        sa.Column("is_irrigated", sa.Boolean(), nullable=False),
        sa.Column("planting_date", sa.Date(), nullable=False),
        sa.Column("issued_at", sa.DateTime(), nullable=False),
        sa.Column("processing_version", sa.String(40), nullable=False),
        sa.Column("model_version", sa.String(40), nullable=False),
        sa.Column("weather_source", sa.String(40), nullable=False),
        sa.Column("yield_expected", sa.Float(), nullable=False),
        sa.Column("yield_lo", sa.Float(), nullable=True),
        sa.Column("yield_hi", sa.Float(), nullable=True),
        sa.Column("features", sa.JSON(), nullable=False),
        sa.Column("actual_t_ha", sa.Float(), nullable=True),
        sa.Column("harvest_verified_at", sa.DateTime(), nullable=True),
        sa.Column("label_type", sa.String(30), nullable=True),
        sa.Column("training_eligible", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    if "plan_snapshots" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("plan_snapshots")
