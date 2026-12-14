import json
from dataclasses import dataclass
from typing import Callable
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.agent_schemas import (
    AgentAction,
    AgentEvidenceReference,
    AgentToolResult,
    AnalyzeDiscrepanciesArguments,
    EmptyToolArguments,
    ExtractDocumentArguments,
    ReconcileReferenceArguments,
)
from app.models import Invoice, User


def _bounded_json(data: dict[str, object]) -> dict[str, object]:
    return json.loads(json.dumps(data, ensure_ascii=False, default=str, allow_nan=False))


def _result(
    *,
    tool: str,
    status: str,
    summary: str,
    data: dict[str, object] | None = None,
    evidence: list[AgentEvidenceReference] | None = None,
    side_effects: list[str] | None = None,
    error_code: str | None = None,
) -> AgentToolResult:
    return AgentToolResult(
        tool=tool,
        status=status,
        summary=summary[:500],
        data=_bounded_json(data or {}),
        evidence=evidence or [],
        side_effects=side_effects or [],
        error_code=error_code,
    )


def _invoice_reference(invoice: Invoice) -> AgentEvidenceReference:
    return AgentEvidenceReference(kind="invoice", reference_id=UUID(invoice.id))


def _validate_gst(invoice: Invoice, user: User, db: Session) -> AgentToolResult:
    from app.main import InvoiceCalculationRequest, InvoiceItemInput, calculate, find_owned_invoice

    owned_invoice = find_owned_invoice(db, invoice.id, user)
    request = InvoiceCalculationRequest(
        seller_state=owned_invoice.seller_state,
        place_of_supply_state=owned_invoice.place_of_supply_state,
        tax_mode=owned_invoice.tax_mode,
        items=[
            InvoiceItemInput(
                description=item.description,
                hsn_sac=item.hsn_sac,
                quantity=item.quantity,
                unit_price=item.unit_price,
                discount_amount=item.discount_amount,
                gst_rate=item.gst_rate,
            )
            for item in owned_invoice.items
        ],
    )
    calculated = calculate(request)

    summary_mismatches = []
    for field_name, expected in calculated["summary"].items():
        actual = getattr(owned_invoice, field_name)
        if actual != expected:
            summary_mismatches.append({
                "field_name": field_name,
                "expected": expected,
                "actual": actual,
            })

    item_mismatches = []
    item_fields = {
        "taxable_value": "taxable_value",
        "cgst": "cgst_amount",
        "sgst": "sgst_amount",
        "igst": "igst_amount",
        "total_gst": "total_gst",
        "line_total": "line_total",
    }
    for stored_item, calculated_item in zip(owned_invoice.items, calculated["items"]):
        for calculated_name, stored_name in item_fields.items():
            expected = calculated_item[calculated_name]
            actual = getattr(stored_item, stored_name)
            if actual != expected:
                item_mismatches.append({
                    "item_id": stored_item.id,
                    "field_name": stored_name,
                    "expected": expected,
                    "actual": actual,
                })

    mismatch_count = len(summary_mismatches) + len(item_mismatches)
    status = "needs_human" if mismatch_count else "succeeded"
    evidence = [_invoice_reference(owned_invoice)]
    evidence.extend(
        AgentEvidenceReference(kind="invoice_item", reference_id=UUID(item.id))
        for item in owned_invoice.items
        if any(mismatch["item_id"] == item.id for mismatch in item_mismatches)
    )
    return _result(
        tool="validate_invoice_gst",
        status=status,
        summary=(
            "Stored GST values match the existing Decimal calculation."
            if not mismatch_count
            else f"{mismatch_count} stored GST calculation mismatch(es) require human review."
        ),
        data={
            "summary_mismatches": summary_mismatches,
            "item_mismatches": item_mismatches[:50],
            "mismatch_count": mismatch_count,
            "financial_invoice_data_changed": False,
        },
        evidence=evidence[:50],
    )


