"""Extend copilot_proposals with multi-change, simulation, deny-terms, provider and decided_at.

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("copilot_proposals", sa.Column("changes_json", sa.Text))
    op.add_column("copilot_proposals", sa.Column("simulation_json", sa.Text))
    op.add_column("copilot_proposals", sa.Column("deny_terms_json", sa.Text))
    op.add_column("copilot_proposals", sa.Column("provider", sa.String(32)))
    op.add_column("copilot_proposals", sa.Column("decided_at", sa.DateTime))


def downgrade() -> None:
    with op.batch_alter_table("copilot_proposals") as batch:
        batch.drop_column("decided_at")
        batch.drop_column("provider")
        batch.drop_column("deny_terms_json")
        batch.drop_column("simulation_json")
        batch.drop_column("changes_json")
