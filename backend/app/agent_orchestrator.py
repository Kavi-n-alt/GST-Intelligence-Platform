from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Literal
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy.orm import Session

from app.agent_schemas import (
    AgentEvidenceReference,
    AgentFinding,
    AgentObservation,
    AgentReferenceValues,
    AgentRunReport,
    AgentRunStatus,
    AgentStopReason,
    AgentToolResult,
)
from app.agent_specialists import (
    AgentRecommendation,
    AgentSpecialistReport,
    DiscrepancyAnalysisAgent,
    GSTValidationAgent,
    InvoiceExtractionAgent,
    ReconciliationAgent,
    ReportGenerationAgent,
    SpecialistOutput,
)
from app.models import AgentRun, Invoice, User


logger = logging.getLogger(__name__)
MAX_SPECIALIST_STEPS = 6
MAX_PLANNER_ATTEMPTS = 2
MAX_PLANNER_RESPONSE_BYTES = 4096
PLANNER_TIMEOUT_SECONDS = 8
LOCAL_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"


SpecialistName = Literal[
    "invoice_extraction",
    "gst_validation",
    "reconciliation",
    "discrepancy_analysis",
]
PlanningMode = Literal["ollama_assisted", "deterministic_fallback", "terminal"]
ExecutionMode = Literal["ollama_assisted", "deterministic_fallback", "mixed"]


class AgentOrchestrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    document_ids: list[UUID] = Field(default_factory=list, max_length=20)
    reference_values: AgentReferenceValues | None = None
    reconciliation_approved: bool = False
    max_steps: int = Field(default=6, ge=1, le=MAX_SPECIALIST_STEPS)

    @model_validator(mode="after")
    def validate_approval_and_documents(self):
        if self.reconciliation_approved and self.reference_values is None:
            raise ValueError("Reference values are required when approving reconciliation.")
        if len(set(self.document_ids)) != len(self.document_ids):
            raise ValueError("Document IDs must be unique.")
        return self


class PlanCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    specialist: SpecialistName
    document_id: UUID | None = None


class SpecialistPlan(PlanCandidate):
    rationale: str = Field(min_length=1, max_length=300)

    @model_validator(mode="after")
    def validate_action_arguments(self):
        if self.specialist == "invoice_extraction" and self.document_id is None:
            raise ValueError("Extraction plans require a selected owned document.")
        if self.specialist != "invoice_extraction" and self.document_id is not None:
            raise ValueError("Only extraction plans may select a document.")
        return self


class OrchestratorStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=1, le=MAX_SPECIALIST_STEPS)
    specialist: Literal[
        "invoice_extraction",
        "gst_validation",
        "reconciliation",
        "discrepancy_analysis",
        "report_generation",
    ]
    document_id: UUID | None = None
    planning_mode: PlanningMode
    rationale: str = Field(min_length=1, max_length=300)
    status: Literal["succeeded", "partial", "needs_human", "failed", "completed"]
    result: SpecialistOutput | OrchestratorFinalReport
    completed_at: datetime

    @model_validator(mode="after")
    def validate_selected_document(self):
        if self.specialist == "invoice_extraction" and self.document_id is None:
            raise ValueError("Extraction steps must record their selected document.")
        if self.specialist != "invoice_extraction" and self.document_id is not None:
            raise ValueError("Only extraction steps may record a document ID.")
        return self


class OrchestratorState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: UUID
    invoice_id: UUID
    status: AgentRunStatus
    stop_reason: AgentStopReason | None = None
    step_count: int = Field(ge=0, le=MAX_SPECIALIST_STEPS)
    execution_mode: ExecutionMode
    observation: AgentObservation
    selected_document_ids: list[UUID] = Field(max_length=20)
    steps: list[OrchestratorStep] = Field(max_length=MAX_SPECIALIST_STEPS)
    planning_fallback_reason: Literal["model_unavailable", "malformed_output"] | None = None


class OrchestratorFinalReport(AgentRunReport):
    execution_mode: ExecutionMode
    recommendations: list[AgentRecommendation] = Field(default_factory=list, max_length=20)


class AgentRunResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    invoice_id: UUID
    status: AgentRunStatus
    execution_mode: ExecutionMode
    step_count: int = Field(ge=0, le=MAX_SPECIALIST_STEPS)
    state: OrchestratorState
    steps: list[OrchestratorStep] = Field(max_length=MAX_SPECIALIST_STEPS)
    evidence_references: list[AgentEvidenceReference] = Field(max_length=300)
    stop_reason: AgentStopReason | None = None
    final_report: OrchestratorFinalReport | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


