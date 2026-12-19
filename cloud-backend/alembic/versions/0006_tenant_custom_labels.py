"""Add custom_labels JSON column to tenant_configs for GLiNER2 zero-shot labels.

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenant_config",
        sa.Column("custom_labels", sa.Text, nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    with op.batch_alter_table("tenant_config") as batch:
        batch.drop_column("custom_labels")
