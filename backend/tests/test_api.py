import os
import json
from io import BytesIO

os.environ["DATABASE_URL"] = "sqlite://"
os.environ["LOCAL_LLM_MODEL"] = ""

from decimal import Decimal

import pymupdf as fitz
import pytest
import pytesseract
from PIL import Image
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app, security_configuration
from app.models import Invoice, InvoiceItem, User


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


def invoice_payload(number="GST-001", **updates):
    payload = {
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
    }
    payload.update(updates)
    return payload


def register_user(client, email="seller@example.com"):
    response = client.post("/api/v1/auth/register", json={
        "full_name": "Seller User",
        "email": email,
        "password": "strong-password-123",
    })
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create_invoice(client, headers, number="GST-001"):
    response = client.post(
        "/api/v1/invoices",
        headers=headers,
        json=invoice_payload(number),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_production_security_configuration_requires_stable_secret_and_https_origins():
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        security_configuration("production", None, "https://app.example.com")
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        security_configuration("production", "s" * 40, None)
    with pytest.raises(RuntimeError, match="HTTPS"):
        security_configuration("production", "s" * 40, "http://app.example.com")

    secret, origins = security_configuration(
        "production",
        "s" * 40,
        "https://app.example.com,https://admin.example.com",
    )
    assert secret == "s" * 40
    assert origins == ["https://app.example.com", "https://admin.example.com"]


def test_decimal_gst_calculation_and_mode_validation(api):
    client, _ = api
    response = client.post("/api/v1/invoices/calculate", json={
        "seller_state": "Tamil Nadu",
        "place_of_supply_state": "Tamil Nadu",
        "tax_mode": "intra",
        "items": [{"description": "Taxable", "quantity": "1", "unit_price": "0.05", "gst_rate": "18"}],
    })
    assert response.status_code == 200
    assert response.json()["summary"] == {
        "taxable_total": 0.05,
        "cgst_total": 0.01,
        "sgst_total": 0.0,
        "igst_total": 0.0,
        "total_gst": 0.01,
        "grand_total": 0.06,
    }
    invalid_mode = client.post("/api/v1/invoices/calculate", json={
        "seller_state": "Tamil Nadu",
        "place_of_supply_state": "Karnataka",
        "tax_mode": "intra",
        "items": [{"description": "Taxable", "quantity": "1", "unit_price": "10", "gst_rate": "18"}],
    })
    assert invalid_mode.status_code == 422


def test_invoice_persistence_and_full_retrieval(api):
    client, _ = api
    headers = register_user(client)
    created = create_invoice(client, headers)
    listing = client.get("/api/v1/invoices", headers=headers)
    assert listing.status_code == 200
    assert listing.json()[0]["id"] == created["id"]
    details = client.get(f"/api/v1/invoices/{created['id']}", headers=headers)
    assert details.status_code == 200
    assert len(details.json()["items"]) == 1
    assert details.json()["summary"]["grand_total"] == 236.0
    assert details.json()["items"][0]["cgst_amount"] == 18.0
    pdf = client.get(f"/api/v1/invoices/{created['id']}/pdf", headers=headers)
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-")
    assert "attachment;" in pdf.headers["content-disposition"]
    assert client.get(f"/api/v1/invoices/{created['id']}/pdf").status_code == 401
    upload = client.post(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
        data={"category": "quotation"},
        files={"file": ("quote.pdf", b"%PDF-1.4 reference", "application/pdf")},
    )
    assert upload.status_code == 201
    document = upload.json()
    assert document["category"] == "quotation"
    assert document["byte_size"] == len(b"%PDF-1.4 reference")
    listed = client.get(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
    )
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == document["id"]
    downloaded = client.get(
        f"/api/v1/invoices/{created['id']}/documents/{document['id']}",
        headers=headers,
    )
    assert downloaded.status_code == 200
    assert downloaded.content == b"%PDF-1.4 reference"
    other_headers = register_user(client, "document-reader@example.com")
    assert client.get(
        f"/api/v1/invoices/{created['id']}/documents/{document['id']}",
        headers=other_headers,
    ).status_code == 404
    wrong_signature = client.post(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
        files={"file": ("invalid.pdf", b"not a pdf", "application/pdf")},
    )
    assert wrong_signature.status_code == 415
    oversized = client.post(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
        files={"file": ("large.pdf", b"%PDF-" + b"x" * (10 * 1024 * 1024), "application/pdf")},
    )
    assert oversized.status_code == 413


def test_adjustment_note_allocations_payments_and_immutability(api):
    client, _ = api
    headers = register_user(client)
    first = create_invoice(client, headers, "GST-ADJ-001")
    second = create_invoice(client, headers, "GST-ADJ-002")
    first_details = client.get(f"/api/v1/invoices/{first['id']}", headers=headers).json()
    second_details = client.get(f"/api/v1/invoices/{second['id']}", headers=headers).json()

    note = client.post("/api/v1/adjustment-notes", headers=headers, json={
        "note_number": "CN-2026-001",
        "note_type": "credit",
        "reason": "goods_returned",
        "description": "One unit returned against each invoice.",
        "issue_date": "2026-11-26",
        "allocations": [
            {
                "invoice_id": first["id"],
                "lines": [{
                    "source_item_id": first_details["items"][0]["id"],
                    "quantity": "1",
                    "unit_price": "100.00",
                    "discount_amount": "0.00",
                    "taxable_value": "100.00",
                }],
            },
            {
                "invoice_id": second["id"],
                "lines": [{
                    "source_item_id": second_details["items"][0]["id"],
                    "quantity": "1",
                    "unit_price": "100.00",
                    "discount_amount": "0.00",
                    "taxable_value": "100.00",
                }],
            },
        ],
    })
    assert note.status_code == 201, note.text
    assert note.json()["summary"]["grand_total"] == 236.0
    assert len(note.json()["allocations"]) == 2
    assert all(allocation["cgst_total"] == 9.0 for allocation in note.json()["allocations"])
    note_pdf = client.get(
        f"/api/v1/adjustment-notes/{note.json()['id']}/pdf",
        headers=headers,
    )
    assert note_pdf.status_code == 200
    assert note_pdf.headers["content-type"] == "application/pdf"
    assert note_pdf.content.startswith(b"%PDF-")

    payment = client.post(
        f"/api/v1/invoices/{first['id']}/payments",
        headers=headers,
        json={
            "amount": "50.00",
            "paid_on": "2026-11-27",
            "method": "bank_transfer",
            "reference": "BANK-001",
        },
    )
    assert payment.status_code == 201, payment.text
    details = client.get(f"/api/v1/invoices/{first['id']}", headers=headers).json()
    assert details["summary"]["grand_total"] == 236.0
    assert details["accounting"] == {
        "original_total": 236.0,
        "credit_notes_total": 118.0,
        "debit_notes_total": 0.0,
        "adjusted_total": 118.0,
        "payments_total": 50.0,
        "outstanding_balance": 68.0,
        "payment_status": "partial",
        "adjustment_status": "adjusted",
        "payments": details["accounting"]["payments"],
        "adjustments": details["accounting"]["adjustments"],
    }

    second_payment = client.post(
        f"/api/v1/invoices/{first['id']}/payments",
        headers=headers,
        json={"amount": "68.00", "paid_on": "2026-11-28", "method": "upi"},
    )
    assert second_payment.status_code == 201
    paid_details = client.get(f"/api/v1/invoices/{first['id']}", headers=headers).json()
    assert paid_details["accounting"]["outstanding_balance"] == 0.0
    assert paid_details["accounting"]["payment_status"] == "paid"
    assert len(client.get(
        f"/api/v1/invoices/{first['id']}/payments",
        headers=headers,
    ).json()) == 2

    duplicate_credit = client.post("/api/v1/adjustment-notes", headers=headers, json={
        "note_number": "CN-2026-002",
        "note_type": "credit",
        "reason": "goods_returned",
        "description": "Would exceed the remaining source line.",
        "issue_date": "2026-11-29",
        "allocations": [{
            "invoice_id": first["id"],
            "lines": [{
                "source_item_id": first_details["items"][0]["id"],
                "quantity": "2",
                "unit_price": "100.00",
                "discount_amount": "0.00",
                "taxable_value": "200.00",
            }],
        }],
    })
    assert duplicate_credit.status_code == 409

    revision = client.put(
        f"/api/v1/invoices/{first['id']}",
        headers=headers,
        json={
            **invoice_payload("GST-ADJ-001"),
            "expected_version": 1,
            "revision_reason": "Must remain immutable after accounting activity.",
        },
    )
    assert revision.status_code == 409

    other_headers = register_user(client, "adjustment-reader@example.com")
    assert client.get(
        f"/api/v1/adjustment-notes/{note.json()['id']}",
        headers=other_headers,
    ).status_code == 404


def test_credit_note_tax_reduction_requires_attestations_and_deadline(api):
    client, _ = api
    headers = register_user(client)
    invoice = create_invoice(client, headers, "GST-TAX-CREDIT-001")
    details = client.get(f"/api/v1/invoices/{invoice['id']}", headers=headers).json()
    base = {
        "note_number": "CN-CLAIM-001",
        "note_type": "credit",
        "reason": "overcharged",
        "description": "Correcting an overcharge.",
        "issue_date": "2027-11-30",
        "tax_reduction_claimed": True,
        "tax_incidence_passed": False,
        "annual_return_not_furnished": True,
        "allocations": [{
            "invoice_id": invoice["id"],
            "lines": [{
                "source_item_id": details["items"][0]["id"],
                "quantity": "1",
                "unit_price": "100.00",
                "discount_amount": "0.00",
                "taxable_value": "100.00",
            }],
        }],
    }
    valid = client.post("/api/v1/adjustment-notes", headers=headers, json=base)
    assert valid.status_code == 201, valid.text
    assert valid.json()["tax_reduction_claimed"] is True

    late = client.post("/api/v1/adjustment-notes", headers=headers, json={
        **base,
        "note_number": "CN-CLAIM-002",
        "issue_date": "2027-12-01",
    })
    assert late.status_code == 422

    unattested = client.post("/api/v1/adjustment-notes", headers=headers, json={
        **base,
        "note_number": "CN-CLAIM-003",
        "annual_return_not_furnished": False,
    })
    assert unattested.status_code == 422


def test_debit_note_uses_source_igst_and_rejects_cross_year_grouping(api):
    client, _ = api
    headers = register_user(client)
    inter_payload = invoice_payload(
        "GST-INTER-001",
        seller_state="Tamil Nadu",
        place_of_supply_state="Karnataka",
        tax_mode="inter",
    )
    first_response = client.post("/api/v1/invoices", headers=headers, json=inter_payload)
    assert first_response.status_code == 201, first_response.text
    first = first_response.json()
    first_details = client.get(f"/api/v1/invoices/{first['id']}", headers=headers).json()
    next_year_payload = {
        **inter_payload,
        "invoice_number": "GST-INTER-002",
        "invoice_date": "2027-04-01",
    }
    next_year = client.post("/api/v1/invoices", headers=headers, json=next_year_payload)
    assert next_year.status_code == 201, next_year.text
    next_year_details = client.get(
        f"/api/v1/invoices/{next_year.json()['id']}",
        headers=headers,
    ).json()

    cross_year = client.post("/api/v1/adjustment-notes", headers=headers, json={
        "note_number": "DN-CROSS-FY-001",
        "note_type": "debit",
        "reason": "undercharged",
        "description": "Cross-financial-year grouping is rejected.",
        "issue_date": "2027-04-02",
        "allocations": [
            {
                "invoice_id": first["id"],
                "lines": [{
                    "source_item_id": first_details["items"][0]["id"],
                    "quantity": "1",
                    "unit_price": "50.00",
                    "discount_amount": "0.00",
                    "taxable_value": "50.00",
                }],
            },
            {
                "invoice_id": next_year.json()["id"],
                "lines": [{
                    "source_item_id": next_year_details["items"][0]["id"],
                    "quantity": "1",
                    "unit_price": "50.00",
                    "discount_amount": "0.00",
                    "taxable_value": "50.00",
                }],
            },
        ],
    })
    assert cross_year.status_code == 422

    debit = client.post("/api/v1/adjustment-notes", headers=headers, json={
        "note_number": "DN-2026-001",
        "note_type": "debit",
        "reason": "undercharged",
        "description": "Correcting a taxable value undercharge.",
        "issue_date": "2026-11-26",
        "allocations": [{
            "invoice_id": first["id"],
            "lines": [{
                "source_item_id": first_details["items"][0]["id"],
                "quantity": "1",
                "unit_price": "50.00",
                "discount_amount": "0.00",
                "taxable_value": "50.00",
            }],
        }],
    })
    assert debit.status_code == 201, debit.text
    assert debit.json()["summary"]["igst_total"] == 9.0
    assert debit.json()["summary"]["cgst_total"] == 0.0
    details = client.get(f"/api/v1/invoices/{first['id']}", headers=headers).json()
    assert details["accounting"]["debit_notes_total"] == 59.0
    assert details["accounting"]["outstanding_balance"] == 295.0
    assert details["summary"]["grand_total"] == 236.0


def test_audit_event_feed_is_append_only_and_owner_scoped(api):
    client, _ = api
    headers = register_user(client)
    created = create_invoice(client, headers)
    events = client.get("/api/v1/audit-events", headers=headers)
    assert events.status_code == 200
    assert len(events.json()) == 1
    event = events.json()[0]
    assert event["action"] == "invoice.created"
    assert event["invoice_id"] == created["id"]
    assert event["details"] == {"status": "pending", "item_count": 1}
    filtered = client.get(
        f"/api/v1/audit-events?invoice_id={created['id']}",
        headers=headers,
    )
    assert [row["id"] for row in filtered.json()] == [event["id"]]
    assert client.get("/api/v1/audit-events?limit=201", headers=headers).status_code == 422
    assert client.delete(f"/api/v1/audit-events/{event['id']}", headers=headers).status_code == 404

    other_headers = register_user(client, "audit-reader@example.com")
    assert client.get("/api/v1/audit-events", headers=other_headers).json() == []
    assert client.get(
        f"/api/v1/audit-events?invoice_id={created['id']}",
        headers=other_headers,
    ).status_code == 404
    assert client.get("/api/v1/audit-events").status_code == 401


def test_searchable_pdf_extraction_persists_evidence_without_changing_invoice(api):
    client, _ = api
    headers = register_user(client)
    created = create_invoice(client, headers)
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "\n".join([
        "Invoice No: EXTRACT-001",
        "Invoice Date: 27/11/2026",
        "GSTIN: 33AAAAA0000A1Z5",
        "Taxable Value: 1,000.00",
        "CGST: 90.00",
        "SGST: 90.00",
        "Total GST: 180.00",
        "Grand Total: 1,180.00",
    ]))
    file_content = pdf.tobytes()
    pdf.close()
    uploaded = client.post(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
        data={"category": "purchase_order"},
        files={"file": ("purchase-order.pdf", file_content, "application/pdf")},
    )
    assert uploaded.status_code == 201

    extracted = client.post(
        f"/api/v1/invoices/{created['id']}/documents/{uploaded.json()['id']}/extract",
        headers=headers,
    )
    assert extracted.status_code == 201, extracted.text
    result = extracted.json()
    assert result["status"] == "completed"
    assert result["extraction_method"] == "pdf_text"
    assert result["overall_confidence"] is not None
    assert result["unsupported_fields"] == ["line_items"]
    fields = {field["field_name"]: field for field in result["fields"]}
    assert fields["invoice_number"]["value"] == "EXTRACT-001"
    assert fields["invoice_date"]["value"] == "27/11/2026"
    assert fields["grand_total"]["value"] == "1,180.00"
    assert fields["gstin"]["value"] == "33AAAAA0000A1Z5"
    assert fields["grand_total"]["evidence"] == "Grand Total: 1,180.00"
    invoice_pdf = client.get(
        f"/api/v1/invoices/{created['id']}/pdf",
        headers=headers,
    )
    table_upload = client.post(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
        data={"category": "supporting"},
        files={"file": ("generated-invoice.pdf", invoice_pdf.content, "application/pdf")},
    )
    assert table_upload.status_code == 201
    table_extraction = client.post(
        f"/api/v1/invoices/{created['id']}/documents/{table_upload.json()['id']}/extract",
        headers=headers,
    )
    assert table_extraction.status_code == 201
    table_items = [
        field["value"]
        for field in table_extraction.json()["fields"]
        if field["field_name"].startswith("line_item_")
    ]
    assert len(table_items) == 1
    assert table_items[0]["description"] == "Service"
    assert table_items[0]["quantity"] == "2.000"
    assert table_items[0]["unit_price"] == "INR 100.00"
    assert table_items[0]["gst_rate"] == "18.00%"
    assert table_extraction.json()["unsupported_fields"] == []
    history = client.get(
        f"/api/v1/invoices/{created['id']}/extractions",
        headers=headers,
    )
    assert history.status_code == 200
    history_ids = {entry["id"] for entry in history.json()}
    assert history_ids == {result["id"], table_extraction.json()["id"]}
    assert client.get(
        f"/api/v1/invoices/{created['id']}",
        headers=headers,
    ).json()["summary"]["grand_total"] == 236.0
    audit_actions = [
        event["action"]
        for event in client.get(
            f"/api/v1/audit-events?invoice_id={created['id']}",
            headers=headers,
        ).json()
    ]
    assert audit_actions.count("document.uploaded") == 2
    assert audit_actions.count("document.extracted") == 2
    other_headers = register_user(client, "extract-reader@example.com")
    assert client.get(
        f"/api/v1/invoices/{created['id']}/extractions",
        headers=other_headers,
    ).status_code == 404