def parse_specialist_plan(
    model_output: str,
    candidates: list[PlanCandidate],
) -> SpecialistPlan:
    plan = SpecialistPlan.model_validate_json(model_output)
    candidate_keys = {
        (candidate.specialist, candidate.document_id)
        for candidate in candidates
    }
    if (plan.specialist, plan.document_id) not in candidate_keys:
        raise ValueError("Planner selected a specialist action that is not currently available.")
    return plan


def _configured_model() -> str:
    from app.main import LOCAL_LLM_MODEL

    return LOCAL_LLM_MODEL


def _request_model_plan(
    *,
    model: str,
    candidates: list[PlanCandidate],
    state: OrchestratorState,
) -> SpecialistPlan:
    def output_signals(step: OrchestratorStep) -> dict[str, object]:
        if not isinstance(step.result, SpecialistOutput):
            return {"summary": step.result.summary}
        data = step.result.tool_result.data
        signals = {
            "mismatch_count": data.get("mismatch_count"),
            "mismatches_found": data.get("mismatches_found"),
            "candidate_count": data.get("candidate_count"),
            "missing_fields": data.get("missing_fields"),
            "total_discrepancies": data.get("total_discrepancies"),
            "confirmation_required": data.get("confirmation_required"),
        }
        return {
            "summary": step.result.summary,
            "signals": {key: value for key, value in signals.items() if value is not None},
            "finding_types": [finding.finding_type for finding in step.result.findings[:10]],
        }

    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "prompt": json.dumps({
            "task": (
                "Choose exactly one next specialist action for the invoice review. "
                "Use only an action from available_actions. Do not propose tools, code, "
                "URLs, SQL, file paths, financial changes, or extra arguments."
            ),
            "required_output": {
                "specialist": "one available specialist name",
                "document_id": "selected UUID only for invoice_extraction, otherwise null",
                "rationale": "short evidence-aware reason",
            },
            "available_actions": [
                candidate.model_dump(mode="json")
                for candidate in candidates
            ],
            "run_state": {
                "invoice_status": state.observation.invoice_status,
                "invoice_version": state.observation.invoice_version,
                "steps": [{
                    "specialist": step.specialist,
                    "status": step.status,
                    "output": output_signals(step),
                } for step in state.steps],
            },
        }, ensure_ascii=False),
    }
    request = Request(
        LOCAL_OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=PLANNER_TIMEOUT_SECONDS) as response:
        body = response.read(MAX_PLANNER_RESPONSE_BYTES + 1)
    if len(body) > MAX_PLANNER_RESPONSE_BYTES:
        raise ValueError("Planner response exceeded the configured size limit.")
    envelope = json.loads(body)
    if not isinstance(envelope, dict) or not isinstance(envelope.get("response"), str):
        raise ValueError("Planner response envelope is malformed.")
    return parse_specialist_plan(envelope["response"], candidates)


def _remaining_candidates(
    *,
    state: OrchestratorState,
    reference_values: AgentReferenceValues | None,
) -> list[PlanCandidate]:
    candidates: list[PlanCandidate] = []
    completed_documents = {
        str(step.document_id)
        for step in state.steps
        if step.specialist == "invoice_extraction"
        and step.document_id is not None
    }
    for document_id in state.selected_document_ids:
        if str(document_id) not in completed_documents:
            candidates.append(PlanCandidate(
                specialist="invoice_extraction",
                document_id=document_id,
            ))

    completed_specialists = {
        step.specialist
        for step in state.steps
        if step.specialist != "report_generation"
    }
    for specialist in ("gst_validation", "reconciliation", "discrepancy_analysis"):
        if specialist == "reconciliation" and reference_values is None:
            continue
        if specialist == "discrepancy_analysis" and (
            reference_values is not None
            and "reconciliation" not in completed_specialists
        ):
            continue
        if specialist not in completed_specialists:
            candidates.append(PlanCandidate(specialist=specialist))
    return candidates