def _extract_document(
    invoice_id: str,
    arguments: ExtractDocumentArguments,
    user: User,
    db: Session,
) -> AgentToolResult:
    from app.main import extract_uploaded_document, find_owned_invoice

    invoice = find_owned_invoice(db, invoice_id, user)
    extraction = extract_uploaded_document(
        invoice_id=invoice_id,
        document_id=str(arguments.document_id),
        user=user,
        db=db,
    )

    candidates = []
    for field in extraction["fields"][:10]:
        value = field.get("value")
        if isinstance(value, dict):
            value = {
                str(key)[:80]: str(item_value)[:200]
                for key, item_value in list(value.items())[:10]
            }
        elif value is not None:
            value = str(value)[:300]
        candidates.append({
            "field_name": str(field.get("field_name", ""))[:100],
            "value": value,
            "evidence": str(field.get("evidence", ""))[:300],
            "confidence": field.get("confidence"),
            "confidence_basis": str(field.get("confidence_basis", ""))[:60],
        })

    truncated = len(extraction["fields"]) > len(candidates)
    partial = truncated or bool(extraction["missing_fields"]) or bool(extraction["unsupported_fields"])
    return _result(
        tool="extract_invoice_document",
        status="partial" if partial else "succeeded",
        summary=(
            f"Saved {len(extraction['fields'])} extraction candidate(s); "
            f"{len(extraction['missing_fields'])} required field(s) are missing."
        ),
        data={
            "extraction_id": extraction["id"],
            "document_id": extraction["document_id"],
            "status": extraction["status"],
            "extraction_method": extraction["extraction_method"],
            "candidate_count": len(extraction["fields"]),
            "candidates": candidates,
            "missing_fields": extraction["missing_fields"][:20],
            "unsupported_fields": extraction["unsupported_fields"][:20],
            "result_truncated": truncated,
            "financial_invoice_data_changed": False,
        },
        evidence=[
            _invoice_reference(invoice),
            AgentEvidenceReference(
                kind="document",
                reference_id=arguments.document_id,
            ),
            AgentEvidenceReference(
                kind="extraction",
                reference_id=UUID(extraction["id"]),
            ),
        ],
        side_effects=["document_extraction_saved", "audit_event_saved"],
    )


def _reconcile_reference(
    invoice_id: str,
    arguments: ReconcileReferenceArguments,
    user: User,
    db: Session,
    *,
    allow_reference_reconciliation_writes: bool,
) -> AgentToolResult:
    from app.main import (
        ReferenceInvoiceValues,
        find_owned_invoice,
        reconcile_invoice_reference,
    )

    invoice = find_owned_invoice(db, invoice_id, user)
    if not allow_reference_reconciliation_writes:
        return _result(
            tool="reconcile_invoice_reference",
            status="needs_human",
            summary=(
                "Reference comparison can create findings, discrepancies, verification "
                "records, and change invoice workflow status. Explicit application approval is required."
            ),
            data={
                "confirmation_required": True,
                "financial_invoice_data_changed": False,
            },
            evidence=[_invoice_reference(invoice)],
        )

    payload_data = arguments.payload.model_dump(mode="python", exclude_none=True)
    if payload_data.get("document_id") is not None:
        payload_data["document_id"] = str(payload_data["document_id"])
    payload = ReferenceInvoiceValues.model_validate(payload_data)
    previous_status = invoice.status
    result = reconcile_invoice_reference(
        invoice_id=invoice_id,
        payload=payload,
        user=user,
        db=db,
    )

    findings = result["findings"][:20]
    matches = result["item_matches"][:20]
    evidence = [_invoice_reference(invoice)]
    evidence.extend(
        AgentEvidenceReference(
            kind="discrepancy",
            reference_id=UUID(finding["discrepancy_id"]),
            field_name=finding["field_name"],
        )
        for finding in findings
        if finding.get("discrepancy_id")
    )
    if result.get("reconciliation_id"):
        evidence.append(AgentEvidenceReference(
            kind="reconciliation",
            reference_id=UUID(result["reconciliation_id"]),
        ))

    side_effects = ["reference_reconciliation_saved", "audit_event_saved"]
    if result["new_discrepancies"]:
        side_effects.append("discrepancies_created")
    if result["status"] != previous_status:
        side_effects.append("invoice_status_changed")
    mismatch_count = result["mismatches_found"]
    return _result(
        tool="reconcile_invoice_reference",
        status="needs_human" if mismatch_count else "succeeded",
        summary=(
            f"Compared {result['fields_compared']} reference field(s); "
            f"found {mismatch_count} mismatch(es)."
        ),
        data={
            "reconciliation_id": result["reconciliation_id"],
            "status": result["status"],
            "fields_compared": result["fields_compared"],
            "mismatches_found": mismatch_count,
            "new_discrepancies": result["new_discrepancies"],
            "fuzzy_matching_skipped": result["fuzzy_matching_skipped"],
            "findings": findings,
            "item_matches": matches,
            "result_truncated": (
                len(result["findings"]) > len(findings)
                or len(result["item_matches"]) > len(matches)
            ),
            "financial_invoice_data_changed": False,
        },
        evidence=evidence[:50],
        side_effects=side_effects,
    )


