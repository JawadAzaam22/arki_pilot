from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("crop_seasons")}
    if "seed_quantity" not in cols:
        op.add_column("crop_seasons", sa.Column("seed_quantity", sa.Float(), nullable=True))
    if "seed_unit" not in cols:
        op.add_column("crop_seasons", sa.Column("seed_unit", sa.String(10), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("crop_seasons")}
    if "seed_unit" in cols:
        op.drop_column("crop_seasons", "seed_unit")
    if "seed_quantity" in cols:
        op.drop_column("crop_seasons", "seed_quantity")