def _fallback_candidate(
    candidates: list[PlanCandidate],
    state: OrchestratorState,
) -> PlanCandidate:
    gst_has_mismatches = any(
        step.specialist == "gst_validation"
        and isinstance(step.result, SpecialistOutput)
        and bool(step.result.tool_result.data.get("mismatch_count", 0))
        for step in state.steps
    )
    if gst_has_mismatches:
        discrepancy_candidate = next(
            (candidate for candidate in candidates
             if candidate.specialist == "discrepancy_analysis"),
            None,
        )
        if discrepancy_candidate:
            return discrepancy_candidate
    for specialist in (
        "invoice_extraction",
        "gst_validation",
        "reconciliation",
        "discrepancy_analysis",
    ):
        candidate = next(
            (entry for entry in candidates if entry.specialist == specialist),
            None,
        )
        if candidate:
            return candidate
    raise ValueError("No specialist action is currently available.")


def _select_candidate(
    *,
    candidates: list[PlanCandidate],
    state: OrchestratorState,
) -> tuple[PlanCandidate, PlanningMode, str, str | None]:
    model = _configured_model()
    if model:
        for attempt in range(MAX_PLANNER_ATTEMPTS):
            try:
                decision = _request_model_plan(
                    model=model,
                    candidates=candidates,
                    state=state,
                )
                return decision, "ollama_assisted", decision.rationale, None
            except (OSError, TimeoutError, URLError) as error:
                logger.info("Local planner unavailable; using deterministic selection: %s", error)
                return (
                    _fallback_candidate(candidates, state),
                    "deterministic_fallback",
                    "Local planner was unavailable; selected from the current state using the deterministic policy.",
                    "model_unavailable",
                )
            except (json.JSONDecodeError, ValidationError, ValueError) as error:
                logger.warning(
                    "Invalid local planner output on bounded attempt %s: %s",
                    attempt + 1,
                    error,
                )
                if attempt + 1 == MAX_PLANNER_ATTEMPTS:
                    return (
                        _fallback_candidate(candidates, state),
                        "deterministic_fallback",
                        "Planner output was invalid; selected from the current state using the deterministic policy.",
                        "malformed_output",
                    )

    return (
        _fallback_candidate(candidates, state),
        "deterministic_fallback",
        "Local planner is not configured; selected from current state using the deterministic policy.",
        "model_unavailable" if not model else None,
    )


def _specialist_failure(
    candidate: PlanCandidate,
) -> SpecialistOutput:
    tool = {
        "invoice_extraction": "extract_invoice_document",
        "gst_validation": "validate_invoice_gst",
        "reconciliation": "reconcile_invoice_reference",
        "discrepancy_analysis": "analyze_discrepancies",
    }[candidate.specialist]
    logger.exception("Agent specialist %s failed", candidate.specialist)
    result = AgentToolResult(
        tool=tool,
        status="failed",
        summary="Specialist execution failed; consult backend logs for the internal error.",
        error_code="tool_failed",
    )
    return SpecialistOutput(
        specialist=candidate.specialist,
        status="failed",
        summary=result.summary,
        tool_result=result,
    )


def _execute_candidate(
    *,
    candidate: PlanCandidate,
    invoice_id: UUID,
    user: User,
    db: Session,
    reference_values: AgentReferenceValues | None,
    reconciliation_approved: bool,
) -> SpecialistOutput:
    if candidate.specialist == "invoice_extraction":
        if candidate.document_id is None:
            raise ValueError("Extraction candidate is missing its document ID.")
        return InvoiceExtractionAgent.run(
            invoice_id=invoice_id,
            document_id=candidate.document_id,
            user=user,
            db=db,
        )
    if candidate.specialist == "gst_validation":
        return GSTValidationAgent.run(invoice_id=invoice_id, user=user, db=db)
    if candidate.specialist == "reconciliation":
        if reference_values is None:
            raise ValueError("Reference values are required for reconciliation.")
        return ReconciliationAgent.run(
            invoice_id=invoice_id,
            payload=reference_values.model_dump(mode="json", exclude_none=True),
            user=user,
            db=db,
            human_approved=reconciliation_approved,
        )
    if candidate.specialist == "discrepancy_analysis":
        return DiscrepancyAnalysisAgent.run(
            invoice_id=invoice_id,
            user=user,
            db=db,
        )
    raise ValueError("Unknown specialist.")


def _mode_after_decisions(modes: list[PlanningMode]) -> ExecutionMode:
    has_model = "ollama_assisted" in modes
    has_fallback = "deterministic_fallback" in modes
    if has_model and has_fallback:
        return "mixed"
    return "ollama_assisted" if has_model else "deterministic_fallback"


def _serialize_state(state: OrchestratorState) -> dict[str, object]:
    return state.model_dump(mode="json")