def test_local_ai_extraction_is_evidence_grounded_and_reconciles(api, monkeypatch):
    client, _ = api
    headers = register_user(client)
    created = create_invoice(client, headers)
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Seller: Seller Co\nService 2.000 INR 100.00 18%")
    file_content = pdf.tobytes()
    pdf.close()
    uploaded = client.post(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
        data={"category": "purchase_order"},
        files={"file": ("unstructured-reference.pdf", file_content, "application/pdf")},
    )
    assert uploaded.status_code == 201

    model_output = {
        "fields": [{
            "field_name": "seller_name",
            "value": "Seller Co",
            "evidence": "Seller: Seller Co",
            "confidence": 0.91,
        }],
        "line_items": [{
            "description": "Service",
            "quantity": "2.000",
            "unit_price": "INR 100.00",
            "gst_rate": "18%",
            "evidence": "Service 2.000 INR 100.00 18%",
            "confidence": 0.84,
        }],
    }

    class FakeResponse:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, limit):
            return self.body[:limit]

    seen_requests = []

    def fake_urlopen(request, timeout):
        seen_requests.append(request)
        body = json.dumps({"response": json.dumps(model_output)}).encode()
        return FakeResponse(body)

    monkeypatch.setattr("app.main.LOCAL_LLM_MODEL", "qwen2.5:3b")
    monkeypatch.setattr("app.ai_extraction.urlopen", fake_urlopen)
    extraction_url = (
        f"/api/v1/invoices/{created['id']}/documents/{uploaded.json()['id']}/extract"
    )
    extracted = client.post(extraction_url, headers=headers)
    assert extracted.status_code == 201, extracted.text
    result = extracted.json()
    assert result["extraction_method"] == "pdf_text+local_ai"
    assert "local-model" in result["confidence_note"]
    fields = {field["field_name"]: field for field in result["fields"]}
    assert fields["seller_name"]["value"] == "Seller Co"
    assert fields["seller_name"]["confidence_basis"] == "local_model_estimate"
    assert fields["seller_name"]["evidence"] == "Seller: Seller Co"
    candidate = fields["line_item_1"]["value"]
    assert candidate["description"] == "Service"
    assert result["unsupported_fields"] == []
    assert seen_requests[0].full_url == "http://127.0.0.1:11434/api/generate"
    request_payload = json.loads(seen_requests[0].data)
    assert request_payload["model"] == "qwen2.5:3b"
    assert "Seller Co" in request_payload["prompt"]

    comparison = client.post(
        f"/api/v1/invoices/{created['id']}/reconcile-reference",
        headers=headers,
        json={
            "document_id": uploaded.json()["id"],
            "items": [{
                "description": candidate["description"],
                "quantity": candidate["quantity"],
                "unit_price": candidate["unit_price"].replace("INR ", ""),
                "discount_amount": "0.00",
                "gst_rate": candidate["gst_rate"].replace("%", ""),
            }],
        },
    )
    assert comparison.status_code == 200
    assert comparison.json()["matched"] is True
    assert client.get(
        f"/api/v1/invoices/{created['id']}",
        headers=headers,
    ).json()["summary"]["grand_total"] == 236.0

    model_output = {
        "fields": [{
            "field_name": "grand_total",
            "value": "900.00",
            "evidence": "Grand Total: 90.00",
            "confidence": 0.99,
        }],
        "line_items": [],
    }
    ungrounded = client.post(extraction_url, headers=headers)
    assert ungrounded.status_code == 502
    assert "ungrounded" in ungrounded.json()["detail"]

    model_output = {
        "fields": [{
            "field_name": [],
            "value": "Seller Co",
            "evidence": "Seller: Seller Co",
            "confidence": 0.99,
        }],
        "line_items": [],
    }
    malformed = client.post(extraction_url, headers=headers)
    assert malformed.status_code == 502

    def local_model_unavailable(*args, **kwargs):
        raise OSError("local model offline")

    monkeypatch.setattr("app.ai_extraction.urlopen", local_model_unavailable)
    unavailable = client.post(extraction_url, headers=headers)
    assert unavailable.status_code == 503
    assert "locally" in unavailable.json()["detail"]
    history = client.get(
        f"/api/v1/invoices/{created['id']}/extractions",
        headers=headers,
    )
    assert [entry["id"] for entry in history.json()] == [result["id"]]


