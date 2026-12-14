from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.agent_schemas import (
    AgentAction,
    AgentEvidenceReference,
    AgentFinding,
    AgentToolResult,
    AnalyzeDiscrepanciesArguments,
    EmptyToolArguments,
    ExtractDocumentArguments,
    ReconcileReferenceArguments,
)
from app.agent_tools import invoke_agent_tool
from app.models import User


SpecialistName = Literal[
    "invoice_extraction",
    "gst_validation",
    "reconciliation",
    "discrepancy_analysis",
]


class SpecialistOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    specialist: SpecialistName
    status: Literal["succeeded", "partial", "needs_human", "failed"]
    summary: str = Field(min_length=1, max_length=500)
    tool_result: AgentToolResult
    findings: list[AgentFinding] = Field(default_factory=list, max_length=50)
    financial_invoice_data_changed: Literal[False] = False


class AgentRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal[
        "review_extracted_fields",
        "review_gst_mismatches",
        "approve_reference_comparison",
        "review_discrepancies",
        "no_action",
    ]
    summary: str = Field(min_length=1, max_length=500)
    evidence: list[AgentEvidenceReference] = Field(default_factory=list, max_length=50)
    requires_human_approval: bool = True


class AgentSpecialistReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: UUID
    invoice_id: UUID
    status: Literal["completed", "needs_human", "failed"]
    summary: str = Field(min_length=1, max_length=2000)
    findings: list[AgentFinding] = Field(default_factory=list, max_length=100)
    recommendations: list[AgentRecommendation] = Field(default_factory=list, max_length=20)
    tool_results: list[AgentToolResult] = Field(default_factory=list, max_length=8)
    financial_invoice_data_changed: Literal[False] = False
    requires_human_review: bool = True


def _validated_uuid(value: str | UUID, field_name: str) -> UUID:
    try:
        return value if isinstance(value, UUID) else UUID(value)
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError(f"{field_name} must be a valid UUID.") from error


def _run_tool(
    *,
    tool: str,
    arguments: BaseModel,
    invoice_id: UUID,
    user: User,
    db: Session,
    human_approved: bool = False,
) -> AgentToolResult:
    action = AgentAction(tool=tool, arguments=arguments)
    return invoke_agent_tool(
        action,
        invoice_id=str(invoice_id),
        user=user,
        db=db,
        allow_reference_reconciliation_writes=human_approved,
    )


def _status(result: AgentToolResult) -> Literal["succeeded", "partial", "needs_human", "failed"]:
    return result.status


def _tool_evidence(
    result: AgentToolResult,
    *,
    kind: str | None = None,
) -> list[AgentEvidenceReference]:
    return [reference for reference in result.evidence if kind is None or reference.kind == kind]


def _gst_findings(result: AgentToolResult) -> list[AgentFinding]:
    findings: list[AgentFinding] = []
    invoice_evidence = _tool_evidence(result, kind="invoice")
    for mismatch in result.data.get("summary_mismatches", []):
        if not isinstance(mismatch, dict):
            continue
        field_name = str(mismatch.get("field_name", "stored total"))[:100]
        findings.append(AgentFinding(
            finding_type="gst_validation",
            severity="high",
            summary=f"Stored GST summary field '{field_name}' differs from the deterministic calculation.",
            facts=[
                f"Calculated value: {str(mismatch.get('expected', 'unavailable'))[:100]}",
                f"Stored value: {str(mismatch.get('actual', 'unavailable'))[:100]}",
            ],
            evidence=[
                reference.model_copy(update={"field_name": field_name})
                for reference in invoice_evidence
            ],
        ))

    item_evidence = _tool_evidence(result, kind="invoice_item")
    for mismatch in result.data.get("item_mismatches", []):
        if not isinstance(mismatch, dict):
            continue
        field_name = str(mismatch.get("field_name", "stored item value"))[:100]
        item_id = mismatch.get("item_id")
        references = [
            reference for reference in item_evidence
            if str(reference.reference_id) == str(item_id)
        ]
        if not references:
            references = item_evidence[:1]
        findings.append(AgentFinding(
            finding_type="gst_validation",
            severity="high",
            summary=f"Stored invoice line-item field '{field_name}' differs from the deterministic calculation.",
            facts=[
                f"Calculated value: {str(mismatch.get('expected', 'unavailable'))[:100]}",
                f"Stored value: {str(mismatch.get('actual', 'unavailable'))[:100]}",
            ],
            evidence=[
                reference.model_copy(update={"field_name": field_name})
                for reference in references
            ],
        ))
    return findings[:50]


