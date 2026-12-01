"""Add invoice revision and reconciliation match tables.

Revision ID: 91b5d43ac2e7
Revises: 2628e3d6e999
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "91b5d43ac2e7"
down_revision: Union[str, Sequence[str], None] = "2628e3d6e999"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "invoice_revisions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("invoice_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invoice_id", "version", name="uq_invoice_revision_version"),
    )
    op.create_index(
        "ix_invoice_revisions_invoice_version",
        "invoice_revisions",
        ["invoice_id", "version"],
        unique=False,
    )

    op.create_table(
        "reference_reconciliation_matches",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("reconciliation_id", sa.String(length=36), nullable=False),
        sa.Column("reference_item_number", sa.Integer(), nullable=False),
        sa.Column("invoice_item_id", sa.String(length=36), nullable=True),
        sa.Column("reference_description", sa.String(length=250), nullable=False),
        sa.Column("invoice_description", sa.String(length=250), nullable=False),
        sa.Column("match_method", sa.String(length=32), nullable=False),
        sa.Column("similarity_score", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("human_review_required", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["invoice_item_id"], ["invoice_items.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["reconciliation_id"],
            ["reference_reconciliations.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "reconciliation_id",
            "reference_item_number",
            name="uq_reference_reconciliation_item_match",
        ),
    )
    op.create_index(
        "ix_reference_reconciliation_matches_reconciliation_id",
        "reference_reconciliation_matches",
        ["reconciliation_id"],
        unique=False,
    )


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading removes revision and reconciliation history; use a reviewed backup restore."
    )
