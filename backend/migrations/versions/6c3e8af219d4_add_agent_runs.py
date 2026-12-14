"""Persist bounded agent orchestration runs.

Revision ID: 6c3e8af219d4
Revises: d4a9c2f71b30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "6c3e8af219d4"
down_revision: Union[str, Sequence[str], None] = "d4a9c2f71b30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("invoice_id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("execution_mode", sa.String(length=30), nullable=False),
        sa.Column("step_count", sa.Integer(), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("evidence_references", sa.JSON(), nullable=False),
        sa.Column("stop_reason", sa.String(length=40), nullable=True),
        sa.Column("final_report", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_runs_owner_created",
        "agent_runs",
        ["owner_user_id", "created_at"],
    )
    op.create_index(
        "ix_agent_runs_invoice_created",
        "agent_runs",
        ["invoice_id", "created_at"],
    )


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading removes persisted agent run reports; use a reviewed backup restore."
    )