def _analyze_discrepancies(
    invoice_id: str,
    arguments: AnalyzeDiscrepanciesArguments,
    user: User,
    db: Session,
) -> AgentToolResult:
    from app.main import find_owned_invoice, list_discrepancies

    invoice = find_owned_invoice(db, invoice_id, user)
    issue_rows = list_discrepancies(user=user, db=db)
    invoice_issues = [
        issue for issue in issue_rows
        if issue["invoice_id"] == invoice.id
    ]
    requested_ids = {str(issue_id) for issue_id in arguments.discrepancy_ids}
    if requested_ids:
        invoice_issues = [
            issue for issue in invoice_issues
            if issue["id"] in requested_ids
        ]
        if len(invoice_issues) != len(requested_ids):
            return _result(
                tool="analyze_discrepancies",
                status="failed",
                summary="One or more requested discrepancies were not found for this invoice.",
                error_code="not_found",
            )

    selected_issues = invoice_issues[:49]
    findings = [{
        "discrepancy_id": issue["id"],
        "discrepancy_type": issue["discrepancy_type"],
        "field_name": issue["field_name"],
        "status": issue["status"],
        "explanation": issue["explanation"],
    } for issue in selected_issues]
    evidence = [_invoice_reference(invoice)]
    evidence.extend(
        AgentEvidenceReference(
            kind="discrepancy",
            reference_id=UUID(issue["id"]),
        )
        for issue in selected_issues
    )
    return _result(
        tool="analyze_discrepancies",
        status="partial" if len(invoice_issues) > len(selected_issues) else "succeeded",
        summary=f"Analyzed {len(selected_issues)} stored discrepancy record(s).",
        data={
            "findings": findings,
            "total_discrepancies": len(invoice_issues),
            "result_truncated": len(invoice_issues) > len(selected_issues),
            "financial_invoice_data_changed": False,
        },
        evidence=evidence[:50],
    )


@dataclass(frozen=True)
class AgentToolDefinition:
    arguments_schema: type[BaseModel]
    handler: Callable[..., AgentToolResult]
    requires_explicit_approval: bool = False


AGENT_TOOL_REGISTRY = {
    "extract_invoice_document": AgentToolDefinition(
        arguments_schema=ExtractDocumentArguments,
        handler=_extract_document,
    ),
    "validate_invoice_gst": AgentToolDefinition(
        arguments_schema=EmptyToolArguments,
        handler=_validate_gst,
    ),
    "reconcile_invoice_reference": AgentToolDefinition(
        arguments_schema=ReconcileReferenceArguments,
        handler=_reconcile_reference,
        requires_explicit_approval=True,
    ),
    "analyze_discrepancies": AgentToolDefinition(
        arguments_schema=AnalyzeDiscrepanciesArguments,
        handler=_analyze_discrepancies,
    ),
}


def invoke_agent_tool(
    action: AgentAction | dict[str, object],
    *,
    invoice_id: str,
    user: User,
    db: Session,
    allow_reference_reconciliation_writes: bool = False,
) -> AgentToolResult:
    from app.main import find_owned_invoice

    try:
        validated_action = (
            action if isinstance(action, AgentAction) else AgentAction.model_validate(action)
        )
    except ValidationError as error:
        raise ValueError("Invalid agent tool action or arguments.") from error

    invoice = find_owned_invoice(db, invoice_id, user)
    definition = AGENT_TOOL_REGISTRY.get(validated_action.tool)
    if definition is None:
        raise ValueError("Unknown agent tool.")
    if not isinstance(validated_action.arguments, definition.arguments_schema):
        raise ValueError("Invalid arguments for the selected agent tool.")
    try:
        if validated_action.tool == "extract_invoice_document":
            return definition.handler(
                invoice.id,
                validated_action.arguments,
                user,
                db,
            )
        if validated_action.tool == "reconcile_invoice_reference":
            return definition.handler(
                invoice.id,
                validated_action.arguments,
                user,
                db,
                allow_reference_reconciliation_writes=allow_reference_reconciliation_writes,
            )
        return definition.handler(
            invoice,
            user,
            db,
        ) if validated_action.tool == "validate_invoice_gst" else definition.handler(
            invoice.id,
            validated_action.arguments,
            user,
            db,
        )
    except HTTPException as error:
        if error.status_code == 404:
            status = "failed"
            error_code = "not_found"
        elif error.status_code == 503:
            status = "failed"
            error_code = "model_unavailable"
        elif error.status_code in {413, 415}:
            status = "failed"
            error_code = "unsupported_document"
        elif error.status_code == 422:
            status = "failed"
            error_code = "invalid_input"
        else:
            status = "failed"
            error_code = "tool_failed"
        return _result(
            tool=validated_action.tool,
            status=status,
            summary=str(error.detail)[:500],
            data={"http_status": error.status_code},
            error_code=error_code,
        )
    except ValidationError as error:
        return _result(
            tool=validated_action.tool,
            status="failed",
            summary="Stored invoice or reference data failed validation.",
            data={"validation_error_count": len(error.errors())},
            error_code="invalid_input",
        )
