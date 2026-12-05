from alembic import op
import sqlalchemy as sa


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "training_samples" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "training_samples",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id"), nullable=True),
        sa.Column("governorate", sa.String(50), nullable=True),
        sa.Column("features", sa.JSON(), nullable=False),
        sa.Column("label", sa.JSON(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_training_samples_kind", "training_samples", ["kind"])
    op.create_index("ix_training_samples_farm_id", "training_samples", ["farm_id"])


def downgrade() -> None:
    if "training_samples" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("training_samples")
