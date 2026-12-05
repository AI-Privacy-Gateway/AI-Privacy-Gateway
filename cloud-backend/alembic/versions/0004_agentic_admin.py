"""Agentic admin tables (proposals, anomaly scores, weekly summaries) and the read-only view.

Revision ID: 0004
Revises: 0003

Every table is tenant-scoped: `org_id` is non-null, references organizations, and is indexed.
The tables hold metadata only (entity labels, actions, counts, timestamps); no prompt text,
model transcripts, entity values or vault data may be stored here.

`audit_events_v` is the narrow read-only surface for the insights agent. It omits
`conversation_id` on purpose, so an aggregate query cannot group by a request identifier.
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "copilot_proposals",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("current_action", sa.String(32)),
        sa.Column("proposed_action", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_copilot_proposals_id", "copilot_proposals", ["id"])
    op.create_index("ix_copilot_proposals_org_id", "copilot_proposals", ["org_id"])

    op.create_table(
        "anomaly_scores",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("window_start", sa.DateTime, nullable=False),
        sa.Column("window_end", sa.DateTime, nullable=False),
        sa.Column("score", sa.Float, nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_anomaly_scores_id", "anomaly_scores", ["id"])
    op.create_index("ix_anomaly_scores_org_id", "anomaly_scores", ["org_id"])

    op.create_table(
        "weekly_summaries",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("week_start", sa.Date, nullable=False),
        sa.Column("metrics", sa.JSON, nullable=False),
        sa.Column("narrative", sa.Text),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_weekly_summaries_id", "weekly_summaries", ["id"])
    op.create_index("ix_weekly_summaries_org_id", "weekly_summaries", ["org_id"])
    op.create_index("uq_weekly_summaries_org_week", "weekly_summaries",
                    ["org_id", "week_start"], unique=True)

    op.execute(
        "CREATE VIEW audit_events_v AS "
        "SELECT id, org_id, endpoint_id, event_type, entity_types, entity_count, latency_ms, timestamp "
        "FROM audit_events"
    )


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS audit_events_v")
    op.drop_index("uq_weekly_summaries_org_week", "weekly_summaries")
    op.drop_index("ix_weekly_summaries_org_id", "weekly_summaries")
    op.drop_index("ix_weekly_summaries_id", "weekly_summaries")
    op.drop_table("weekly_summaries")
    op.drop_index("ix_anomaly_scores_org_id", "anomaly_scores")
    op.drop_index("ix_anomaly_scores_id", "anomaly_scores")
    op.drop_table("anomaly_scores")
    op.drop_index("ix_copilot_proposals_org_id", "copilot_proposals")
    op.drop_index("ix_copilot_proposals_id", "copilot_proposals")
    op.drop_table("copilot_proposals")