def test_image_extraction_uses_local_ocr_and_reports_missing_engine(api, monkeypatch):
    client, _ = api
    headers = register_user(client)
    created = create_invoice(client, headers)
    image_buffer = BytesIO()
    Image.new("RGB", (200, 80), "white").save(image_buffer, format="PNG")
    uploaded = client.post(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
        files={"file": ("invoice.png", image_buffer.getvalue(), "image/png")},
    )
    assert uploaded.status_code == 201
    extraction_url = (
        f"/api/v1/invoices/{created['id']}/documents/{uploaded.json()['id']}/extract"
    )

    monkeypatch.setattr(pytesseract, "get_tesseract_version", lambda: "5.4.0")
    monkeypatch.setattr(
        pytesseract,
        "image_to_string",
        lambda image, **kwargs: "Invoice No: OCR-001\nGrand Total: 118.00",
    )
    extracted = client.post(extraction_url, headers=headers)
    assert extracted.status_code == 201
    assert extracted.json()["extraction_method"] == "tesseract_ocr"
    assert {field["field_name"] for field in extracted.json()["fields"]} == {
        "invoice_number",
        "grand_total",
    }

    def missing_tesseract(*args, **kwargs):
        raise pytesseract.pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "get_tesseract_version", missing_tesseract)
    unavailable = client.post(extraction_url, headers=headers)
    assert unavailable.status_code == 503
    assert "TESSERACT_CMD" in unavailable.json()["detail"]


