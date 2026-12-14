import json
import os

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["LOCAL_LLM_MODEL"] = ""

import pymupdf as fitz
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agent_orchestrator import (
    AgentOrchestrationRequest,
    PlanCandidate,
    parse_specialist_plan,
)
from app.database import Base, get_db
from app.main import app
from app.models import AgentRun, Invoice, ReferenceReconciliation, User


@pytest.fixture
def api():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=test_engine)
    test_session = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_db():
        db = test_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, test_session
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


def register_user(client, email="agent-run@example.com"):
    response = client.post("/api/v1/auth/register", json={
        "full_name": "Agent Run Seller",
        "email": email,
        "password": "strong-password-123",
    })
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create_invoice(client, headers, number="ORCH-001"):
    response = client.post("/api/v1/invoices", headers=headers, json={
        "invoice_number": number,
        "invoice_date": "2026-11-25",
        "seller_name": "Seller Co",
        "seller_gstin": "33AAAAA0000A1Z5",
        "seller_state": "Tamil Nadu",
        "seller_address": "Seller address",
        "customer_name": "Buyer Co",
        "customer_gstin": None,
        "customer_email": "buyer@example.com",
        "customer_address": "Buyer address",
        "place_of_supply_state": "Tamil Nadu",
        "tax_mode": "intra",
        "items": [{
            "description": "Service",
            "quantity": "2",
            "unit_price": "100.00",
            "gst_rate": "18",
        }],
    })
    assert response.status_code == 201, response.text
    return response.json()


def fake_planner(monkeypatch, decisions):
    from app import main

    monkeypatch.setattr(main, "LOCAL_LLM_MODEL", "fake-planner")
    responses = list(decisions)
    requests = []

    class FakeResponse:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit):
            return self.body[:limit]

    def fake_urlopen(request, timeout):
        requests.append(request)
        decision = responses.pop(0)
        body = json.dumps({"response": json.dumps(decision)}).encode()
        return FakeResponse(body)

    monkeypatch.setattr("app.agent_orchestrator.urlopen", fake_urlopen)
    return requests


def test_multi_specialist_run_persists_report_and_is_retrievable(api, monkeypatch):
    client, test_session = api
    headers = register_user(client)
    invoice = create_invoice(client, headers)
    fake_planner(monkeypatch, [
        {"specialist": "gst_validation", "document_id": None, "rationale": "Check deterministic GST math first."},
        {"specialist": "discrepancy_analysis", "document_id": None, "rationale": "Inspect stored evidence after validation."},
    ])

    started = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=headers,
        json={"max_steps": 6},
    )
    assert started.status_code == 201, started.text
    result = started.json()
    assert result["status"] == "completed"
    assert result["execution_mode"] == "ollama_assisted"
    assert [step["specialist"] for step in result["steps"]] == [
        "gst_validation",
        "discrepancy_analysis",
        "report_generation",
    ]
    assert result["final_report"]["financial_invoice_data_changed"] is False
    assert result["final_report"]["recommendations"]

    fetched = client.get(
        f"/api/v1/agent-runs/{result['id']}",
        headers=headers,
    )
    assert fetched.status_code == 200
    assert fetched.json() == result
    db = test_session()
    try:
        persisted = db.query(AgentRun).filter_by(id=result["id"]).one()
        assert persisted.step_count == 3
        assert persisted.final_report["stop_reason"] == "completed"
        assert persisted.evidence_references
    finally:
        db.close()


def test_planner_selects_next_specialist_dynamically_from_state(api, monkeypatch):
    client, _ = api
    headers = register_user(client)
    invoice = create_invoice(client, headers)
    requests = fake_planner(monkeypatch, [
        {"specialist": "discrepancy_analysis", "document_id": None, "rationale": "Review existing stored discrepancies first."},
        {"specialist": "gst_validation", "document_id": None, "rationale": "Continue with deterministic tax checks."},
    ])

    result = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=headers,
        json={},
    )
    assert result.status_code == 201, result.text
    run = result.json()
    assert [step["specialist"] for step in run["steps"]] == [
        "discrepancy_analysis",
        "gst_validation",
        "report_generation",
    ]
    assert len(requests) == 2
    second_prompt = json.loads(requests[1].data)["prompt"]
    assert "discrepancy_analysis" in second_prompt
    assert "succeeded" in second_prompt