def _reconciliation_findings(result: AgentToolResult) -> list[AgentFinding]:
    findings: list[AgentFinding] = []
    invoice_evidence = _tool_evidence(result, kind="invoice")
    discrepancy_evidence = _tool_evidence(result, kind="discrepancy")
    for raw in result.data.get("findings", []):
        if not isinstance(raw, dict):
            continue
        field_name = str(raw.get("field_name") or "reference value")[:100]
        discrepancy_id = raw.get("discrepancy_id")
        evidence = [
            reference for reference in discrepancy_evidence
            if str(reference.reference_id) == str(discrepancy_id)
        ]
        evidence.extend(invoice_evidence[:1])
        facts = [
            f"Stored reconciliation finding type: {str(raw.get('type') or raw.get('finding_type') or 'mismatch')[:100]}",
        ]
        for key in ("expected_value", "actual_value", "message"):
            value = raw.get(key)
            if value is not None:
                facts.append(f"{key.replace('_', ' ').capitalize()}: {str(value)[:300]}")
        findings.append(AgentFinding(
            finding_type="reference_mismatch",
            severity="medium",
            summary=f"Reference comparison reported a mismatch in '{field_name}'.",
            facts=facts,
            evidence=evidence[:50],
        ))
    return findings[:50]


class InvoiceExtractionAgent:
    @staticmethod
    def run(
        *,
        invoice_id: str | UUID,
        document_id: str | UUID,
        user: User,
        db: Session,
    ) -> SpecialistOutput:
        invoice_uuid = _validated_uuid(invoice_id, "invoice_id")
        document_uuid = _validated_uuid(document_id, "document_id")
        result = _run_tool(
            tool="extract_invoice_document",
            arguments=ExtractDocumentArguments(document_id=document_uuid),
            invoice_id=invoice_uuid,
            user=user,
            db=db,
        )
        findings: list[AgentFinding] = []
        extraction_reference = next(
            iter(_tool_evidence(result, kind="extraction")),
            None,
        )
        if result.status != "failed" and extraction_reference is not None:
            candidates = result.data.get("candidates", [])
            for candidate in candidates[:20] if isinstance(candidates, list) else []:
                if not isinstance(candidate, dict):
                    continue
                field_name = str(candidate.get("field_name", ""))[:100]
                evidence_text = candidate.get("evidence")
                if not field_name:
                    continue
                if not isinstance(evidence_text, str) or not evidence_text.strip():
                    findings.append(AgentFinding(
                        finding_type="missing_evidence",
                        severity="low",
                        summary=f"Extracted candidate '{field_name}' has no source-text evidence.",
                        facts=["The extraction record did not include a non-empty evidence excerpt."],
                        evidence=[extraction_reference.model_copy(update={"field_name": field_name})],
                    ))
                    continue
                findings.append(AgentFinding(
                    finding_type="document_extraction",
                    severity="info",
                    summary=f"Evidence-backed candidate extracted for '{field_name}'.",
                    facts=[f"Source excerpt: {evidence_text.strip()[:300]}"],
                    evidence=[extraction_reference.model_copy(update={"field_name": field_name})],
                ))
        return SpecialistOutput(
            specialist="invoice_extraction",
            status=_status(result),
            summary=result.summary,
            tool_result=result,
            findings=findings[:50],
        )


class GSTValidationAgent:
    @staticmethod
    def run(*, invoice_id: str | UUID, user: User, db: Session) -> SpecialistOutput:
        invoice_uuid = _validated_uuid(invoice_id, "invoice_id")
        result = _run_tool(
            tool="validate_invoice_gst",
            arguments=EmptyToolArguments(),
            invoice_id=invoice_uuid,
            user=user,
            db=db,
        )
        return SpecialistOutput(
            specialist="gst_validation",
            status=_status(result),
            summary=result.summary,
            tool_result=result,
            findings=_gst_findings(result),
        )


class ReconciliationAgent:
    @staticmethod
    def run(
        *,
        invoice_id: str | UUID,
        payload: dict[str, object],
        user: User,
        db: Session,
        human_approved: bool = False,
    ) -> SpecialistOutput:
        invoice_uuid = _validated_uuid(invoice_id, "invoice_id")
        arguments = ReconcileReferenceArguments.model_validate({"payload": payload})
        result = _run_tool(
            tool="reconcile_invoice_reference",
            arguments=arguments,
            invoice_id=invoice_uuid,
            user=user,
            db=db,
            human_approved=human_approved,
        )
        findings = (
            _reconciliation_findings(result)
            if human_approved and result.status != "failed"
            else []
        )
        return SpecialistOutput(
            specialist="reconciliation",
            status=_status(result),
            summary=result.summary,
            tool_result=result,
            findings=findings,
        )