def test_ocr_line_item_candidates_reconcile_with_source_evidence(api, monkeypatch):
    client, _ = api
    headers = register_user(client)
    created = create_invoice(client, headers)
    image_buffer = BytesIO()
    Image.new("RGB", (200, 80), "white").save(image_buffer, format="PNG")
    uploaded = client.post(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
        data={"category": "purchase_order"},
        files={"file": ("purchase-order.png", image_buffer.getvalue(), "image/png")},
    )
    assert uploaded.status_code == 201
    monkeypatch.setattr(pytesseract, "get_tesseract_version", lambda: "5.4.0")
    monkeypatch.setattr(
        pytesseract,
        "image_to_string",
        lambda image, **kwargs: (
            "Description Qty Unit Price GST %\n"
            "Service 2.000 INR 100.00 18%\n"
            "Unsupported 1 INR 50.00 10%"
        ),
    )

    extracted = client.post(
        f"/api/v1/invoices/{created['id']}/documents/{uploaded.json()['id']}/extract",
        headers=headers,
    )
    assert extracted.status_code == 201
    result = extracted.json()
    candidates = [
        field for field in result["fields"]
        if field["field_name"].startswith("line_item_")
    ]
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate["confidence_basis"] == "ocr_table_row_pattern"
    assert "OCR line 2" in candidate["evidence"]
    assert candidate["value"]["description"] == "Service"
    assert candidate["value"]["quantity"] == "2.000"
    assert candidate["value"]["unit_price"] == "INR 100.00"
    assert candidate["value"]["gst_rate"] == "18%"
    assert result["unsupported_fields"] == []

    values = candidate["value"]
    comparison = client.post(
        f"/api/v1/invoices/{created['id']}/reconcile-reference",
        headers=headers,
        json={
            "document_id": uploaded.json()["id"],
            "items": [{
                "description": values["description"],
                "quantity": values["quantity"],
                "unit_price": values["unit_price"].replace("INR ", ""),
                "discount_amount": "0.00",
                "gst_rate": values["gst_rate"].replace("%", ""),
            }],
        },
    )
    assert comparison.status_code == 200, comparison.text
    assert comparison.json()["matched"] is True
    assert comparison.json()["fields_compared"] == 9
    invoice_after_comparison = client.get(
        f"/api/v1/invoices/{created['id']}",
        headers=headers,
    )
    assert invoice_after_comparison.status_code == 200
    assert invoice_after_comparison.json()["summary"]["grand_total"] == 236.0

    scanned_pdf = fitz.open()
    scanned_pdf.new_page()
    pdf_content = scanned_pdf.tobytes()
    scanned_pdf.close()
    pdf_upload = client.post(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
        data={"category": "quotation"},
        files={"file": ("scanned-quotation.pdf", pdf_content, "application/pdf")},
    )
    assert pdf_upload.status_code == 201
    pdf_extraction = client.post(
        f"/api/v1/invoices/{created['id']}/documents/{pdf_upload.json()['id']}/extract",
        headers=headers,
    )
    assert pdf_extraction.status_code == 201
    assert pdf_extraction.json()["extraction_method"] == "tesseract_ocr"
    pdf_candidates = [
        field for field in pdf_extraction.json()["fields"]
        if field["field_name"].startswith("line_item_")
    ]
    assert len(pdf_candidates) == 1
    assert pdf_candidates[0]["confidence_basis"] == "ocr_table_row_pattern"
    assert "Scanned PDF page 1" in pdf_candidates[0]["evidence"]


def test_share_and_verify_flow(api):
    client, _ = api
    headers = register_user(client)
    created = create_invoice(client, headers)
    shared = client.post(f"/api/v1/invoices/{created['id']}/share", headers=headers)
    assert shared.status_code == 201
    token = shared.json()["share_token"]
    public_invoice = client.get(f"/api/v1/shared/{token}")
    assert public_invoice.status_code == 200
    assert public_invoice.json()["invoice_number"] == "GST-001"
    verified = client.post(f"/api/v1/shared/{token}/verify")
    assert verified.status_code == 200
    assert verified.json()["status"] == "verified"

    second_invoice = create_invoice(client, headers, "GST-002")
    second_share = client.post(
        f"/api/v1/invoices/{second_invoice['id']}/share",
        headers=headers,
    ).json()
    second_token = second_share["share_token"]
    reported = client.post(f"/api/v1/shared/{second_token}/discrepancies", json={
        "discrepancy_type": "recipient_report",
        "description": "Quantity differs from the purchase order.",
    })
    assert reported.status_code == 201
    assert client.get(f"/api/v1/shared/{second_token}").json()["status"] == "disputed"
    assert client.post(f"/api/v1/shared/{second_token}/verify").status_code == 409
    assert client.post("/api/v1/shared/invalid-token/verify").status_code == 404
    audit_actions = {
        event["action"]
        for event in client.get(
            f"/api/v1/audit-events?invoice_id={created['id']}",
            headers=headers,
        ).json()
    }
    assert {
        "invoice.created",
        "invoice.shared",
        "invoice.viewed",
        "invoice.recipient_verified",
    }.issubset(audit_actions)


