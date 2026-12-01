"""Add immutable invoice payments and GST adjustment-note records.

Revision ID: d4a9c2f71b30
Revises: 91b5d43ac2e7
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4a9c2f71b30"
down_revision: Union[str, Sequence[str], None] = "91b5d43ac2e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "invoice_payments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("invoice_id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("method", sa.String(length=30), nullable=False),
        sa.Column("reference", sa.String(length=120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_invoice_payments_owner_user_id", "invoice_payments", ["owner_user_id"])
    op.create_index("ix_invoice_payments_invoice_date", "invoice_payments", ["invoice_id", "paid_on"])

    op.create_table(
        "adjustment_notes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_user_id", sa.String(length=36), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("note_number", sa.String(length=16), nullable=False),
        sa.Column("note_type", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.String(length=30), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("tax_reduction_claimed", sa.Boolean(), nullable=False),
        sa.Column("tax_incidence_passed", sa.Boolean(), nullable=True),
        sa.Column("annual_return_not_furnished", sa.Boolean(), nullable=True),
        sa.Column("annual_return_filed_on", sa.Date(), nullable=True),
        sa.Column("taxable_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("cgst_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("sgst_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("igst_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("total_gst", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("grand_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_user_id", "note_number", name="uq_owner_adjustment_note_number"),
    )
    op.create_index("ix_adjustment_notes_owner_user_id", "adjustment_notes", ["owner_user_id"])
    op.create_index("ix_adjustment_notes_owner_date", "adjustment_notes", ["owner_user_id", "issue_date"])

    op.create_table(
        "adjustment_note_allocations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("note_id", sa.String(length=36), nullable=False),
        sa.Column("invoice_id", sa.String(length=36), nullable=False),
        sa.Column("taxable_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("cgst_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("sgst_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("igst_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("total_gst", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("grand_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["note_id"], ["adjustment_notes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("note_id", "invoice_id", name="uq_adjustment_note_invoice"),
    )
    op.create_index(
        "ix_adjustment_allocations_invoice",
        "adjustment_note_allocations",
        ["invoice_id"],
    )

    op.create_table(
        "adjustment_note_lines",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("allocation_id", sa.String(length=36), nullable=False),
        sa.Column("source_item_id", sa.String(length=36), nullable=True),
        sa.Column("description", sa.String(length=250), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("discount_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("taxable_value", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("gst_rate", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("cgst_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("sgst_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("igst_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("total_gst", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("line_total", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.ForeignKeyConstraint(
            ["allocation_id"],
            ["adjustment_note_allocations.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["source_item_id"], ["invoice_items.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_adjustment_note_lines_source_item_id", "adjustment_note_lines", ["source_item_id"])


def downgrade() -> None:
    raise RuntimeError(
        "Downgrading removes issued adjustment-note and payment history; use a reviewed backup restore."
    )
