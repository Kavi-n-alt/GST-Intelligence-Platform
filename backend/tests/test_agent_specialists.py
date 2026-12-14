import json
import os
from datetime import date
from decimal import Decimal
from uuid import uuid4

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["LOCAL_LLM_MODEL"] = ""

import pymupdf as fitz
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent_schemas import AgentEvidenceReference, AgentFinding, AgentToolResult
from app.agent_specialists import (
    AgentSpecialistReport,
    DiscrepancyAnalysisAgent,
    GSTValidationAgent,
    InvoiceExtractionAgent,
    ReconciliationAgent,
    ReportGenerationAgent,
)
from app.database import Base
from app.models import Invoice, InvoiceDocument, User


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _tool_result(tool, *, status="succeeded", data=None, evidence=None, summary="ok"):
    return AgentToolResult(
        tool=tool,
        status=status,
        summary=summary,
        data=data or {},
        evidence=evidence or [],
    )


def _user_invoice(db_session):
    user = User(
        id=str(uuid4()),
        full_name="Seller",
        email=f"{uuid4()}@example.com",
        password_hash="not-used",
        role="seller",
    )
    invoice = Invoice(
        id=str(uuid4()),
        invoice_number="GST-AGENT-1",
        invoice_date=date(2026, 11, 25),
        seller_user_id=user.id,
        seller_name="Seller Co",
        seller_gstin="33AAAAA0000A1Z5",
        seller_state="Tamil Nadu",
        customer_name="Buyer Co",
        place_of_supply_state="Tamil Nadu",
        tax_mode="intra",
        taxable_total=Decimal("100.00"),
        cgst_total=Decimal("9.00"),
        sgst_total=Decimal("9.00"),
        igst_total=Decimal("0.00"),
        total_gst=Decimal("18.00"),
        grand_total=Decimal("118.00"),
        status="pending",
        version=1,
        items=[],
    )
    db_session.add_all([user, invoice])
    db_session.flush()
    return user, invoice


def test_extraction_agent_reuses_existing_route_and_mocks_ollama(db_session, monkeypatch):
    from app import ai_extraction, main

    user, invoice = _user_invoice(db_session)
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Seller: Seller Co")
    document_bytes = pdf.tobytes()
    pdf.close()
    document = InvoiceDocument(
        id=str(uuid4()),
        invoice_id=invoice.id,
        uploaded_by_user_id=user.id,
        filename="invoice.pdf",
        content_type="application/pdf",
        category="supporting",
        byte_size=len(document_bytes),
        file_data=document_bytes,
    )
    db_session.add(document)
    db_session.commit()
    before = (
        invoice.invoice_number,
        invoice.grand_total,
        invoice.status,
        invoice.version,
    )
    model_output = {
        "fields": [{
            "field_name": "seller_name",
            "value": "Seller Co",
            "evidence": "Seller: Seller Co",
            "confidence": 0.91,
        }],
        "line_items": [],
    }

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit):
            body = json.dumps({"response": json.dumps(model_output)}).encode()
            return body[:limit]

    requests = []
    monkeypatch.setattr(main, "LOCAL_LLM_MODEL", "fake-test-model")
    monkeypatch.setattr(ai_extraction, "urlopen", lambda request, timeout: (
        requests.append(request) or FakeResponse()
    ))

    output = InvoiceExtractionAgent.run(
        invoice_id=invoice.id,
        document_id=document.id,
        user=user,
        db=db_session,
    )

    db_session.refresh(invoice)
    assert output.specialist == "invoice_extraction"
    assert output.status == "partial"
    assert output.tool_result.data["extraction_method"].endswith("+local_ai")
    assert any(finding.finding_type == "document_extraction" for finding in output.findings)
    assert requests[0].full_url == "http://127.0.0.1:11434/api/generate"
    assert (
        invoice.invoice_number,
        invoice.grand_total,
        invoice.status,
        invoice.version,
    ) == before


def test_extraction_agent_reports_unavailable_ollama_without_invoice_edits(db_session, monkeypatch):
    from app import ai_extraction, main

    user, invoice = _user_invoice(db_session)
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "Seller: Seller Co")
    content = pdf.tobytes()
    pdf.close()
    document = InvoiceDocument(
        invoice_id=invoice.id,
        uploaded_by_user_id=user.id,
        filename="offline.pdf",
        content_type="application/pdf",
        category="supporting",
        byte_size=len(content),
        file_data=content,
    )
    db_session.add(document)
    db_session.commit()
    monkeypatch.setattr(main, "LOCAL_LLM_MODEL", "fake-test-model")

    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(ai_extraction, "urlopen", offline)
    output = InvoiceExtractionAgent.run(
        invoice_id=invoice.id,
        document_id=document.id,
        user=user,
        db=db_session,
    )
    assert output.status == "failed"
    assert output.tool_result.error_code == "model_unavailable"
    assert db_session.query(Invoice).filter_by(id=invoice.id).one().version == 1


