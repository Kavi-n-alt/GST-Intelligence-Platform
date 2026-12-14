import json
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


AgentToolName = Literal[
    "extract_invoice_document",
    "validate_invoice_gst",
    "reconcile_invoice_reference",
    "analyze_discrepancies",
]
AgentRunStatus = Literal["queued", "running", "completed", "needs_human", "failed"]
AgentStopReason = Literal[
    "completed",
    "needs_human_approval",
    "missing_input",
    "step_limit",
    "tool_error",
    "model_unavailable",
    "cancelled",
]


class AgentSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AgentReferenceLineItem(AgentSchema):
    description: str = Field(min_length=1, max_length=250)
    hsn_sac: str | None = Field(default=None, max_length=20)
    quantity: Decimal = Field(gt=Decimal("0"), max_digits=12, decimal_places=3)
    unit_price: Decimal = Field(ge=Decimal("0"), max_digits=14, decimal_places=2)
    discount_amount: Decimal = Field(
        default=Decimal("0"), ge=Decimal("0"), max_digits=14, decimal_places=2
    )
    gst_rate: Decimal = Field(
        ge=Decimal("0"), le=Decimal("100"), max_digits=5, decimal_places=2
    )

    @field_validator("description")
    @classmethod
    def require_description(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Description cannot be empty.")
        return normalized

    @field_validator("hsn_sac")
    @classmethod
    def normalize_hsn(cls, value: str | None) -> str | None:
        return value.strip().upper() if value and value.strip() else None


class AgentReferenceValues(AgentSchema):
    document_id: UUID | None = None
    invoice_number: str | None = Field(default=None, max_length=64)
    invoice_date: date | None = None
    seller_gstin: str | None = Field(default=None, max_length=15)
    customer_name: str | None = Field(default=None, max_length=200)
    customer_gstin: str | None = Field(default=None, max_length=15)
    taxable_total: Decimal | None = Field(
        default=None, ge=Decimal("0"), max_digits=14, decimal_places=2
    )
    cgst_total: Decimal | None = Field(
        default=None, ge=Decimal("0"), max_digits=14, decimal_places=2
    )
    sgst_total: Decimal | None = Field(
        default=None, ge=Decimal("0"), max_digits=14, decimal_places=2
    )
    igst_total: Decimal | None = Field(
        default=None, ge=Decimal("0"), max_digits=14, decimal_places=2
    )
    total_gst: Decimal | None = Field(
        default=None, ge=Decimal("0"), max_digits=14, decimal_places=2
    )
    grand_total: Decimal | None = Field(
        default=None, ge=Decimal("0"), max_digits=14, decimal_places=2
    )
    items: list[AgentReferenceLineItem] | None = Field(default=None, max_length=500)
    amount_tolerance: Decimal = Field(
        default=Decimal("0"), ge=Decimal("0"), max_digits=14, decimal_places=2
    )
    quantity_tolerance: Decimal = Field(
        default=Decimal("0"), ge=Decimal("0"), max_digits=12, decimal_places=3
    )

    @field_validator(
        "taxable_total", "cgst_total", "sgst_total", "igst_total", "total_gst", "grand_total"
    )
    @classmethod
    def require_two_decimal_places(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and value != value.quantize(Decimal("0.01")):
            raise ValueError("Reference money values allow at most two decimal places.")
        return value

    @field_validator("amount_tolerance")
    @classmethod
    def validate_amount_tolerance(cls, value: Decimal) -> Decimal:
        if value != value.quantize(Decimal("0.01")):
            raise ValueError("Amount tolerance allows at most two decimal places.")
        return value

    @field_validator("quantity_tolerance")
    @classmethod
    def validate_quantity_tolerance(cls, value: Decimal) -> Decimal:
        if value != value.quantize(Decimal("0.001")):
            raise ValueError("Quantity tolerance allows at most three decimal places.")
        return value

    @model_validator(mode="after")
    def require_comparable_values(self):
        if not any(
            getattr(self, name) is not None
            for name in (
                "invoice_number",
                "invoice_date",
                "seller_gstin",
                "customer_name",
                "customer_gstin",
                "taxable_total",
                "cgst_total",
                "sgst_total",
                "igst_total",
                "total_gst",
                "grand_total",
            )
        ) and not self.items:
            raise ValueError("Provide at least one reference field or line item.")
        return self


class AgentRunRequest(AgentSchema):
    invoice_id: UUID
    objective: Literal["review_invoice"] = "review_invoice"
    document_ids: list[UUID] = Field(default_factory=list, max_length=20)
    max_steps: int = Field(default=6, ge=1, le=8)


class EmptyToolArguments(AgentSchema):
    pass


class ExtractDocumentArguments(AgentSchema):
    document_id: UUID


class ReconcileReferenceArguments(AgentSchema):
    payload: AgentReferenceValues


class AnalyzeDiscrepanciesArguments(AgentSchema):
    discrepancy_ids: list[UUID] = Field(default_factory=list, max_length=50)


class AgentAction(AgentSchema):
    tool: AgentToolName
    arguments: (
        EmptyToolArguments
        | ExtractDocumentArguments
        | ReconcileReferenceArguments
        | AnalyzeDiscrepanciesArguments
    )

    @model_validator(mode="after")
    def validate_tool_arguments(self):
        expected_arguments = {
            "extract_invoice_document": ExtractDocumentArguments,
            "validate_invoice_gst": EmptyToolArguments,
            "reconcile_invoice_reference": ReconcileReferenceArguments,
            "analyze_discrepancies": AnalyzeDiscrepanciesArguments,
        }[self.tool]
        if not isinstance(self.arguments, expected_arguments):
            raise ValueError(f"Invalid arguments for tool '{self.tool}'.")
        return self


class AgentEvidenceReference(AgentSchema):
    kind: Literal[
        "invoice",
        "document",
        "extraction",
        "invoice_item",
        "reconciliation",
        "discrepancy",
    ]
    reference_id: UUID
    field_name: str | None = Field(default=None, max_length=100)


class AgentObservation(AgentSchema):
    invoice_id: UUID
    invoice_version: int = Field(ge=1)
    invoice_status: Literal["draft", "shared", "pending", "verified", "disputed", "resolved"]
    summary: str = Field(min_length=1, max_length=1000)
    document_ids: list[UUID] = Field(default_factory=list, max_length=20)
    available_tools: list[AgentToolName] = Field(default_factory=list, max_length=4)
    observed_at: datetime


class AgentFinding(AgentSchema):
    finding_type: Literal[
        "gst_validation",
        "reference_mismatch",
        "document_extraction",
        "missing_evidence",
        "data_quality",
        "other",
    ]
    severity: Literal["info", "low", "medium", "high"]
    summary: str = Field(min_length=1, max_length=500)
    facts: list[str] = Field(default_factory=list, max_length=20)
    evidence: list[AgentEvidenceReference] = Field(default_factory=list, max_length=50)
    human_review_required: bool = True

    @field_validator("facts")
    @classmethod
    def bound_fact_lengths(cls, facts: list[str]) -> list[str]:
        if any(not fact.strip() or len(fact) > 500 for fact in facts):
            raise ValueError("Facts must contain 1 to 500 characters.")
        return [fact.strip() for fact in facts]


class AgentToolResult(AgentSchema):
    tool: AgentToolName
    status: Literal["succeeded", "partial", "needs_human", "failed"]
    summary: str = Field(min_length=1, max_length=500)
    data: dict[str, object] = Field(default_factory=dict)
    evidence: list[AgentEvidenceReference] = Field(default_factory=list, max_length=50)
    side_effects: list[
        Literal[
            "document_extraction_saved",
            "audit_event_saved",
            "reference_reconciliation_saved",
            "discrepancies_created",
            "invoice_status_changed",
        ]
    ] = Field(default_factory=list, max_length=5)
    error_code: Literal[
        "invalid_input",
        "not_found",
        "model_unavailable",
        "unsupported_document",
        "tool_failed",
    ] | None = None

    @field_validator("data")
    @classmethod
    def validate_bounded_json_data(cls, data: dict[str, object]) -> dict[str, object]:
        if len(data) > 50:
            raise ValueError("Tool result contains too many fields.")
        encoded = json.dumps(data, ensure_ascii=False, allow_nan=False)
        if len(encoded.encode("utf-8")) > 32_000:
            raise ValueError("Tool result exceeds the 32 KB limit.")
        return data

    @model_validator(mode="after")
    def require_error_code_for_failed_result(self):
        if self.status == "failed" and self.error_code is None:
            raise ValueError("Failed tool results require an error code.")
        if self.status != "failed" and self.error_code is not None:
            raise ValueError("Only failed tool results may include an error code.")
        return self


class AgentRunState(AgentSchema):
    run_id: UUID
    invoice_id: UUID
    status: AgentRunStatus
    stop_reason: AgentStopReason | None = None
    step_count: int = Field(default=0, ge=0, le=8)
    observations: list[AgentObservation] = Field(default_factory=list, max_length=8)
    actions: list[AgentAction] = Field(default_factory=list, max_length=8)
    tool_results: list[AgentToolResult] = Field(default_factory=list, max_length=8)
    findings: list[AgentFinding] = Field(default_factory=list, max_length=100)


class AgentRunReport(AgentSchema):
    run_id: UUID
    invoice_id: UUID
    status: Literal["completed", "needs_human", "failed"]
    stop_reason: AgentStopReason
    summary: str = Field(min_length=1, max_length=2000)
    findings: list[AgentFinding] = Field(default_factory=list, max_length=100)
    tool_results: list[AgentToolResult] = Field(default_factory=list, max_length=8)
    financial_invoice_data_changed: Literal[False] = False
    requires_human_review: bool = True
