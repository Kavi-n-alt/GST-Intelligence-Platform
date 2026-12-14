import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
    Table,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


invoice_customer_associations = Table(
    "invoice_customer_associations",
    Base.metadata,
    Column(
        "invoice_id",
        ForeignKey("invoices.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "customer_id",
        ForeignKey("customers.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


def generate_uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="seller")  # seller | customer | both
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    businesses: Mapped[list["Business"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan"
    )
    invoice_templates: Mapped[list["InvoiceTemplate"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan"
    )
    notifications: Mapped[list["Notification"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    seller_invoices: Mapped[list["Invoice"]] = relationship(
        back_populates="seller_user", foreign_keys="Invoice.seller_user_id"
    )
    customer_invoices: Mapped[list["Invoice"]] = relationship(
        back_populates="customer_user", foreign_keys="Invoice.customer_user_id"
    )


class Business(Base):
    __tablename__ = "businesses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    business_name: Mapped[str] = mapped_column(String(200), nullable=False)
    gstin: Mapped[str | None] = mapped_column(String(15), unique=True, index=True, nullable=True)
    state: Mapped[str] = mapped_column(String(100), nullable=False)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    owner: Mapped["User"] = relationship(back_populates="businesses")
    invoices: Mapped[list["Invoice"]] = relationship(back_populates="seller_business")
    customers: Mapped[list["Customer"]] = relationship(
        back_populates="business", cascade="all, delete-orphan"
    )


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("business_id", "email", name="uq_business_customer_email"),
        Index("ix_customers_name", "customer_name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    business_id: Mapped[str] = mapped_column(
        ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    customer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    billing_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    shipping_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    business: Mapped["Business"] = relationship(back_populates="customers")
    invoices: Mapped[list["Invoice"]] = relationship(
        secondary=invoice_customer_associations,
        back_populates="saved_customers",
    )


class InvoiceTemplate(Base):
    __tablename__ = "invoice_templates"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "name", name="uq_owner_invoice_template_name"),
        Index("ix_invoice_templates_owner", "owner_user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    seller_state: Mapped[str] = mapped_column(String(100), nullable=False)
    place_of_supply_state: Mapped[str] = mapped_column(String(100), nullable=False)
    items: Mapped[list[dict[str, str | None]]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    owner: Mapped["User"] = relationship(back_populates="invoice_templates")


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("seller_user_id", "invoice_number", name="uq_seller_invoice_number"),
        Index("ix_invoices_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)

    seller_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    seller_business_id: Mapped[str | None] = mapped_column(
        ForeignKey("businesses.id", ondelete="SET NULL"), nullable=True, index=True
    )
    customer_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Snapshot details stored on the invoice
    seller_name: Mapped[str] = mapped_column(String(200), nullable=False)
    seller_gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    seller_state: Mapped[str] = mapped_column(String(100), nullable=False)
    seller_address: Mapped[str | None] = mapped_column(Text, nullable=True)

    customer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    customer_gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    customer_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_address: Mapped[str | None] = mapped_column(Text, nullable=True)

    place_of_supply_state: Mapped[str] = mapped_column(String(100), nullable=False)
    tax_mode: Mapped[str] = mapped_column(String(10), nullable=False)  # intra | inter
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Monetary totals (exact Numeric precision for GST)
    taxable_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    cgst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    sgst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    igst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_gst: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    grand_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))

    # Workflow status: draft | shared | pending | verified | disputed | resolved
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    version: Mapped[int] = mapped_column(default=1, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    seller_business: Mapped["Business | None"] = relationship(back_populates="invoices")
    items: Mapped[list["InvoiceItem"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    shares: Mapped[list["SharedInvoice"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    verifications: Mapped[list["InvoiceVerification"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    discrepancies: Mapped[list["Discrepancy"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    notifications: Mapped[list["Notification"]] = relationship(back_populates="invoice")
    seller_user: Mapped["User | None"] = relationship(
        back_populates="seller_invoices", foreign_keys=[seller_user_id]
    )
    customer_user: Mapped["User | None"] = relationship(
        back_populates="customer_invoices", foreign_keys=[customer_user_id]
    )
    saved_customers: Mapped[list["Customer"]] = relationship(
        secondary=invoice_customer_associations,
        back_populates="invoices",
    )
    documents: Mapped[list["InvoiceDocument"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    reference_reconciliations: Mapped[list["ReferenceReconciliation"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    revisions: Mapped[list["InvoiceRevision"]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceRevision.version",
    )
    payments: Mapped[list["InvoicePayment"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    adjustment_allocations: Mapped[list["AdjustmentNoteAllocation"]] = relationship(
        back_populates="invoice"
    )


class InvoiceRevision(Base):
    __tablename__ = "invoice_revisions"
    __table_args__ = (
        UniqueConstraint("invoice_id", "version", name="uq_invoice_revision_version"),
        Index("ix_invoice_revisions_invoice_version", "invoice_id", "version"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped["Invoice"] = relationship(back_populates="revisions")
    actor_user: Mapped["User | None"] = relationship()


class InvoiceDocument(Base):
    __tablename__ = "invoice_documents"
    __table_args__ = (Index("ix_invoice_documents_invoice_id", "invoice_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    uploaded_by_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped["Invoice"] = relationship(back_populates="documents")
    extractions: Mapped[list["DocumentExtraction"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class DocumentExtraction(Base):
    __tablename__ = "document_extractions"
    __table_args__ = (
        Index("ix_document_extractions_invoice", "invoice_id"),
        Index("ix_document_extractions_document", "document_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    document_id: Mapped[str] = mapped_column(
        ForeignKey("invoice_documents.id", ondelete="CASCADE"), nullable=False
    )
    performed_by_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    extraction_method: Mapped[str] = mapped_column(String(30), nullable=False)
    engine_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    fields: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False)
    missing_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    unsupported_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    document: Mapped["InvoiceDocument"] = relationship(back_populates="extractions")


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_owner_created", "owner_user_id", "created_at"),
        Index("ix_audit_events_invoice_created", "invoice_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    invoice_id: Mapped[str | None] = mapped_column(
        ForeignKey("invoices.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    details: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        Index("ix_agent_runs_owner_created", "owner_user_id", "created_at"),
        Index("ix_agent_runs_invoice_created", "invoice_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    execution_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    state: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    steps: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    evidence_references: Mapped[list[dict[str, object]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    stop_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    final_report: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class InvoiceItem(Base):
    __tablename__ = "invoice_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(String(250), nullable=False)
    hsn_sac: Mapped[str | None] = mapped_column(String(20), nullable=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)

    taxable_value: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    cgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    sgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    igst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    total_gst: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=Decimal("0.00"))
    line_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    invoice: Mapped["Invoice"] = relationship(back_populates="items")


class InvoicePayment(Base):
    __tablename__ = "invoice_payments"
    __table_args__ = (
        Index("ix_invoice_payments_invoice_date", "invoice_id", "paid_on"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    paid_on: Mapped[date] = mapped_column(Date, nullable=False)
    method: Mapped[str] = mapped_column(String(30), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped["Invoice"] = relationship(back_populates="payments")
    owner: Mapped["User"] = relationship(foreign_keys=[owner_user_id])
    created_by: Mapped["User | None"] = relationship(foreign_keys=[created_by_user_id])


class AdjustmentNote(Base):
    __tablename__ = "adjustment_notes"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "note_number", name="uq_owner_adjustment_note_number"),
        Index("ix_adjustment_notes_owner_date", "owner_user_id", "issue_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    owner_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    note_number: Mapped[str] = mapped_column(String(16), nullable=False)
    note_type: Mapped[str] = mapped_column(String(10), nullable=False)
    reason: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="issued")
    tax_reduction_claimed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tax_incidence_passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    annual_return_not_furnished: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    annual_return_filed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    taxable_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    cgst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    sgst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    igst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_gst: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    grand_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    owner: Mapped["User"] = relationship(foreign_keys=[owner_user_id])
    created_by: Mapped["User | None"] = relationship(foreign_keys=[created_by_user_id])
    allocations: Mapped[list["AdjustmentNoteAllocation"]] = relationship(
        back_populates="note", cascade="all, delete-orphan"
    )


class AdjustmentNoteAllocation(Base):
    __tablename__ = "adjustment_note_allocations"
    __table_args__ = (
        UniqueConstraint("note_id", "invoice_id", name="uq_adjustment_note_invoice"),
        Index("ix_adjustment_allocations_invoice", "invoice_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    note_id: Mapped[str] = mapped_column(
        ForeignKey("adjustment_notes.id", ondelete="CASCADE"), nullable=False
    )
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="RESTRICT"), nullable=False
    )
    taxable_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    cgst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    sgst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    igst_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_gst: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    grand_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    note: Mapped["AdjustmentNote"] = relationship(back_populates="allocations")
    invoice: Mapped["Invoice"] = relationship(back_populates="adjustment_allocations")
    lines: Mapped[list["AdjustmentNoteLine"]] = relationship(
        back_populates="allocation", cascade="all, delete-orphan"
    )


class AdjustmentNoteLine(Base):
    __tablename__ = "adjustment_note_lines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    allocation_id: Mapped[str] = mapped_column(
        ForeignKey("adjustment_note_allocations.id", ondelete="CASCADE"), nullable=False
    )
    source_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("invoice_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    description: Mapped[str] = mapped_column(String(250), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    taxable_value: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    cgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    sgst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    igst_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_gst: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    allocation: Mapped["AdjustmentNoteAllocation"] = relationship(back_populates="lines")
    source_item: Mapped["InvoiceItem | None"] = relationship()


class ReferenceReconciliation(Base):
    __tablename__ = "reference_reconciliations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_document_id: Mapped[str | None] = mapped_column(
        ForeignKey("invoice_documents.id", ondelete="SET NULL"), nullable=True
    )
    performed_by_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    source_document_name: Mapped[str] = mapped_column(String(255), nullable=False)
    fields_compared: Mapped[int] = mapped_column(Integer, nullable=False)
    mismatch_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped["Invoice"] = relationship(back_populates="reference_reconciliations")
    findings: Mapped[list["ReferenceReconciliationFinding"]] = relationship(
        back_populates="reconciliation", cascade="all, delete-orphan"
    )
    item_matches: Mapped[list["ReferenceReconciliationMatch"]] = relationship(
        back_populates="reconciliation", cascade="all, delete-orphan"
    )


class ReferenceReconciliationFinding(Base):
    __tablename__ = "reference_reconciliation_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    reconciliation_id: Mapped[str] = mapped_column(
        ForeignKey("reference_reconciliations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    discrepancy_id: Mapped[str | None] = mapped_column(
        ForeignKey("discrepancies.id", ondelete="SET NULL"), nullable=True
    )
    invoice_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("invoice_items.id", ondelete="SET NULL"), nullable=True
    )
    field_name: Mapped[str] = mapped_column(String(100), nullable=False)
    reference_value: Mapped[str] = mapped_column(Text, nullable=False)
    invoice_value: Mapped[str] = mapped_column(Text, nullable=False)
    difference_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    quantity_difference: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    human_review_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    reconciliation: Mapped["ReferenceReconciliation"] = relationship(back_populates="findings")


class ReferenceReconciliationMatch(Base):
    __tablename__ = "reference_reconciliation_matches"
    __table_args__ = (
        UniqueConstraint(
            "reconciliation_id",
            "reference_item_number",
            name="uq_reference_reconciliation_item_match",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    reconciliation_id: Mapped[str] = mapped_column(
        ForeignKey("reference_reconciliations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reference_item_number: Mapped[int] = mapped_column(Integer, nullable=False)
    invoice_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("invoice_items.id", ondelete="SET NULL"), nullable=True
    )
    reference_description: Mapped[str] = mapped_column(String(250), nullable=False)
    invoice_description: Mapped[str] = mapped_column(String(250), nullable=False)
    match_method: Mapped[str] = mapped_column(String(32), nullable=False)
    similarity_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    human_review_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    reconciliation: Mapped["ReferenceReconciliation"] = relationship(back_populates="item_matches")


class SharedInvoice(Base):
    __tablename__ = "shared_invoices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    shared_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    shared_with_email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    share_token: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    viewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped["Invoice"] = relationship(back_populates="shares")
    shared_by_user: Mapped["User | None"] = relationship(foreign_keys=[shared_by_user_id])


class InvoiceVerification(Base):
    __tablename__ = "invoice_verifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    verified_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # verified | discrepancy_found
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    reconciliation_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    invoice: Mapped["Invoice"] = relationship(back_populates="verifications")
    verified_by_user: Mapped["User | None"] = relationship(foreign_keys=[verified_by_user_id])


class Discrepancy(Base):
    __tablename__ = "discrepancies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    invoice_id: Mapped[str] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reported_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    discrepancy_type: Mapped[str] = mapped_column(String(50), nullable=False)
    field_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    expected_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actual_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")  # open | resolved | rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    invoice: Mapped["Invoice"] = relationship(back_populates="discrepancies")
    reported_by_user: Mapped["User | None"] = relationship(foreign_keys=[reported_by_user_id])
    history: Mapped[list["DisputeHistory"]] = relationship(
        back_populates="discrepancy", cascade="all, delete-orphan"
    )


class DisputeHistory(Base):
    __tablename__ = "dispute_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    discrepancy_id: Mapped[str] = mapped_column(
        ForeignKey("discrepancies.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(50), nullable=False)  # reported | seller_updated | resolved | rejected
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    discrepancy: Mapped["Discrepancy"] = relationship(back_populates="history")
    actor_user: Mapped["User | None"] = relationship(foreign_keys=[actor_user_id])


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    invoice_id: Mapped[str | None] = mapped_column(
        ForeignKey("invoices.id", ondelete="CASCADE"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="notifications")
    invoice: Mapped["Invoice | None"] = relationship(back_populates="notifications")