class DiscrepancyAnalysisAgent:
    @staticmethod
    def run(
        *,
        invoice_id: str | UUID,
        user: User,
        db: Session,
        discrepancy_ids: list[str | UUID] | None = None,
    ) -> SpecialistOutput:
        invoice_uuid = _validated_uuid(invoice_id, "invoice_id")
        identifiers = [
            _validated_uuid(identifier, "discrepancy_id")
            for identifier in discrepancy_ids or []
        ]
        result = _run_tool(
            tool="analyze_discrepancies",
            arguments=AnalyzeDiscrepanciesArguments(discrepancy_ids=identifiers),
            invoice_id=invoice_uuid,
            user=user,
            db=db,
        )
        findings: list[AgentFinding] = []
        evidence = {
            str(reference.reference_id): reference
            for reference in _tool_evidence(result, kind="discrepancy")
        }
        for row in result.data.get("findings", []):
            if not isinstance(row, dict):
                continue
            discrepancy_id = str(row.get("discrepancy_id", ""))
            reference = evidence.get(discrepancy_id)
            if reference is None:
                continue
            discrepancy_type = str(row.get("discrepancy_type") or "other")[:100]
            field_name = str(row.get("field_name") or "unspecified")[:100]
            explanation = row.get("explanation")
            facts = [
                f"Recorded discrepancy type: {discrepancy_type}",
                f"Recorded field: {field_name}",
                f"Recorded status: {str(row.get('status') or 'unknown')[:50]}",
            ]
            if isinstance(explanation, str) and explanation.strip():
                facts.append(f"Existing evidence-based explanation: {explanation.strip()[:300]}")
            finding_type = (
                "gst_validation"
                if any(term in f"{discrepancy_type} {field_name}".lower() for term in ("gst", "tax", "cgst", "sgst", "igst"))
                else "reference_mismatch"
                if any(term in f"{discrepancy_type} {field_name}".lower() for term in ("reference", "match", "purchase order", "quotation"))
                else "data_quality"
            )
            findings.append(AgentFinding(
                finding_type=finding_type,
                severity="info" if row.get("status") in {"resolved", "rejected"} else "medium",
                summary=f"Stored discrepancy recorded for '{field_name}' ({discrepancy_type}).",
                facts=facts[:20],
                evidence=[reference.model_copy(update={"field_name": field_name})],
            ))
        return SpecialistOutput(
            specialist="discrepancy_analysis",
            status=_status(result),
            summary=result.summary,
            tool_result=result,
            findings=findings[:50],
        )


class ReportGenerationAgent:
    @staticmethod
    def run(
        *,
        invoice_id: str | UUID,
        tool_results: list[AgentToolResult],
        findings: list[AgentFinding] | None = None,
        run_id: str | UUID | None = None,
    ) -> AgentSpecialistReport:
        invoice_uuid = _validated_uuid(invoice_id, "invoice_id")
        run_uuid = _validated_uuid(run_id, "run_id") if run_id is not None else uuid4()
        if len(tool_results) > 8:
            raise ValueError("A specialist report can include at most eight tool results.")

        supported_findings = [
            finding for finding in findings or []
            if finding.evidence
        ][:100]
        recommendations: list[AgentRecommendation] = []
        seen: set[str] = set()

        def recommend(code: str, summary: str, evidence_refs: list[AgentEvidenceReference]) -> None:
            if code not in seen:
                recommendations.append(AgentRecommendation(
                    code=code,
                    summary=summary,
                    evidence=evidence_refs[:50],
                    requires_human_approval=True,
                ))
                seen.add(code)

        for result in tool_results:
            if result.tool == "extract_invoice_document" and result.status in {"partial", "needs_human"}:
                recommend(
                    "review_extracted_fields",
                    "Review extracted candidates and missing fields against the original document before using them.",
                    result.evidence,
                )
            elif result.tool == "validate_invoice_gst" and result.data.get("mismatch_count", 0):
                recommend(
                    "review_gst_mismatches",
                    "Review the deterministic GST mismatches; no invoice values have been changed.",
                    result.evidence,
                )
            elif result.tool == "reconcile_invoice_reference" and result.status == "needs_human":
                recommend(
                    "approve_reference_comparison",
                    "Explicit human approval is required before the existing reference comparison may persist findings or change workflow status.",
                    result.evidence,
                )
            elif result.tool == "analyze_discrepancies" and result.data.get("total_discrepancies", 0):
                recommend(
                    "review_discrepancies",
                    "Review stored discrepancy records and their cited evidence before deciding on resolution.",
                    result.evidence,
                )

        if not recommendations:
            recommend(
                "no_action",
                "No follow-up action was identified from the supplied tool results.",
                [reference for result in tool_results for reference in result.evidence][:50],
            )

        has_failed = any(result.status == "failed" for result in tool_results)
        needs_human = any(result.status == "needs_human" for result in tool_results)
        status: Literal["completed", "needs_human", "failed"] = (
            "failed" if has_failed else "needs_human" if needs_human else "completed"
        )
        return AgentSpecialistReport(
            run_id=run_uuid,
            invoice_id=invoice_uuid,
            status=status,
            summary=(
                f"Compiled {len(supported_findings)} evidence-backed finding(s) from "
                f"{len(tool_results)} supplied tool result(s). No financial invoice data was changed."
            ),
            findings=supported_findings,
            recommendations=recommendations,
            tool_results=tool_results,
            financial_invoice_data_changed=False,
            requires_human_review=True,
        )