def test_invoice_revision_archives_history_and_resubmits_disputed_invoice(api):
    client, _ = api
    headers = register_user(client)
    created = create_invoice(client, headers)
    original_share = client.post(
        f"/api/v1/invoices/{created['id']}/share",
        headers=headers,
    ).json()
    reported = client.post(
        f"/api/v1/shared/{original_share['share_token']}/discrepancies",
        json={
            "discrepancy_type": "quantity_mismatch",
            "field_name": "quantity",
            "expected_value": "3",
            "actual_value": "2",
            "description": "Quantity differs from the purchase order.",
        },
    )
    assert reported.status_code == 201
    assert client.post(
        f"/api/v1/shared/{original_share['share_token']}/verify",
    ).status_code == 409

    updated_payload = invoice_payload(
        items=[{
            "description": "Service",
            "quantity": "2",
            "unit_price": "150.00",
            "gst_rate": "18",
            "discount_amount": "0.00",
        }],
        expected_version=1,
        revision_reason="Corrected the unit price after purchase order review.",
    )
    updated = client.put(
        f"/api/v1/invoices/{created['id']}",
        headers=headers,
        json=updated_payload,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == 2
    assert updated.json()["status"] == "disputed"
    assert updated.json()["summary"]["grand_total"] == 354.0
    assert client.get(
        f"/api/v1/shared/{original_share['share_token']}",
    ).status_code == 404

    revisions = client.get(
        f"/api/v1/invoices/{created['id']}/revisions",
        headers=headers,
    )
    assert revisions.status_code == 200
    assert len(revisions.json()) == 1
    archived = revisions.json()[0]
    assert archived["version"] == 1
    assert archived["reason"] == updated_payload["revision_reason"]
    assert archived["snapshot"]["summary"]["grand_total"] == "236.00"
    assert archived["snapshot"]["items"][0]["unit_price"] == "100.00"

    other_headers = register_user(client, "revision-reader@example.com")
    assert client.get(
        f"/api/v1/invoices/{created['id']}/revisions",
        headers=other_headers,
    ).status_code == 404
    assert client.put(
        f"/api/v1/invoices/{created['id']}",
        headers=other_headers,
        json=updated_payload,
    ).status_code == 404

    current_share = client.post(
        f"/api/v1/invoices/{created['id']}/share",
        headers=headers,
    ).json()
    accepted = client.post(
        f"/api/v1/shared/{current_share['share_token']}/verify",
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "verified"
    issues = client.get("/api/v1/discrepancies", headers=headers).json()
    issue = next(entry for entry in issues if entry["id"] == reported.json()["id"])
    assert issue["status"] == "resolved"
    assert [entry["action"] for entry in issue["history"]] == [
        "reported",
        "seller_updated",
        "resolved",
    ]

    stale_payload = invoice_payload(
        expected_version=1,
        revision_reason="Stale revision must not overwrite the accepted invoice.",
    )
    stale = client.put(
        f"/api/v1/invoices/{created['id']}",
        headers=headers,
        json=stale_payload,
    )
    assert stale.status_code == 409
    immutable_payload = invoice_payload(
        expected_version=2,
        revision_reason="Accepted invoices must not be overwritten.",
    )
    immutable = client.put(
        f"/api/v1/invoices/{created['id']}",
        headers=headers,
        json=immutable_payload,
    )
    assert immutable.status_code == 409
    assert "cannot be edited" in immutable.json()["detail"]


def test_auth_business_profile_and_invoice_ownership(api):
    client, _ = api
    registration = client.post("/api/v1/auth/register", json={
        "full_name": "Seller User",
        "email": "seller@example.com",
        "password": "strong-password-123",
    })
    assert registration.status_code == 201
    assert registration.json()["user"]["role"] == "seller"
    token = registration.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    profile = client.post("/api/v1/businesses", headers=headers, json={
        "business_name": "Seller Co",
        "gstin": "33AAAAA0000A1Z5",
        "state": "Tamil Nadu",
        "address": "Seller address",
        "phone": "1234567890",
    })
    assert profile.status_code == 201
    assert client.get("/api/v1/businesses", headers=headers).json()[0]["id"] == profile.json()["id"]
    updated_profile = client.put(
        f"/api/v1/businesses/{profile.json()['id']}",
        headers=headers,
        json={
            "business_name": "Seller Co",
            "gstin": "33AAAAA0000A1Z5",
            "state": "Tamil Nadu",
            "address": "Seller address",
            "phone": "9999999999",
        },
    )
    assert updated_profile.status_code == 200
    assert client.get("/api/v1/auth/me", headers=headers).json()["email"] == "seller@example.com"

    customer_response = client.post("/api/v1/customers", headers=headers, json={
        "business_id": profile.json()["id"],
        "customer_name": "Saved Buyer",
        "gstin": None,
        "email": "buyer@example.com",
        "phone": "1234567890",
        "billing_address": "Buyer billing address",
        "shipping_address": "Buyer shipping address",
        "state": "Karnataka",
    })
    assert customer_response.status_code == 201
    customer = customer_response.json()
    assert client.get("/api/v1/customers", headers=headers).json()[0]["id"] == customer["id"]
    assert client.get(f"/api/v1/customers/{customer['id']}", headers=headers).status_code == 200
    duplicate_customer = client.post("/api/v1/customers", headers=headers, json={
        "business_id": profile.json()["id"],
        "customer_name": "Duplicate Buyer",
        "email": "BUYER@example.com",
    })
    assert duplicate_customer.status_code == 409
    invalid_customer = client.post("/api/v1/customers", headers=headers, json={
        "business_id": profile.json()["id"],
        "customer_name": "Invalid GSTIN Buyer",
        "gstin": "not-a-gstin",
    })
    assert invalid_customer.status_code == 422

    assert client.get("/api/v1/invoices").status_code == 401
    assert client.post("/api/v1/invoices", json=invoice_payload("ANON-001")).status_code == 401
    owned_payload = invoice_payload("OWNED-001")
    owned_payload["customer_id"] = customer["id"]
    owned = client.post("/api/v1/invoices", headers=headers, json=owned_payload)
    assert owned.status_code == 201
    assert client.get("/api/v1/invoices", headers=headers).json()[0]["id"] == owned.json()["id"]
    assert client.get(f"/api/v1/invoices/{owned.json()['id']}").status_code == 401
    details = client.get(
        f"/api/v1/invoices/{owned.json()['id']}",
        headers=headers,
    ).json()
    assert details["customer_name"] == "Saved Buyer"
    assert details["customer_email"] == "buyer@example.com"
    assert details["saved_customer_ids"] == [customer["id"]]
    updated_customer = client.put(
        f"/api/v1/customers/{customer['id']}",
        headers=headers,
        json={
            "business_id": profile.json()["id"],
            "customer_name": "Updated Saved Buyer",
            "email": "buyer@example.com",
        },
    )
    assert updated_customer.status_code == 200
    assert updated_customer.json()["customer_name"] == "Updated Saved Buyer"
    assert client.get(
        f"/api/v1/invoices/{owned.json()['id']}",
        headers=headers,
    ).json()["customer_name"] == "Saved Buyer"
    other_headers = register_user(client, "other@example.com")
    assert client.get("/api/v1/invoices", headers=other_headers).json() == []
    assert client.get(
        f"/api/v1/invoices/{owned.json()['id']}",
        headers=other_headers,
    ).status_code == 404
    assert client.get(
        f"/api/v1/invoices/{owned.json()['id']}/pdf",
        headers=other_headers,
    ).status_code == 404
    assert client.get(
        f"/api/v1/invoices/{owned.json()['id']}/documents",
        headers=other_headers,
    ).status_code == 404
    assert client.get(
        f"/api/v1/invoices/{owned.json()['id']}/documents/not-owned",
        headers=other_headers,
    ).status_code == 404
    assert client.get(
        f"/api/v1/customers/{customer['id']}",
        headers=other_headers,
    ).status_code == 404
    assert client.post("/api/v1/customers", headers=other_headers, json={
        "business_id": profile.json()["id"],
        "customer_name": "Cross-tenant Customer",
    }).status_code == 404
    assert client.post(
        f"/api/v1/invoices/{owned.json()['id']}/share",
        headers=other_headers,
    ).status_code == 404
    issue = client.post(
        f"/api/v1/invoices/{owned.json()['id']}/discrepancies",
        headers=headers,
        json={"discrepancy_type": "manual", "description": "Owner-only discrepancy."},
    ).json()
    owner_issue = next(
        row for row in client.get("/api/v1/discrepancies", headers=headers).json()
        if row["id"] == issue["id"]
    )
    assert owner_issue["explanation"]["missing_values"] == ["reference value", "invoice value"]
    assert owner_issue["explanation"]["invoice_changed"] is False
    assert client.get("/api/v1/discrepancies", headers=other_headers).json() == []
    assert client.post(
        f"/api/v1/discrepancies/{issue['id']}/respond",
        headers=other_headers,
        json={"comment": "Unauthorized response"},
    ).status_code == 404
    assert client.post(
        f"/api/v1/discrepancies/{issue['id']}/resolve",
        headers=other_headers,
        json={"status": "resolved"},
    ).status_code == 404
    assert client.delete(
        f"/api/v1/customers/{customer['id']}",
        headers=headers,
    ).status_code == 204
    assert client.get(
        f"/api/v1/invoices/{owned.json()['id']}",
        headers=headers,
    ).json()["customer_name"] == "Saved Buyer"
    audited_actions = {
        event["action"]
        for event in client.get("/api/v1/audit-events", headers=headers).json()
    }
    assert {
        "business.created",
        "business.updated",
        "customer.created",
        "customer.updated",
        "customer.deleted",
    }.issubset(audited_actions)


def test_customer_role_cannot_manage_seller_records_but_can_use_shared_link(api):
    client, test_session = api
    headers = register_user(client)
    created = create_invoice(client, headers)
    shared = client.post(
        f"/api/v1/invoices/{created['id']}/share",
        headers=headers,
    )
    assert shared.status_code == 201

    with test_session() as db:
        user = db.query(User).filter(User.email == "seller@example.com").one()
        user.role = "customer"
        db.commit()

    profile = client.get("/api/v1/auth/me", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["role"] == "customer"
    assert client.get("/api/v1/businesses", headers=headers).status_code == 403
    assert client.get("/api/v1/invoices", headers=headers).status_code == 403
    assert client.post(
        f"/api/v1/invoices/{created['id']}/share",
        headers=headers,
    ).status_code == 403
    assert client.get(f"/api/v1/shared/{shared.json()['share_token']}").status_code == 200


def test_customer_account_claims_only_matching_shared_invoice_and_revision_revokes_access(api):
    client, _ = api
    seller_headers = register_user(client)
    payload = invoice_payload("CUSTOMER-001", customer_email="buyer@example.com")
    created = client.post("/api/v1/invoices", headers=seller_headers, json=payload)
    assert created.status_code == 201
    share = client.post(
        f"/api/v1/invoices/{created.json()['id']}/share",
        headers=seller_headers,
    )
    assert share.status_code == 201
    share_token = share.json()["share_token"]

    customer = client.post("/api/v1/auth/register", json={
        "full_name": "Buyer User",
        "email": "buyer@example.com",
        "password": "strong-password-123",
        "role": "customer",
    })
    assert customer.status_code == 201
    assert customer.json()["user"]["role"] == "customer"
    customer_headers = {
        "Authorization": f"Bearer {customer.json()['access_token']}",
    }
    assert client.get("/api/v1/invoices", headers=customer_headers).status_code == 403
    assert client.get("/api/v1/customer/invoices", headers=seller_headers).status_code == 403

    wrong_customer = client.post("/api/v1/auth/register", json={
        "full_name": "Other Buyer",
        "email": "other-buyer@example.com",
        "password": "strong-password-123",
        "role": "customer",
    })
    assert wrong_customer.status_code == 201
    wrong_headers = {
        "Authorization": f"Bearer {wrong_customer.json()['access_token']}",
    }
    claim = {"share_token": share_token}
    assert client.post(
        "/api/v1/customer/invoices/claim",
        headers=wrong_headers,
        json=claim,
    ).status_code == 403

    linked = client.post(
        "/api/v1/customer/invoices/claim",
        headers=customer_headers,
        json=claim,
    )
    assert linked.status_code == 200
    invoices = client.get(
        "/api/v1/customer/invoices",
        headers=customer_headers,
    )
    assert [row["id"] for row in invoices.json()] == [created.json()["id"]]
    assert invoices.json()[0]["share_token"] == share_token
    assert client.post("/api/v1/auth/register", json={
        "full_name": "Escalation Attempt",
        "email": "both@example.com",
        "password": "strong-password-123",
        "role": "both",
    }).status_code == 422

    revised_payload = invoice_payload(
        "CUSTOMER-001",
        customer_email="buyer@example.com",
        expected_version=1,
        revision_reason="Seller issued an updated invoice.",
    )
    revised = client.put(
        f"/api/v1/invoices/{created.json()['id']}",
        headers=seller_headers,
        json=revised_payload,
    )
    assert revised.status_code == 200
    assert client.get(
        "/api/v1/customer/invoices",
        headers=customer_headers,
    ).json() == []
    assert client.post(
        "/api/v1/customer/invoices/claim",
        headers=customer_headers,
        json=claim,
    ).status_code == 404


def test_reconciliation_creates_dispute_and_resolution_closes_invoice(api):
    client, test_session = api
    headers = register_user(client)
    created = create_invoice(client, headers)
    with test_session() as db:
        item = db.query(InvoiceItem).filter(InvoiceItem.invoice_id == created["id"]).one()
        item.cgst_amount = Decimal("0.00")
        db.commit()

    reconciliation = client.post(
        f"/api/v1/invoices/{created['id']}/reconcile",
        headers=headers,
    )
    assert reconciliation.status_code == 200
    assert reconciliation.json()["reconciled"] is False
    issues = client.get("/api/v1/discrepancies", headers=headers).json()
    assert issues
    invoice_issues = [issue for issue in issues if issue["invoice_id"] == created["id"]]
    assert invoice_issues
    for issue in invoice_issues:
        response = client.post(
            f"/api/v1/discrepancies/{issue['id']}/respond",
            headers=headers,
            json={"comment": "Seller reviewed the supporting calculation."},
        )
        assert response.status_code == 200
        resolution = client.post(
            f"/api/v1/discrepancies/{issue['id']}/resolve",
            headers=headers,
            json={"status": "resolved", "comment": "Reviewed and corrected."},
        )
        assert resolution.status_code == 200
        assert client.post(
            f"/api/v1/discrepancies/{issue['id']}/respond",
            headers=headers,
            json={"comment": "A late response"},
        ).status_code == 409
    assert resolution.json()["invoice_status"] == "resolved"
    refreshed_issues = client.get("/api/v1/discrepancies", headers=headers).json()
    history = next(issue for issue in refreshed_issues if issue["id"] == invoice_issues[0]["id"])["history"]
    assert [entry["action"] for entry in history] == ["reported", "seller_updated", "resolved"]
    assert history[1]["actor_user_id"] == client.get("/api/v1/auth/me", headers=headers).json()["id"]
    details = client.get(f"/api/v1/invoices/{created['id']}", headers=headers).json()
    assert details["status"] == "resolved"


def test_reference_document_field_reconciliation(api):
    client, _ = api
    headers = register_user(client)
    clean_invoice = create_invoice(client, headers, "REF-OK")
    uploaded = client.post(
        f"/api/v1/invoices/{clean_invoice['id']}/documents",
        headers=headers,
        data={"category": "purchase_order"},
        files={"file": ("purchase-order.pdf", b"%PDF-1.4 reference", "application/pdf")},
    )
    assert uploaded.status_code == 201
    clean_check = client.post(
        f"/api/v1/invoices/{clean_invoice['id']}/reconcile-reference",
        headers=headers,
        json={
            "document_id": uploaded.json()["id"],
            "invoice_number": "REF-OK",
            "customer_name": "buyer co",
            "grand_total": "236.00",
            "total_gst": "36.00",
            "items": [{
                "description": "Service",
                "quantity": "2",
                "unit_price": "100.00",
                "discount_amount": "0.00",
                "gst_rate": "18",
            }],
        },
    )
    assert clean_check.status_code == 200
    assert clean_check.json()["matched"] is True
    assert clean_check.json()["fields_compared"] == 13
    assert clean_check.json()["status"] == "pending"
    clean_history = client.get(
        f"/api/v1/invoices/{clean_invoice['id']}/reference-reconciliations",
        headers=headers,
    )
    assert clean_history.status_code == 200
    assert clean_history.json()[0]["source_document_name"] == "purchase-order.pdf"
    assert clean_history.json()[0]["findings"] == []
    header_only_check = client.post(
        f"/api/v1/invoices/{clean_invoice['id']}/reconcile-reference",
        headers=headers,
        json={"grand_total": "236.01", "amount_tolerance": "0.01"},
    )
    assert header_only_check.status_code == 200
    assert header_only_check.json()["matched"] is True
    assert header_only_check.json()["fields_compared"] == 1
    amount_tolerance_check = client.post(
        f"/api/v1/invoices/{clean_invoice['id']}/reconcile-reference",
        headers=headers,
        json={
            "amount_tolerance": "0.01",
            "items": [{
                "description": "Service",
                "quantity": "2",
                "unit_price": "100.01",
                "discount_amount": "0.01",
                "gst_rate": "18",
            }],
        },
    )
    assert amount_tolerance_check.status_code == 200
    assert amount_tolerance_check.json()["matched"] is True

    mismatched_invoice = create_invoice(client, headers, "REF-MISMATCH")
    mismatch = client.post(
        f"/api/v1/invoices/{mismatched_invoice['id']}/reconcile-reference",
        headers=headers,
        json={
            "customer_name": "Different Buyer",
            "grand_total": "250.00",
            "amount_tolerance": "0.00",
            "quantity_tolerance": "0.000",
            "items": [
                {
                    "description": "Service",
                    "hsn_sac": "9983",
                    "quantity": "3",
                    "unit_price": "90.00",
                    "discount_amount": "0.00",
                    "gst_rate": "5",
                },
                {
                    "description": "Not on invoice",
                    "quantity": "1",
                    "unit_price": "10.00",
                    "gst_rate": "5",
                },
            ],
        },
    )
    assert mismatch.status_code == 200
    assert mismatch.json()["matched"] is False
    assert mismatch.json()["status"] == "disputed"
    issues = client.get("/api/v1/discrepancies", headers=headers).json()
    mismatch_fields = {
        issue["field_name"]
        for issue in issues
        if issue["invoice_id"] == mismatched_invoice["id"]
    }
    assert "customer_name" in mismatch_fields
    assert "grand_total" in mismatch_fields
    assert "item:1:quantity" in mismatch_fields
    assert "item:1:unit_price" in mismatch_fields
    assert "item:1:gst_rate" in mismatch_fields
    assert "item:2:missing_invoice_item" in mismatch_fields
    quantity_issue = next(
        issue for issue in issues
        if issue["invoice_id"] == mismatched_invoice["id"]
        and issue["field_name"] == "item:1:quantity"
    )
    explanation = quantity_issue["explanation"]
    assert explanation["type"] == "deterministic"
    assert explanation["source_document"] == "Manually entered reference values"
    assert "3" in explanation["facts"][0]
    assert "2.000" in explanation["facts"][1]
    assert "quantity difference -1.000" in explanation["facts"][2]
    assert explanation["requires_human_review"] is True
    assert explanation["invoice_changed"] is False
    evidence = client.get(
        f"/api/v1/invoices/{mismatched_invoice['id']}/reference-reconciliations",
        headers=headers,
    )
    assert evidence.status_code == 200
    findings = evidence.json()[0]["findings"]
    quantity_finding = next(item for item in findings if item["field_name"] == "item:1:quantity")
    assert quantity_finding["reference_value"] == "3"
    assert quantity_finding["invoice_value"] == "2.000"
    assert quantity_finding["quantity_difference"] == Decimal("-1.000")
    assert quantity_finding["severity"] == "high"
    assert quantity_finding["human_review_required"] is True
    assert all(item["discrepancy_id"] for item in findings)

    assert client.post(
        f"/api/v1/invoices/{mismatched_invoice['id']}/reconcile-reference",
        headers=headers,
        json={},
    ).status_code == 422
    other_headers = register_user(client, "reference-reader@example.com")
    assert client.get(
        f"/api/v1/invoices/{mismatched_invoice['id']}/reference-reconciliations",
        headers=other_headers,
    ).status_code == 404
    assert client.post(
        f"/api/v1/invoices/{mismatched_invoice['id']}/reconcile-reference",
        headers=headers,
        json={"grand_total": "5.001"},
    ).status_code == 422
    empty_reference = client.post(
        f"/api/v1/invoices/{mismatched_invoice['id']}/reconcile-reference",
        headers=headers,
        json={"customer_name": "Buyer Co", "items": []},
    )
    assert empty_reference.status_code == 200
    assert any(
        finding["field_name"] == "invoice_item:1:not_in_reference"
        for finding in empty_reference.json()["findings"]
    )
    assert client.post(
        f"/api/v1/invoices/{mismatched_invoice['id']}/reconcile-reference",
        headers=other_headers,
        json={"grand_total": "236.00"},
    ).status_code == 404


def test_reference_reconciliation_uses_only_unique_high_confidence_fuzzy_matches(api):
    client, _ = api
    headers = register_user(client)
    created = client.post(
        "/api/v1/invoices",
        headers=headers,
        json=invoice_payload(
            "FUZZY-001",
            items=[{
                "description": "Industrial Pump Assembly",
                "quantity": "1",
                "unit_price": "200.00",
                "gst_rate": "18",
            }],
        ),
    )
    assert created.status_code == 201, created.text
    invoice = created.json()
    matched = client.post(
        f"/api/v1/invoices/{invoice['id']}/reconcile-reference",
        headers=headers,
        json={"items": [{
            "description": "Industrial Pump Assemby",
            "quantity": "1",
            "unit_price": "200.00",
            "gst_rate": "18",
        }]},
    )
    assert matched.status_code == 200, matched.text
    assert matched.json()["matched"] is True
    fuzzy_match = matched.json()["item_matches"][0]
    assert fuzzy_match["match_method"] == "description_fuzzy"
    assert Decimal(fuzzy_match["similarity_score"]) >= Decimal("0.9000")
    assert fuzzy_match["human_review_required"] is True
    history = client.get(
        f"/api/v1/invoices/{invoice['id']}/reference-reconciliations",
        headers=headers,
    ).json()
    assert history[0]["item_matches"][0]["match_method"] == "description_fuzzy"
    assert history[0]["item_matches"][0]["human_review_required"] is True

    ambiguous_created = client.post(
        "/api/v1/invoices",
        headers=headers,
        json=invoice_payload(
            "FUZZY-AMBIGUOUS",
            items=[
                {
                    "description": "Industrial Pump Assembly",
                    "quantity": "1",
                    "unit_price": "200.00",
                    "gst_rate": "18",
                },
                {
                    "description": "Industrial Pump Assemby",
                    "quantity": "1",
                    "unit_price": "200.00",
                    "gst_rate": "18",
                },
            ],
        ),
    )
    assert ambiguous_created.status_code == 201, ambiguous_created.text
    ambiguous = ambiguous_created.json()
    unresolved = client.post(
        f"/api/v1/invoices/{ambiguous['id']}/reconcile-reference",
        headers=headers,
        json={"items": [{
            "description": "Industrial Pump Assemblie",
            "quantity": "1",
            "unit_price": "200.00",
            "gst_rate": "18",
        }]},
    )
    assert unresolved.status_code == 200, unresolved.text
    assert unresolved.json()["matched"] is False
    assert unresolved.json()["item_matches"] == []
    assert any(
        finding["field_name"] == "item:1:missing_invoice_item"
        for finding in unresolved.json()["findings"]
    )


def test_invoice_template_crud_validation_and_owner_scope(api):
    client, _ = api
    headers = register_user(client)
    template_payload = {
        "name": "  Monthly service  ",
        "description": "Reusable professional services",
        "seller_state": "Tamil Nadu",
        "place_of_supply_state": "Karnataka",
        "items": [{
            "description": "Consulting",
            "hsn_sac": "9983",
            "quantity": "2",
            "unit_price": "500.00",
            "discount_amount": "25.00",
            "gst_rate": "18",
        }],
    }

    assert client.get("/api/v1/templates").status_code == 401
    created = client.post("/api/v1/templates", headers=headers, json=template_payload)
    assert created.status_code == 201, created.text
    template = created.json()
    assert template["name"] == "Monthly service"
    assert template["items"][0]["discount_amount"] == "25.00"
    assert client.get("/api/v1/templates", headers=headers).json() == [template]
    assert client.get(f"/api/v1/templates/{template['id']}", headers=headers).json() == template

    duplicate = client.post("/api/v1/templates", headers=headers, json=template_payload)
    assert duplicate.status_code == 409
    invalid_rate = {**template_payload, "items": [{**template_payload["items"][0], "gst_rate": "7"}]}
    assert client.post("/api/v1/templates", headers=headers, json=invalid_rate).status_code == 422
    excessive_discount = {
        **template_payload,
        "items": [{**template_payload["items"][0], "discount_amount": "1001.00"}],
    }
    assert client.post("/api/v1/templates", headers=headers, json=excessive_discount).status_code == 422

    other_headers = register_user(client, "template-reader@example.com")
    assert client.get(f"/api/v1/templates/{template['id']}", headers=other_headers).status_code == 404
    assert client.put(
        f"/api/v1/templates/{template['id']}",
        headers=other_headers,
        json=template_payload,
    ).status_code == 404
    assert client.delete(
        f"/api/v1/templates/{template['id']}",
        headers=other_headers,
    ).status_code == 404
    assert client.get("/api/v1/templates", headers=other_headers).json() == []

    updated_payload = {**template_payload, "name": "Monthly service v2"}
    updated = client.put(
        f"/api/v1/templates/{template['id']}",
        headers=headers,
        json=updated_payload,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Monthly service v2"
    assert client.delete(f"/api/v1/templates/{template['id']}", headers=headers).status_code == 204
    assert client.get("/api/v1/templates", headers=headers).json() == []
    template_actions = {
        event["action"]
        for event in client.get("/api/v1/audit-events", headers=headers).json()
    }
    assert {"template.created", "template.updated", "template.deleted"}.issubset(template_actions)


def test_agent_schemas_reject_unknown_tools_invalid_arguments_and_unbounded_values():
    from pydantic import ValidationError

    from app.agent_schemas import (
        AgentAction,
        AgentFinding,
        AgentRunRequest,
        AgentToolResult,
    )

    valid = AgentAction.model_validate({
        "tool": "validate_invoice_gst",
        "arguments": {},
    })
    assert valid.tool == "validate_invoice_gst"

    with pytest.raises(ValidationError):
        AgentAction.model_validate({
            "tool": "https://example.com/run",
            "arguments": {},
        })
    with pytest.raises(ValidationError):
        AgentAction.model_validate({
            "tool": "validate_invoice_gst",
            "arguments": {"invoice_id": "unexpected"},
        })
    with pytest.raises(ValidationError):
        AgentAction.model_validate({
            "tool": "extract_invoice_document",
            "arguments": {"document_id": "not-a-uuid"},
        })
    with pytest.raises(ValidationError):
        AgentRunRequest.model_validate({
            "invoice_id": "d7c67c6d-93b1-476b-8db6-9ef16ebc3ea1",
            "max_steps": 9,
        })
    with pytest.raises(ValidationError):
        AgentFinding.model_validate({
            "finding_type": "other",
            "severity": "medium",
            "summary": "Overlong facts must be rejected.",
            "facts": ["x" * 501],
        })
    with pytest.raises(ValidationError):
        AgentToolResult.model_validate({
            "tool": "validate_invoice_gst",
            "status": "failed",
            "summary": "Missing error code.",
        })


def test_agent_gst_tool_is_read_only_and_reference_writes_require_explicit_permission(api):
    from app.agent_tools import AGENT_TOOL_REGISTRY, invoke_agent_tool
    from app.models import ReferenceReconciliation

    client, test_session = api
    headers = register_user(client)
    created = create_invoice(client, headers, "AGENT-TOOLS-001")
    db = test_session()
    try:
        user = db.query(User).filter(User.email == "seller@example.com").one()
        invoice = db.query(Invoice).filter(Invoice.id == created["id"]).one()
        item = invoice.items[0]
        original = {
            "status": invoice.status,
            "version": invoice.version,
            "grand_total": invoice.grand_total,
            "item_quantity": item.quantity,
            "item_taxable": item.taxable_value,
        }

        assert set(AGENT_TOOL_REGISTRY) == {
            "extract_invoice_document",
            "validate_invoice_gst",
            "reconcile_invoice_reference",
            "analyze_discrepancies",
        }
        gst_result = invoke_agent_tool(
            {"tool": "validate_invoice_gst", "arguments": {}},
            invoice_id=invoice.id,
            user=user,
            db=db,
        )
        assert gst_result.status == "succeeded"
        assert gst_result.data["financial_invoice_data_changed"] is False
        assert gst_result.evidence[0].kind == "invoice"

        reference_action = {
            "tool": "reconcile_invoice_reference",
            "arguments": {"payload": {"grand_total": "236.00"}},
        }
        gated_result = invoke_agent_tool(
            reference_action,
            invoice_id=invoice.id,
            user=user,
            db=db,
        )
        assert gated_result.status == "needs_human"
        assert gated_result.data["confirmation_required"] is True
        assert db.query(ReferenceReconciliation).filter(
            ReferenceReconciliation.invoice_id == invoice.id
        ).count() == 0
        assert invoice.status == original["status"]
        assert invoice.grand_total == original["grand_total"]
        assert invoice.items[0].quantity == original["item_quantity"]

        compared = invoke_agent_tool(
            reference_action,
            invoice_id=invoice.id,
            user=user,
            db=db,
            allow_reference_reconciliation_writes=True,
        )
        assert compared.status == "succeeded"
        assert compared.data["mismatches_found"] == 0
        assert "reference_reconciliation_saved" in compared.side_effects
        assert db.query(ReferenceReconciliation).filter(
            ReferenceReconciliation.invoice_id == invoice.id
        ).count() == 1
        assert invoice.status == original["status"]
        assert invoice.version == original["version"]
        assert invoice.grand_total == original["grand_total"]
        assert invoice.items[0].quantity == original["item_quantity"]
        assert invoice.items[0].taxable_value == original["item_taxable"]
    finally:
        db.close()


def test_agent_extraction_tool_reuses_existing_route_and_enforces_invoice_ownership(api):
    import pymupdf as fitz
    from fastapi import HTTPException

    from app.agent_tools import invoke_agent_tool
    from app.models import DocumentExtraction, InvoiceDocument

    client, test_session = api
    headers = register_user(client)
    created = create_invoice(client, headers, "AGENT-TOOLS-002")

    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text(
        (72, 72),
        "Invoice number: REF-002\nDate: 25/11/2026\nGSTIN: 33AAAAA0000A1Z5\n"
        "Taxable value: 200.00\nTotal GST: 36.00\nGrand total: 236.00",
    )
    pdf_bytes = pdf.tobytes()
    pdf.close()
    upload = client.post(
        f"/api/v1/invoices/{created['id']}/documents",
        headers=headers,
        data={"category": "purchase_order"},
        files={"file": ("reference.pdf", pdf_bytes, "application/pdf")},
    )
    assert upload.status_code == 201, upload.text
    document_id = upload.json()["id"]

    db = test_session()
    try:
        user = db.query(User).filter(User.email == "seller@example.com").one()
        invoice = db.query(Invoice).filter(Invoice.id == created["id"]).one()
        original = (
            invoice.status,
            invoice.version,
            invoice.grand_total,
            invoice.items[0].quantity,
            invoice.items[0].taxable_value,
        )
        result = invoke_agent_tool(
            {
                "tool": "extract_invoice_document",
                "arguments": {"document_id": document_id},
            },
            invoice_id=invoice.id,
            user=user,
            db=db,
        )
        assert result.status in {"succeeded", "partial"}
        assert "document_extraction_saved" in result.side_effects
        assert "audit_event_saved" in result.side_effects
        assert {reference.kind for reference in result.evidence} >= {
            "invoice", "document", "extraction",
        }
        assert result.data["candidate_count"] > 0
        assert db.query(DocumentExtraction).filter(
            DocumentExtraction.document_id == document_id
        ).count() == 1
        assert db.query(InvoiceDocument).filter(
            InvoiceDocument.id == document_id,
            InvoiceDocument.invoice_id == invoice.id,
        ).count() == 1
        assert (
            invoice.status,
            invoice.version,
            invoice.grand_total,
            invoice.items[0].quantity,
            invoice.items[0].taxable_value,
        ) == original

        other_headers = register_user(client, "agent-other@example.com")
        other_user = db.query(User).filter(User.email == "agent-other@example.com").one()
        with pytest.raises(HTTPException) as error:
            invoke_agent_tool(
                {
                    "tool": "extract_invoice_document",
                    "arguments": {"document_id": document_id},
                },
                invoice_id=invoice.id,
                user=other_user,
                db=db,
            )
        assert error.value.status_code == 404
        assert other_headers["Authorization"].startswith("Bearer ")
    finally:
        db.close()


def test_agent_discrepancy_analysis_uses_existing_deterministic_evidence(api):
    from app.agent_tools import invoke_agent_tool
    from app.models import Discrepancy

    client, test_session = api
    headers = register_user(client)
    created = create_invoice(client, headers, "AGENT-TOOLS-003")
    reported = client.post(
        f"/api/v1/invoices/{created['id']}/discrepancies",
        headers=headers,
        json={
            "discrepancy_type": "amount_mismatch",
            "field_name": "grand_total",
            "expected_value": "236.00",
            "actual_value": "235.00",
            "description": "Reported reference total differs.",
        },
    )
    assert reported.status_code == 201, reported.text

    db = test_session()
    try:
        user = db.query(User).filter(User.email == "seller@example.com").one()
        invoice = db.query(Invoice).filter(Invoice.id == created["id"]).one()
        original_total = invoice.grand_total
        result = invoke_agent_tool(
            {
                "tool": "analyze_discrepancies",
                "arguments": {"discrepancy_ids": [reported.json()["id"]]},
            },
            invoice_id=invoice.id,
            user=user,
            db=db,
        )
        assert result.status == "succeeded"
        assert result.data["findings"][0]["explanation"]["type"] == "deterministic"
        assert result.data["findings"][0]["explanation"]["invoice_changed"] is False
        assert any(
            reference.kind == "discrepancy"
            and str(reference.reference_id) == reported.json()["id"]
            for reference in result.evidence
        )
        assert invoice.grand_total == original_total
        assert db.query(Discrepancy).filter(
            Discrepancy.id == reported.json()["id"]
        ).count() == 1
    finally:
        db.close()