def test_gst_validation_agent_uses_deterministic_result_and_evidence(monkeypatch):
    invoice_id = uuid4()
    invoice_ref = AgentEvidenceReference(kind="invoice", reference_id=invoice_id)
    result = _tool_result(
        "validate_invoice_gst",
        status="needs_human",
        data={
            "mismatch_count": 1,
            "summary_mismatches": [{
                "field_name": "grand_total",
                "expected": "118.00",
                "actual": "119.00",
            }],
            "item_mismatches": [],
            "financial_invoice_data_changed": False,
        },
        evidence=[invoice_ref],
    )
    seen = {}

    def fake_invoke(action, **kwargs):
        seen["tool"] = action.tool
        return result

    monkeypatch.setattr("app.agent_specialists.invoke_agent_tool", fake_invoke)
    output = GSTValidationAgent.run(invoice_id=invoice_id, user=object(), db=object())

    assert seen["tool"] == "validate_invoice_gst"
    assert output.status == "needs_human"
    assert output.findings[0].finding_type == "gst_validation"
    assert output.findings[0].evidence[0].field_name == "grand_total"
    assert output.financial_invoice_data_changed is False


def test_reconciliation_agent_requires_explicit_human_approval(monkeypatch):
    invoice_id = uuid4()
    calls = []

    def fake_invoke(action, **kwargs):
        calls.append(kwargs["allow_reference_reconciliation_writes"])
        if not calls[-1]:
            return _tool_result(
                "reconcile_invoice_reference",
                status="needs_human",
                data={"confirmation_required": True},
            )
        return _tool_result(
            "reconcile_invoice_reference",
            status="needs_human",
            data={"findings": [{
                "field_name": "grand_total",
                "expected_value": "118.00",
                "actual_value": "120.00",
                "discrepancy_id": str(uuid4()),
            }]},
            evidence=[AgentEvidenceReference(kind="invoice", reference_id=invoice_id)],
        )

    monkeypatch.setattr("app.agent_specialists.invoke_agent_tool", fake_invoke)
    common = {
        "invoice_id": invoice_id,
        "payload": {"grand_total": "118.00"},
        "user": object(),
        "db": object(),
    }
    gated = ReconciliationAgent.run(**common)
    approved = ReconciliationAgent.run(**common, human_approved=True)

    assert calls == [False, True]
    assert gated.status == "needs_human"
    assert gated.findings == []
    assert approved.findings[0].finding_type == "reference_mismatch"
    assert approved.financial_invoice_data_changed is False


def test_discrepancy_agent_classifies_only_tool_evidence(monkeypatch):
    invoice_id = uuid4()
    discrepancy_id = uuid4()
    result = _tool_result(
        "analyze_discrepancies",
        data={"findings": [{
            "discrepancy_id": str(discrepancy_id),
            "discrepancy_type": "tax_calculation",
            "field_name": "igst_total",
            "status": "open",
            "explanation": "Stored reconciliation values differ.",
        }]},
        evidence=[AgentEvidenceReference(
            kind="discrepancy",
            reference_id=discrepancy_id,
        )],
    )
    monkeypatch.setattr(
        "app.agent_specialists.invoke_agent_tool",
        lambda action, **kwargs: result,
    )

    output = DiscrepancyAnalysisAgent.run(
        invoice_id=invoice_id,
        user=object(),
        db=object(),
        discrepancy_ids=[discrepancy_id],
    )
    assert output.findings[0].finding_type == "gst_validation"
    assert output.findings[0].evidence[0].reference_id == discrepancy_id
    assert "Existing evidence-based explanation" in output.findings[0].facts[-1]


def test_report_generation_emits_json_findings_and_recommendations():
    invoice_id = uuid4()
    evidence = AgentEvidenceReference(kind="invoice", reference_id=invoice_id)
    finding = AgentFinding(
        finding_type="gst_validation",
        severity="high",
        summary="GST total mismatch.",
        facts=["Stored and calculated totals differ."],
        evidence=[evidence],
    )
    result = _tool_result(
        "validate_invoice_gst",
        status="needs_human",
        data={"mismatch_count": 1},
        evidence=[evidence],
    )

    report = ReportGenerationAgent.run(
        invoice_id=invoice_id,
        run_id=uuid4(),
        tool_results=[result],
        findings=[finding],
    )
    serialized = report.model_dump(mode="json")

    assert AgentSpecialistReport.model_validate(serialized) == report
    assert report.status == "needs_human"
    assert report.findings == [finding]
    assert report.recommendations[0].code == "review_gst_mismatches"
    assert report.financial_invoice_data_changed is False


def test_report_generation_omits_findings_without_evidence_and_bounds_inputs():
    invoice_id = uuid4()
    unsupported = AgentFinding(
        finding_type="other",
        severity="info",
        summary="No evidence.",
        facts=[],
        evidence=[],
    )
    report = ReportGenerationAgent.run(
        invoice_id=invoice_id,
        tool_results=[],
        findings=[unsupported],
    )
    assert report.findings == []
    with pytest.raises(ValueError, match="valid UUID"):
        ReportGenerationAgent.run(invoice_id="not-a-uuid", tool_results=[])
    with pytest.raises(ValueError, match="at most eight"):
        ReportGenerationAgent.run(
            invoice_id=invoice_id,
            tool_results=[
                _tool_result("validate_invoice_gst")
                for _ in range(9)
            ],
        )