def _response(run: AgentRun) -> AgentRunResponse:
    return AgentRunResponse(
        id=UUID(run.id),
        invoice_id=UUID(run.invoice_id),
        status=run.status,
        execution_mode=run.execution_mode,
        step_count=run.step_count,
        state=OrchestratorState.model_validate(run.state),
        steps=[OrchestratorStep.model_validate(step) for step in run.steps],
        evidence_references=[
            AgentEvidenceReference.model_validate(reference)
            for reference in run.evidence_references
        ],
        stop_reason=run.stop_reason,
        final_report=(
            OrchestratorFinalReport.model_validate(run.final_report)
            if run.final_report else None
        ),
        created_at=run.created_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
    )


def run_agent_review(
    *,
    invoice_id: str | UUID,
    request: AgentOrchestrationRequest,
    user: User,
    db: Session,
) -> AgentRunResponse:
    from app.main import find_owned_invoice, record_audit_event

    invoice = find_owned_invoice(db, str(invoice_id), user)
    invoice_uuid = UUID(invoice.id)
    owned_documents = {UUID(document.id): document for document in invoice.documents}
    requested_ids = request.document_ids or list(owned_documents.keys())[:20]
    if any(document_id not in owned_documents for document_id in requested_ids):
        raise HTTPException(status_code=404, detail="One or more invoice documents were not found.")
    if (
        request.reference_values is not None
        and request.reference_values.document_id is not None
        and request.reference_values.document_id not in owned_documents
    ):
        raise HTTPException(status_code=404, detail="Reference document was not found.")

    run_id = uuid4()
    observation = AgentObservation(
        invoice_id=invoice_uuid,
        invoice_version=invoice.version,
        invoice_status=invoice.status,
        summary=(
            f"Observed invoice {invoice.invoice_number} at version {invoice.version}; "
            f"{len(requested_ids)} document(s) are available for extraction."
        ),
        document_ids=requested_ids,
        available_tools=[
            "extract_invoice_document",
            "validate_invoice_gst",
            "reconcile_invoice_reference",
            "analyze_discrepancies",
        ],
        observed_at=datetime.now(timezone.utc),
    )
    state = OrchestratorState(
        run_id=run_id,
        invoice_id=invoice_uuid,
        status="running",
        stop_reason=None,
        step_count=0,
        execution_mode="deterministic_fallback",
        observation=observation,
        selected_document_ids=requested_ids,
        steps=[],
    )
    run = AgentRun(
        id=str(run_id),
        invoice_id=invoice.id,
        owner_user_id=user.id,
        status="running",
        execution_mode="deterministic_fallback",
        step_count=0,
        state=_serialize_state(state),
        steps=[],
        evidence_references=[],
    )
    db.add(run)
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="agent.run.started",
        entity_type="agent_run",
        entity_id=run.id,
        invoice_id=invoice.id,
        details={"max_steps": request.max_steps},
    )
    db.commit()
    db.refresh(run)

    planner_modes: list[PlanningMode] = []
    fallback_reason: Literal["model_unavailable", "malformed_output"] | None = None
    work_budget = max(0, request.max_steps - 1)
    while len(state.steps) < work_budget:
        candidates = _remaining_candidates(
            state=state,
            reference_values=request.reference_values,
        )
        if not candidates:
            break
        candidate, planning_mode, rationale, reason = _select_candidate(
            candidates=candidates,
            state=state,
        )
        planner_modes.append(planning_mode)
        if reason is not None:
            fallback_reason = reason
        try:
            output = _execute_candidate(
                candidate=candidate,
                invoice_id=invoice_uuid,
                user=user,
                db=db,
                reference_values=request.reference_values,
                reconciliation_approved=request.reconciliation_approved,
            )
        except Exception:
            output = _specialist_failure(candidate)

        step = OrchestratorStep(
            index=len(state.steps) + 1,
            specialist=candidate.specialist,
            document_id=candidate.document_id,
            planning_mode=planning_mode,
            rationale=rationale,
            status=output.status,
            result=output,
            completed_at=datetime.now(timezone.utc),
        )
        state.steps.append(step)
        state.step_count = len(state.steps)
        state.execution_mode = _mode_after_decisions(planner_modes)
        state.planning_fallback_reason = fallback_reason
        run.state = _serialize_state(state)
        run.steps = [entry.model_dump(mode="json") for entry in state.steps]
        run.step_count = state.step_count
        run.execution_mode = state.execution_mode
        run.evidence_references = [
            reference.model_dump(mode="json")
            for entry in state.steps
            if isinstance(entry.result, SpecialistOutput)
            for reference in entry.result.tool_result.evidence
        ][:300]
        run.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)

    remaining = _remaining_candidates(state=state, reference_values=request.reference_values)
    step_limit_reached = bool(remaining)
    specialist_outputs = [
        step.result
        for step in state.steps
        if isinstance(step.result, SpecialistOutput)
    ]
    tool_results = [output.tool_result for output in specialist_outputs]
    findings: list[AgentFinding] = [
        finding
        for output in specialist_outputs
        for finding in output.findings
    ][:100]

    try:
        specialist_report = ReportGenerationAgent.run(
            invoice_id=invoice_uuid,
            run_id=run_id,
            tool_results=tool_results,
            findings=findings,
        )
    except Exception:
        logger.exception("Agent report generation failed")
        specialist_report = AgentSpecialistReport(
            run_id=run_id,
            invoice_id=invoice_uuid,
            status="failed",
            summary="Report generation failed; consult backend logs for the internal error.",
            findings=findings,
            tool_results=tool_results,
            financial_invoice_data_changed=False,
            requires_human_review=True,
        )

    has_tool_failure = any(output.status == "failed" for output in specialist_outputs)
    requires_review = any(
        output.status in {"needs_human", "partial"}
        for output in specialist_outputs
    )
    if step_limit_reached:
        stop_reason: AgentStopReason = "step_limit"
        final_status: Literal["completed", "needs_human", "failed"] = "needs_human"
    elif has_tool_failure or specialist_report.status == "failed":
        stop_reason = "tool_error"
        final_status = "failed"
    elif requires_review or specialist_report.status == "needs_human":
        stop_reason = "needs_human_approval"
        final_status = "needs_human"
    else:
        stop_reason = "completed"
        final_status = "completed"

    final_summary = specialist_report.summary
    if step_limit_reached:
        final_summary += " The configured step limit was reached before all available specialists could run."
    final_report = OrchestratorFinalReport(
        run_id=run_id,
        invoice_id=invoice_uuid,
        status=final_status,
        stop_reason=stop_reason,
        summary=final_summary[:2000],
        findings=specialist_report.findings[:100],
        tool_results=specialist_report.tool_results[:8],
        financial_invoice_data_changed=False,
        requires_human_review=True,
        execution_mode=state.execution_mode,
        recommendations=specialist_report.recommendations[:20],
    )
    report_step = OrchestratorStep(
        index=len(state.steps) + 1,
        specialist="report_generation",
        planning_mode="terminal",
        rationale="The report specialist runs once as the bounded terminal step.",
        status=final_status,
        result=final_report,
        completed_at=datetime.now(timezone.utc),
    )
    state.steps.append(report_step)
    state.step_count = len(state.steps)
    state.status = final_status
    state.stop_reason = stop_reason
    run.status = final_status
    run.stop_reason = stop_reason
    run.final_report = final_report.model_dump(mode="json")
    run.state = _serialize_state(state)
    run.steps = [entry.model_dump(mode="json") for entry in state.steps]
    run.step_count = state.step_count
    run.execution_mode = state.execution_mode
    run.completed_at = datetime.now(timezone.utc)
    run.updated_at = run.completed_at
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action=(
            "agent.run.completed"
            if final_status == "completed"
            else "agent.run.needs_human"
            if final_status == "needs_human"
            else "agent.run.failed"
        ),
        entity_type="agent_run",
        entity_id=run.id,
        invoice_id=invoice.id,
        details={
            "status": final_status,
            "execution_mode": state.execution_mode,
            "step_count": state.step_count,
            "stop_reason": stop_reason,
        },
    )
    db.commit()
    db.refresh(run)
    return _response(run)


def get_owned_agent_run(
    *,
    run_id: str | UUID,
    user: User,
    db: Session,
) -> AgentRunResponse:
    from app.main import find_owned_invoice

    try:
        run_uuid = run_id if isinstance(run_id, UUID) else UUID(run_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail="Agent run not found.") from error
    run = (
        db.query(AgentRun)
        .filter(
            AgentRun.id == str(run_uuid),
            AgentRun.owner_user_id == user.id,
        )
        .first()
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Agent run not found.")
    find_owned_invoice(db, run.invoice_id, user)
    return _response(run)