def test_step_limit_reserves_report_step_and_stops_cleanly(api):
    client, _ = api
    headers = register_user(client)
    invoice = create_invoice(client, headers)

    response = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=headers,
        json={"max_steps": 2},
    )
    assert response.status_code == 201, response.text
    result = response.json()
    assert len(result["steps"]) == 2
    assert result["steps"][-1]["specialist"] == "report_generation"
    assert result["status"] == "needs_human"
    assert result["stop_reason"] == "step_limit"
    assert "step limit" in result["final_report"]["summary"].lower()


def test_invalid_or_unknown_planner_specialist_is_rejected():
    candidates = [PlanCandidate(specialist="gst_validation")]
    with pytest.raises(ValueError, match="not currently available"):
        parse_specialist_plan(
            json.dumps({
                "specialist": "reconciliation",
                "document_id": None,
                "rationale": "Not permitted now.",
            }),
            candidates,
        )
    with pytest.raises(ValidationError):
        parse_specialist_plan(
            '{"specialist":"shell","document_id":null,"rationale":"invalid"}',
            candidates,
        )


def test_ollama_unavailable_uses_deterministic_fallback(api, monkeypatch):
    client, _ = api
    headers = register_user(client)
    invoice = create_invoice(client, headers)
    from app import main

    monkeypatch.setattr(main, "LOCAL_LLM_MODEL", "offline-model")

    def unavailable(*args, **kwargs):
        raise OSError("Ollama is unavailable")

    monkeypatch.setattr("app.agent_orchestrator.urlopen", unavailable)
    response = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=headers,
        json={},
    )
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["execution_mode"] == "deterministic_fallback"
    assert result["state"]["planning_fallback_reason"] == "model_unavailable"
    assert all(step["planning_mode"] != "ollama_assisted" for step in result["steps"])
    assert result["status"] == "completed"


def test_malformed_planner_response_retries_once_then_falls_back(api, monkeypatch):
    client, _ = api
    headers = register_user(client)
    invoice = create_invoice(client, headers)
    from app import main

    monkeypatch.setattr(main, "LOCAL_LLM_MODEL", "malformed-model")
    calls = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit):
            return b'{"response":"not json"}'

    def malformed(request, timeout):
        calls.append(request)
        return FakeResponse()

    monkeypatch.setattr("app.agent_orchestrator.urlopen", malformed)
    response = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=headers,
        json={},
    )
    assert response.status_code == 201, response.text
    assert len(calls) == 4
    assert response.json()["state"]["planning_fallback_reason"] == "malformed_output"
    assert response.json()["execution_mode"] == "deterministic_fallback"


def test_tool_failure_is_recorded_and_reported(api, monkeypatch):
    client, _ = api
    headers = register_user(client)
    invoice = create_invoice(client, headers)

    def fail(*args, **kwargs):
        raise RuntimeError("internal test failure")

    monkeypatch.setattr(
        "app.agent_orchestrator.GSTValidationAgent.run",
        staticmethod(fail),
    )
    response = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=headers,
        json={},
    )
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["status"] == "failed"
    assert result["stop_reason"] == "tool_error"
    assert result["steps"][0]["result"]["tool_result"]["error_code"] == "tool_failed"
    assert "internal test failure" not in json.dumps(result)


def test_failed_extraction_is_not_retried_for_same_document(api, monkeypatch):
    client, _ = api
    headers = register_user(client)
    invoice = create_invoice(client, headers)
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "Seller: Seller Co")
    content = pdf.tobytes()
    pdf.close()
    uploaded = client.post(
        f"/api/v1/invoices/{invoice['id']}/documents",
        headers=headers,
        data={"category": "supporting"},
        files={"file": ("unavailable.pdf", content, "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    from app import main

    monkeypatch.setattr(main, "LOCAL_LLM_MODEL", "")
    calls = []

    def failed_extraction(**kwargs):
        calls.append(kwargs["document_id"])
        raise RuntimeError("extraction test failure")

    monkeypatch.setattr(
        "app.agent_orchestrator.InvoiceExtractionAgent.run",
        staticmethod(failed_extraction),
    )
    response = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=headers,
        json={"document_ids": [uploaded.json()["id"]]},
    )
    assert response.status_code == 201, response.text
    result = response.json()
    extraction_steps = [
        step for step in result["steps"]
        if step["specialist"] == "invoice_extraction"
    ]
    assert len(extraction_steps) == 1
    assert [str(document_id) for document_id in calls] == [uploaded.json()["id"]]


def test_reconciliation_requires_explicit_request_approval(api):
    client, test_session = api
    headers = register_user(client)
    invoice = create_invoice(client, headers, "ORCH-APPROVAL-1")
    body = {"reference_values": {"grand_total": "236.00"}}

    denied = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=headers,
        json=body,
    )
    assert denied.status_code == 201, denied.text
    denied_run = denied.json()
    reconciliation = next(
        step for step in denied_run["steps"]
        if step["specialist"] == "reconciliation"
    )
    assert reconciliation["status"] == "needs_human"
    db = test_session()
    try:
        assert db.query(ReferenceReconciliation).filter_by(
            invoice_id=invoice["id"]
        ).count() == 0
    finally:
        db.close()

    approved_invoice = create_invoice(client, headers, "ORCH-APPROVAL-2")
    approved = client.post(
        f"/api/v1/invoices/{approved_invoice['id']}/agent-runs",
        headers=headers,
        json={
            "reference_values": {"grand_total": "236.00"},
            "reconciliation_approved": True,
        },
    )
    assert approved.status_code == 201, approved.text
    approved_result = next(
        step for step in approved.json()["steps"]
        if step["specialist"] == "reconciliation"
    )
    assert approved_result["status"] == "succeeded"
    db = test_session()
    try:
        assert db.query(ReferenceReconciliation).filter_by(
            invoice_id=approved_invoice["id"]
        ).count() == 1
    finally:
        db.close()


def test_run_and_invoice_ownership_isolation(api):
    client, _ = api
    owner_headers = register_user(client, "agent-owner@example.com")
    other_headers = register_user(client, "agent-outsider@example.com")
    invoice = create_invoice(client, owner_headers, "ORCH-OWNER-1")

    denied_start = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=other_headers,
        json={},
    )
    assert denied_start.status_code == 404

    started = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=owner_headers,
        json={},
    )
    assert started.status_code == 201, started.text
    denied_read = client.get(
        f"/api/v1/agent-runs/{started.json()['id']}",
        headers=other_headers,
    )
    assert denied_read.status_code == 404


def test_request_validation_and_extraction_are_bounded(api):
    client, _ = api
    headers = register_user(client)
    invoice = create_invoice(client, headers)
    invalid_limits = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=headers,
        json={"max_steps": 7},
    )
    assert invalid_limits.status_code == 422
    with pytest.raises(ValueError):
        AgentOrchestrationRequest(
            reconciliation_approved=True,
        )

    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "Seller: Seller Co")
    content = pdf.tobytes()
    pdf.close()
    uploaded = client.post(
        f"/api/v1/invoices/{invoice['id']}/documents",
        headers=headers,
        data={"category": "purchase_order"},
        files={"file": ("purchase-order.pdf", content, "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    extracted = client.post(
        f"/api/v1/invoices/{invoice['id']}/agent-runs",
        headers=headers,
        json={"document_ids": [uploaded.json()["id"]]},
    )
    assert extracted.status_code == 201, extracted.text
    run = extracted.json()
    assert any(step["specialist"] == "invoice_extraction" for step in run["steps"])
    assert run["final_report"]["financial_invoice_data_changed"] is False
