import base64
import hashlib
import hmac
import json
import os
import re
import secrets
from difflib import SequenceMatcher
from io import BytesIO
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from xml.sax.saxutils import escape

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import pymupdf as fitz
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field, field_validator, model_validator
import pytesseract
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app import models  # noqa: F401 - registers SQLAlchemy models with Base
from app.ai_extraction import extract_local_model_candidates
from app.agent_orchestrator import (
    AgentOrchestrationRequest,
    AgentRunResponse,
    get_owned_agent_run,
    run_agent_review,
)
from app.database import Base, engine, get_db
from app.models import (
    AuditEvent,
    AdjustmentNote,
    AdjustmentNoteAllocation,
    AdjustmentNoteLine,
    Business,
    Customer,
    Discrepancy,
    DocumentExtraction,
    DisputeHistory,
    Invoice,
    InvoiceDocument,
    InvoiceItem as InvoiceItemModel,
    InvoicePayment,
    InvoiceRevision,
    InvoiceTemplate,
    InvoiceVerification,
    ReferenceReconciliation,
    ReferenceReconciliationFinding,
    ReferenceReconciliationMatch,
    SharedInvoice,
    User,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


def security_configuration(
    environment: str,
    jwt_secret: str | None,
    cors_origins: str | None,
) -> tuple[str, list[str]]:
    is_production = environment.strip().casefold() in {"prod", "production"}
    if is_production and (not jwt_secret or len(jwt_secret) < 32):
        raise RuntimeError("Production requires JWT_SECRET with at least 32 characters.")
    if is_production and not cors_origins:
        raise RuntimeError("Production requires an explicit CORS_ORIGINS allowlist.")

    secret = jwt_secret or secrets.token_urlsafe(32)
    origins_source = cors_origins or "http://localhost:5173,http://127.0.0.1:5173"
    origins = [origin.strip() for origin in origins_source.split(",") if origin.strip()]
    if not origins or any(
        not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]+", origin)
        for origin in origins
    ):
        raise RuntimeError("CORS_ORIGINS must contain valid explicit origins; wildcards are not supported.")
    if is_production and any(not origin.startswith("https://") for origin in origins):
        raise RuntimeError("Production CORS origins must use HTTPS.")
    return secret, origins


APP_ENV = os.getenv("APP_ENV", "development")
LOCAL_LLM_MODEL = os.getenv("LOCAL_LLM_MODEL", "").strip()
JWT_SECRET, CORS_ORIGINS = security_configuration(
    APP_ENV,
    os.getenv("JWT_SECRET"),
    os.getenv("CORS_ORIGINS"),
)


app = FastAPI(
    title="GST Intelligence Platform",
    description="GST Invoice Generation and Reconciliation System",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

ZERO = Decimal("0")
ONE_HUNDRED = Decimal("100")
TWO_PLACES = Decimal("0.01")
ALLOWED_GST_RATES = {Decimal(rate) for rate in ("0", "5", "12", "18", "28")}
JWT_ALGORITHM = "HS256"
GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_SEARCH_PATTERN = re.compile(r"(?<![A-Z0-9])[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z](?![A-Z0-9])")
TESSERACT_CMD = os.getenv("TESSERACT_CMD")
if TESSERACT_CMD:
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD
elif os.name == "nt":
    default_tesseract_path = os.path.join(
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        "Tesseract-OCR",
        "tesseract.exe",
    )
    if os.path.isfile(default_tesseract_path):
        pytesseract.pytesseract.tesseract_cmd = default_tesseract_path
STATE_CODES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab",
    "04": "Chandigarh", "05": "Uttarakhand", "06": "Haryana", "07": "Delhi",
    "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam",
    "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh",
    "23": "Madhya Pradesh", "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra", "28": "Andhra Pradesh", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
    "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh",
}
MAX_DOCUMENT_PAGES = 20
MAX_RENDER_PIXELS = 20_000_000
MAX_EXTRACTED_TEXT_CHARS = 200_000
EXTRACTION_LABELS = (
    ("invoice_number", r"(?:invoice\s*(?:number|no\.?)|bill\s*(?:number|no\.?))", 0.95),
    ("invoice_date", r"(?:invoice\s*)?date", 0.92),
    ("taxable_value", r"(?:total\s*)?taxable\s*(?:value|amount|total)", 0.90),
    ("cgst", r"cgst(?:\s*(?:amount|total))?", 0.90),
    ("sgst", r"sgst(?:\s*(?:amount|total))?", 0.90),
    ("igst", r"igst(?:\s*(?:amount|total))?", 0.90),
    ("total_gst", r"(?:total\s*(?:gst|tax)|gst\s*total)", 0.90),
    ("grand_total", r"(?:grand\s*total|invoice\s*total|total\s*invoice\s*value)", 0.95),
)
REQUIRED_EXTRACTED_FIELDS = (
    "invoice_number",
    "invoice_date",
    "gstin",
    "taxable_value",
    "total_gst",
    "grand_total",
)
bearer = HTTPBearer(auto_error=False)


def money(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def encode_segment(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def create_access_token(user_id: str) -> str:
    now = datetime.now(timezone.utc)
    header = encode_segment(json.dumps({"alg": JWT_ALGORITHM, "typ": "JWT"}).encode())
    payload = encode_segment(json.dumps({
        "sub": user_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=12)).timestamp()),
    }).encode())
    signing_input = f"{header}.{payload}".encode("ascii")
    signature = hmac.new(JWT_SECRET.encode(), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{encode_segment(signature)}"


def decode_access_token(token: str) -> str:
    try:
        header, payload, signature = token.split(".")
        signing_input = f"{header}.{payload}".encode("ascii")
        expected = encode_segment(
            hmac.new(JWT_SECRET.encode(), signing_input, hashlib.sha256).digest()
        )
        if not hmac.compare_digest(signature, expected):
            raise ValueError("Invalid signature")
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if claims.get("exp", 0) <= datetime.now(timezone.utc).timestamp():
            raise ValueError("Expired token")
        return str(claims["sub"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=401, detail="Invalid or expired bearer token.") from error


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"pbkdf2_sha256$310000${encode_segment(salt)}${encode_segment(digest)}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, rounds, salt, digest = stored_hash.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        expected = base64.urlsafe_b64decode(digest + "=" * (-len(digest) % 4))
        actual = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode(),
            base64.urlsafe_b64decode(salt + "=" * (-len(salt) % 4)),
            int(rounds),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User | None:
    if credentials is None:
        return None
    user_id = decode_access_token(credentials.credentials)
    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if user is None:
        raise HTTPException(status_code=401, detail="User account is unavailable.")
    return user


def get_authenticated_user(user: User | None = Depends(get_optional_user)) -> User:
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user


def get_current_user(user: User = Depends(get_authenticated_user)) -> User:
    if user.role not in {"seller", "both"}:
        raise HTTPException(
            status_code=403,
            detail="This account cannot manage seller workspace records.",
        )
    return user


def get_customer_user(user: User = Depends(get_authenticated_user)) -> User:
    if user.role not in {"customer", "both"}:
        raise HTTPException(
            status_code=403,
            detail="This account cannot access customer invoices.",
        )
    return user


class InvoiceItemInput(BaseModel):
    description: str = Field(min_length=1, max_length=250)
    hsn_sac: str | None = Field(default=None, max_length=20)
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3)
    unit_price: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    discount_amount: Decimal = Field(default=ZERO, ge=0, max_digits=14, decimal_places=2)
    gst_rate: Decimal

    @field_validator("gst_rate")
    @classmethod
    def validate_gst_rate(cls, value: Decimal) -> Decimal:
        if value not in ALLOWED_GST_RATES:
            raise ValueError("GST rate must be one of 0, 5, 12, 18, or 28.")
        return value

class InvoiceCalculationRequest(BaseModel):
    seller_state: str = Field(min_length=2, max_length=100)
    place_of_supply_state: str = Field(min_length=2, max_length=100)
    items: list[InvoiceItemInput] = Field(min_length=1, max_length=500)
    tax_mode: Literal["intra", "inter"] = "intra"


class InvoiceCreateRequest(InvoiceCalculationRequest):
    invoice_number: str = Field(min_length=1, max_length=64)
    invoice_date: date
    seller_name: str = Field(min_length=1, max_length=200)
    seller_gstin: str | None = Field(default=None, max_length=15)
    seller_address: str | None = None
    customer_name: str = Field(min_length=1, max_length=200)
    customer_id: str | None = None
    customer_gstin: str | None = Field(default=None, max_length=15)
    customer_email: str | None = Field(default=None, max_length=255)
    customer_address: str | None = None
    override_reason: str | None = None


class InvoiceUpdateRequest(InvoiceCreateRequest):
    expected_version: int = Field(ge=1)
    revision_reason: str = Field(min_length=1, max_length=1000)

    @field_validator("revision_reason")
    @classmethod
    def normalize_revision_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("A revision reason is required.")
        return normalized


class InvoicePaymentCreate(BaseModel):
    amount: Decimal = Field(gt=ZERO, max_digits=14, decimal_places=2)
    paid_on: date
    method: Literal["cash", "bank_transfer", "upi", "card", "cheque", "other"]
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=2000)


class AdjustmentNoteLineCreate(BaseModel):
    source_item_id: str
    quantity: Decimal = Field(gt=ZERO, max_digits=12, decimal_places=3)
    unit_price: Decimal = Field(ge=ZERO, max_digits=14, decimal_places=2)
    discount_amount: Decimal = Field(default=ZERO, ge=ZERO, max_digits=14, decimal_places=2)
    taxable_value: Decimal = Field(gt=ZERO, max_digits=14, decimal_places=2)


class AdjustmentNoteAllocationCreate(BaseModel):
    invoice_id: str
    lines: list[AdjustmentNoteLineCreate] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def reject_duplicate_source_lines(self):
        source_item_ids = [line.source_item_id for line in self.lines]
        if len(source_item_ids) != len(set(source_item_ids)):
            raise ValueError("Each invoice line may appear only once per allocation.")
        return self


class AdjustmentNoteCreate(BaseModel):
    note_number: str = Field(min_length=1, max_length=16)
    note_type: Literal["credit", "debit"]
    reason: Literal["overcharged", "goods_returned", "goods_deficient", "undercharged"]
    description: str = Field(min_length=1, max_length=2000)
    issue_date: date
    allocations: list[AdjustmentNoteAllocationCreate] = Field(min_length=1, max_length=100)
    tax_reduction_claimed: bool = False
    tax_incidence_passed: bool | None = None
    annual_return_not_furnished: bool | None = None
    annual_return_filed_on: date | None = None

    @field_validator("note_number", "description")
    @classmethod
    def normalize_adjustment_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This value cannot be empty.")
        return normalized

    @model_validator(mode="after")
    def validate_adjustment_request(self):
        invoice_ids = [allocation.invoice_id for allocation in self.allocations]
        if len(invoice_ids) != len(set(invoice_ids)):
            raise ValueError("Each source invoice may be allocated only once.")
        credit_reasons = {"overcharged", "goods_returned", "goods_deficient"}
        if self.note_type == "credit" and self.reason not in credit_reasons:
            raise ValueError("Credit notes require an overcharge, goods-return, or goods-deficiency reason.")
        if self.note_type == "debit" and self.reason != "undercharged":
            raise ValueError("Debit notes require an undercharged reason.")
        return self


class AuthRegister(BaseModel):
    full_name: str = Field(min_length=1, max_length=150)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["seller", "customer"] = "seller"

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value.strip()):
            raise ValueError("A valid email address is required.")
        return value.strip().lower()


class AuthLogin(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value.strip()):
            raise ValueError("A valid email address is required.")
        return value.strip().lower()


class SharedInvoiceClaim(BaseModel):
    share_token: str = Field(min_length=32, max_length=128)


class BusinessCreate(BaseModel):
    business_name: str = Field(min_length=1, max_length=200)
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    state: str = Field(min_length=2, max_length=100)
    address: str | None = None
    phone: str | None = Field(default=None, max_length=20)

    @field_validator("gstin")
    @classmethod
    def validate_gstin(cls, value: str | None) -> str | None:
        if value is not None and not GSTIN_PATTERN.fullmatch(value.strip().upper()):
            raise ValueError("GSTIN must be a valid 15-character GSTIN.")
        return value.strip().upper() if value else value


class CustomerCreate(BaseModel):
    business_id: str
    customer_name: str = Field(min_length=1, max_length=200)
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=20)
    billing_address: str | None = None
    shipping_address: str | None = None
    state: str | None = Field(default=None, max_length=100)

    @field_validator("gstin")
    @classmethod
    def validate_customer_gstin(cls, value: str | None) -> str | None:
        if value is not None and not GSTIN_PATTERN.fullmatch(value.strip().upper()):
            raise ValueError("GSTIN must be a valid 15-character GSTIN.")
        return value.strip().upper() if value else value

    @field_validator("email")
    @classmethod
    def normalize_customer_email(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("A valid customer email address is required.")
        return normalized


class InvoiceTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    seller_state: str = Field(min_length=2, max_length=100)
    place_of_supply_state: str = Field(min_length=2, max_length=100)
    items: list[InvoiceItemInput] = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def normalize_template_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Template name cannot be empty.")
        return normalized

    @field_validator("description")
    @classmethod
    def normalize_template_description(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None

    @field_validator("seller_state", "place_of_supply_state")
    @classmethod
    def normalize_template_state(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 2:
            raise ValueError("State must contain at least two non-space characters.")
        return normalized

    @model_validator(mode="after")
    def require_item_descriptions(self):
        if any(not item.description.strip() for item in self.items):
            raise ValueError("Template item descriptions cannot be empty.")
        return self


class DiscrepancyCreate(BaseModel):
    discrepancy_type: str = Field(min_length=1, max_length=50)
    field_name: str | None = Field(default=None, max_length=100)
    expected_value: str | None = Field(default=None, max_length=255)
    actual_value: str | None = Field(default=None, max_length=255)
    description: str = Field(min_length=1)


class DiscrepancyResolution(BaseModel):
    status: Literal["resolved", "rejected"]
    comment: str | None = None


class DisputeResponse(BaseModel):
    comment: str = Field(min_length=1, max_length=2000)


class ReferenceLineItem(BaseModel):
    description: str = Field(min_length=1, max_length=250)
    hsn_sac: str | None = Field(default=None, max_length=20)
    quantity: Decimal = Field(gt=ZERO, max_digits=12, decimal_places=3)
    unit_price: Decimal = Field(ge=ZERO, max_digits=14, decimal_places=2)
    discount_amount: Decimal = Field(default=ZERO, ge=ZERO, max_digits=14, decimal_places=2)
    gst_rate: Decimal = Field(ge=ZERO, le=ONE_HUNDRED, max_digits=5, decimal_places=2)

    @field_validator("description")
    @classmethod
    def normalize_reference_description(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Reference item description cannot be empty.")
        return normalized

    @field_validator("hsn_sac")
    @classmethod
    def normalize_reference_hsn(cls, value: str | None) -> str | None:
        return value.strip().upper() if value and value.strip() else None

    @field_validator("quantity")
    @classmethod
    def validate_reference_quantity(cls, value: Decimal) -> Decimal:
        if value <= ZERO or value != value.quantize(Decimal("0.001")):
            raise ValueError("Reference quantity must be positive with at most three decimal places.")
        return value

    @field_validator("unit_price", "discount_amount")
    @classmethod
    def validate_reference_item_money(cls, value: Decimal) -> Decimal:
        if value < ZERO or value != value.quantize(TWO_PLACES):
            raise ValueError("Reference item amounts must be non-negative with at most two decimal places.")
        return value


class ReferenceInvoiceValues(BaseModel):
    document_id: str | None = None
    invoice_number: str | None = Field(default=None, max_length=64)
    invoice_date: date | None = None
    seller_gstin: str | None = Field(default=None, max_length=15)
    customer_name: str | None = Field(default=None, max_length=200)
    customer_gstin: str | None = Field(default=None, max_length=15)
    taxable_total: Decimal | None = Field(default=None, ge=ZERO, max_digits=14, decimal_places=2)
    cgst_total: Decimal | None = Field(default=None, ge=ZERO, max_digits=14, decimal_places=2)
    sgst_total: Decimal | None = Field(default=None, ge=ZERO, max_digits=14, decimal_places=2)
    igst_total: Decimal | None = Field(default=None, ge=ZERO, max_digits=14, decimal_places=2)
    total_gst: Decimal | None = Field(default=None, ge=ZERO, max_digits=14, decimal_places=2)
    grand_total: Decimal | None = Field(default=None, ge=ZERO, max_digits=14, decimal_places=2)
    items: list[ReferenceLineItem] | None = Field(default=None, max_length=500)
    amount_tolerance: Decimal = Field(default=ZERO, ge=ZERO, max_digits=14, decimal_places=2)
    quantity_tolerance: Decimal = Field(default=ZERO, ge=ZERO, max_digits=12, decimal_places=3)

    @field_validator(
        "taxable_total", "cgst_total", "sgst_total", "igst_total", "total_gst", "grand_total"
    )
    @classmethod
    def validate_reference_amount(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (value < ZERO or value != value.quantize(TWO_PLACES)):
            raise ValueError("Reference amounts must be non-negative with at most two decimal places.")
        return value

    @field_validator("amount_tolerance")
    @classmethod
    def validate_amount_tolerance(cls, value: Decimal) -> Decimal:
        if value < ZERO or value != value.quantize(TWO_PLACES):
            raise ValueError("Amount tolerance must be non-negative with at most two decimal places.")
        return value

    @field_validator("quantity_tolerance")
    @classmethod
    def validate_quantity_tolerance(cls, value: Decimal) -> Decimal:
        if value < ZERO or value != value.quantize(Decimal("0.001")):
            raise ValueError("Quantity tolerance must be non-negative with at most three decimal places.")
        return value

    @model_validator(mode="after")
    def require_comparable_values(self):
        if not any(
            getattr(self, field) is not None
            for field in (
                "invoice_number", "invoice_date", "seller_gstin", "customer_name",
                "customer_gstin", "taxable_total", "cgst_total", "sgst_total",
                "igst_total", "total_gst", "grand_total",
            )
        ) and not self.items:
            raise ValueError("Provide at least one header field or reference item to compare.")
        return self


def calculate(request: InvoiceCalculationRequest) -> dict:
    same_state = request.seller_state.strip().casefold() == request.place_of_supply_state.strip().casefold()
    expected_mode = "intra" if same_state else "inter"
    if request.tax_mode != expected_mode:
        raise HTTPException(
            status_code=422,
            detail=f"Tax mode mismatch. Based on the supplied states, expected '{expected_mode}'.",
        )

    calculated_items = []
    totals = {"taxable_total": ZERO, "cgst_total": ZERO, "sgst_total": ZERO, "igst_total": ZERO}
    for item in request.items:
        gross = money(item.quantity * item.unit_price)
        if item.discount_amount > gross:
            raise HTTPException(status_code=422, detail="Item discount cannot exceed its gross value.")
        taxable = money(gross - item.discount_amount)
        tax = money(taxable * item.gst_rate / ONE_HUNDRED)
        cgst = money(tax / Decimal("2")) if expected_mode == "intra" else ZERO
        sgst = tax - cgst if expected_mode == "intra" else ZERO
        igst = tax if expected_mode == "inter" else ZERO
        line_total = money(taxable + tax)
        totals["taxable_total"] += taxable
        totals["cgst_total"] += cgst
        totals["sgst_total"] += sgst
        totals["igst_total"] += igst
        calculated_items.append({
            "description": item.description.strip(),
            "hsn_sac": item.hsn_sac,
            "quantity": item.quantity,
            "unit_price": money(item.unit_price),
            "discount_amount": money(item.discount_amount),
            "gst_rate": item.gst_rate,
            "taxable_value": taxable,
            "cgst": cgst,
            "sgst": sgst,
            "igst": igst,
            "total_gst": tax,
            "line_total": line_total,
        })
    for name in totals:
        totals[name] = money(totals[name])
    totals["total_gst"] = money(totals["cgst_total"] + totals["sgst_total"] + totals["igst_total"])
    totals["grand_total"] = money(totals["taxable_total"] + totals["total_gst"])
    return {
        "success": True,
        "tax_mode": expected_mode,
        "seller_state": request.seller_state,
        "place_of_supply_state": request.place_of_supply_state,
        "items": calculated_items,
        "summary": totals,
    }


def validate_invoice_template(payload: InvoiceTemplateCreate) -> None:
    tax_mode = (
        "intra"
        if payload.seller_state.casefold() == payload.place_of_supply_state.casefold()
        else "inter"
    )
    calculate(InvoiceCalculationRequest(
        seller_state=payload.seller_state,
        place_of_supply_state=payload.place_of_supply_state,
        tax_mode=tax_mode,
        items=payload.items,
    ))


def invoice_summary(invoice: Invoice) -> dict:
    return {
        "taxable_total": invoice.taxable_total,
        "cgst_total": invoice.cgst_total,
        "sgst_total": invoice.sgst_total,
        "igst_total": invoice.igst_total,
        "total_gst": invoice.total_gst,
        "grand_total": invoice.grand_total,
    }


def invoice_accounting_summary(invoice: Invoice) -> dict:
    allocations = [
        allocation for allocation in invoice.adjustment_allocations
        if allocation.note.status == "issued"
    ]
    credit_total = money(sum(
        (allocation.grand_total for allocation in allocations if allocation.note.note_type == "credit"),
        ZERO,
    ))
    debit_total = money(sum(
        (allocation.grand_total for allocation in allocations if allocation.note.note_type == "debit"),
        ZERO,
    ))
    paid_total = money(sum((payment.amount for payment in invoice.payments), ZERO))
    adjusted_total = money(invoice.grand_total + debit_total - credit_total)
    outstanding = money(adjusted_total - paid_total)
    if adjusted_total <= ZERO and paid_total == ZERO:
        payment_status = "not_due"
    elif paid_total <= ZERO:
        payment_status = "unpaid"
    elif outstanding <= ZERO:
        payment_status = "paid"
    else:
        payment_status = "partial"
    return {
        "original_total": invoice.grand_total,
        "credit_notes_total": credit_total,
        "debit_notes_total": debit_total,
        "adjusted_total": adjusted_total,
        "payments_total": paid_total,
        "outstanding_balance": outstanding,
        "payment_status": payment_status,
        "adjustment_status": "adjusted" if allocations else "none",
        "payments": [{
            "id": payment.id,
            "amount": payment.amount,
            "paid_on": payment.paid_on.isoformat(),
            "method": payment.method,
            "reference": payment.reference,
            "notes": payment.notes,
            "created_at": payment.created_at,
        } for payment in sorted(invoice.payments, key=lambda item: (item.paid_on, item.created_at))],
        "adjustments": [{
            "id": allocation.note.id,
            "note_number": allocation.note.note_number,
            "note_type": allocation.note.note_type,
            "reason": allocation.note.reason,
            "issue_date": allocation.note.issue_date.isoformat(),
            "taxable_total": allocation.taxable_total,
            "total_gst": allocation.total_gst,
            "grand_total": allocation.grand_total,
        } for allocation in allocations],
    }


def customer_response(customer: Customer) -> dict:
    return {
        "id": customer.id,
        "business_id": customer.business_id,
        "customer_name": customer.customer_name,
        "gstin": customer.gstin,
        "email": customer.email,
        "phone": customer.phone,
        "billing_address": customer.billing_address,
        "shipping_address": customer.shipping_address,
        "state": customer.state,
        "created_at": customer.created_at,
        "updated_at": customer.updated_at,
    }


def invoice_template_response(template: InvoiceTemplate) -> dict:
    return {
        "id": template.id,
        "name": template.name,
        "description": template.description,
        "seller_state": template.seller_state,
        "place_of_supply_state": template.place_of_supply_state,
        "items": template.items,
        "created_at": template.created_at,
        "updated_at": template.updated_at,
    }


def invoice_details(invoice: Invoice, include_accounting: bool = False) -> dict:
    result = {
        "id": invoice.id,
        "version": invoice.version,
        "updated_at": invoice.updated_at,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date.isoformat(),
        "seller_name": invoice.seller_name,
        "seller_gstin": invoice.seller_gstin,
        "seller_state": invoice.seller_state,
        "seller_address": invoice.seller_address,
        "customer_name": invoice.customer_name,
        "customer_gstin": invoice.customer_gstin,
        "customer_email": invoice.customer_email,
        "customer_address": invoice.customer_address,
        "saved_customer_ids": [customer.id for customer in invoice.saved_customers],
        "place_of_supply_state": invoice.place_of_supply_state,
        "tax_mode": invoice.tax_mode,
        "status": invoice.status,
        "override_reason": invoice.override_reason,
        "summary": invoice_summary(invoice),
        "items": [{
            "id": item.id,
            "description": item.description,
            "hsn_sac": item.hsn_sac,
            "quantity": item.quantity,
            "unit_price": item.unit_price,
            "discount_amount": item.discount_amount,
            "gst_rate": item.gst_rate,
            "taxable_value": item.taxable_value,
            "cgst_amount": item.cgst_amount,
            "sgst_amount": item.sgst_amount,
            "igst_amount": item.igst_amount,
            "total_gst": item.total_gst,
            "line_total": item.line_total,
        } for item in invoice.items],
        "verifications": [{
            "id": log.id,
            "status": log.status,
            "notes": log.notes,
            "reconciliation_summary": log.reconciliation_summary,
            "created_at": log.created_at,
        } for log in invoice.verifications],
        "discrepancies": [{
            "id": issue.id,
            "discrepancy_type": issue.discrepancy_type,
            "field_name": issue.field_name,
            "expected_value": issue.expected_value,
            "actual_value": issue.actual_value,
            "description": issue.description,
            "status": issue.status,
            "created_at": issue.created_at,
        } for issue in invoice.discrepancies],
    }
    if include_accounting:
        result["accounting"] = invoice_accounting_summary(invoice)
    return result


def invoice_revision_snapshot(invoice: Invoice) -> dict[str, object]:
    return {
        "version": invoice.version,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date.isoformat(),
        "seller_name": invoice.seller_name,
        "seller_gstin": invoice.seller_gstin,
        "seller_state": invoice.seller_state,
        "seller_address": invoice.seller_address,
        "customer_name": invoice.customer_name,
        "customer_gstin": invoice.customer_gstin,
        "customer_email": invoice.customer_email,
        "customer_address": invoice.customer_address,
        "place_of_supply_state": invoice.place_of_supply_state,
        "tax_mode": invoice.tax_mode,
        "override_reason": invoice.override_reason,
        "status": invoice.status,
        "summary": {
            "taxable_total": str(invoice.taxable_total),
            "cgst_total": str(invoice.cgst_total),
            "sgst_total": str(invoice.sgst_total),
            "igst_total": str(invoice.igst_total),
            "total_gst": str(invoice.total_gst),
            "grand_total": str(invoice.grand_total),
        },
        "items": [{
            "id": item.id,
            "description": item.description,
            "hsn_sac": item.hsn_sac,
            "quantity": str(item.quantity),
            "unit_price": str(item.unit_price),
            "discount_amount": str(item.discount_amount),
            "gst_rate": str(item.gst_rate),
            "taxable_value": str(item.taxable_value),
            "cgst_amount": str(item.cgst_amount),
            "sgst_amount": str(item.sgst_amount),
            "igst_amount": str(item.igst_amount),
            "total_gst": str(item.total_gst),
            "line_total": str(item.line_total),
        } for item in invoice.items],
    }


def find_invoice(db: Session, invoice_id: str) -> Invoice:
    invoice = (
        db.query(Invoice)
        .options(
            selectinload(Invoice.items),
            selectinload(Invoice.verifications),
            selectinload(Invoice.discrepancies),
        )
        .filter(Invoice.id == invoice_id)
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return invoice


def record_audit_event(
    db: Session,
    *,
    owner_user_id: str,
    actor_user_id: str | None,
    action: str,
    entity_type: str,
    entity_id: str | None,
    invoice_id: str | None = None,
    details: dict | None = None,
) -> None:
    db.add(AuditEvent(
        owner_user_id=owner_user_id,
        actor_user_id=actor_user_id,
        invoice_id=invoice_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
    ))


def audit_event_response(event: AuditEvent, invoice_number: str | None) -> dict:
    return {
        "id": event.id,
        "owner_user_id": event.owner_user_id,
        "actor_user_id": event.actor_user_id,
        "invoice_id": event.invoice_id,
        "invoice_number": invoice_number,
        "action": event.action,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "details": event.details,
        "created_at": event.created_at,
    }


def find_owned_invoice(db: Session, invoice_id: str, user: User) -> Invoice:
    invoice = find_invoice(db, invoice_id)
    if invoice.seller_user_id != user.id:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    return invoice


def find_active_share(db: Session, share_token: str) -> SharedInvoice:
    share = (
        db.query(SharedInvoice)
        .options(
            selectinload(SharedInvoice.invoice).selectinload(Invoice.items),
            selectinload(SharedInvoice.invoice).selectinload(Invoice.verifications),
            selectinload(SharedInvoice.invoice).selectinload(Invoice.discrepancies),
        )
        .filter(SharedInvoice.share_token == share_token, SharedInvoice.is_active.is_(True))
        .first()
    )
    if share is None or (share.expires_at and share.expires_at <= datetime.now(timezone.utc)):
        raise HTTPException(status_code=404, detail="Shared invoice not found or expired.")
    return share


def add_discrepancy(
    db: Session,
    invoice: Invoice,
    issue: DiscrepancyCreate,
    reporter_id: str | None,
) -> Discrepancy:
    reported_at = datetime.now(timezone.utc)
    discrepancy = Discrepancy(
        invoice_id=invoice.id,
        reported_by_user_id=reporter_id,
        discrepancy_type=issue.discrepancy_type,
        field_name=issue.field_name,
        expected_value=issue.expected_value,
        actual_value=issue.actual_value,
        description=issue.description,
        created_at=reported_at,
    )
    db.add(discrepancy)
    db.flush()
    db.add(DisputeHistory(
        discrepancy_id=discrepancy.id,
        actor_user_id=reporter_id,
        action="reported",
        comment=issue.description,
        created_at=reported_at,
    ))
    invoice.status = "disputed"
    return discrepancy


@app.get("/")
def home():
    return {"message": "Welcome to GST Intelligence Platform!", "status": "Backend is running"}


@app.get("/health")
def health_check():
    return {"status": "healthy"}


@app.get("/db-health")
def database_health():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "connected", "database": "Neon PostgreSQL"}


@app.post("/api/v1/auth/register", status_code=201)
def register(payload: AuthRegister, db: Session = Depends(get_db)):
    user = User(
        full_name=payload.full_name.strip(),
        email=str(payload.email).strip().lower(),
        password_hash=hash_password(payload.password),
        role=payload.role,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists.") from error
    db.refresh(user)
    return {
        "access_token": create_access_token(user.id),
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
        },
    }


@app.post("/api/v1/auth/login")
def login(payload: AuthLogin, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == str(payload.email).strip().lower()).first()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    return {
        "access_token": create_access_token(user.id),
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
        },
    }


@app.get("/api/v1/auth/me")
def auth_me(user: User = Depends(get_authenticated_user)):
    return {
        "id": user.id,
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
    }


@app.get("/api/v1/businesses")
def list_businesses(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    businesses = db.query(Business).filter(Business.owner_id == user.id).order_by(Business.created_at.desc()).all()
    return [{
        "id": business.id,
        "business_name": business.business_name,
        "gstin": business.gstin,
        "state": business.state,
        "address": business.address,
        "phone": business.phone,
    } for business in businesses]


@app.post("/api/v1/businesses", status_code=201)
def create_business(
    payload: BusinessCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    business = Business(owner_id=user.id, **payload.model_dump())
    db.add(business)
    try:
        db.flush()
        record_audit_event(
            db,
            owner_user_id=user.id,
            actor_user_id=user.id,
            action="business.created",
            entity_type="business",
            entity_id=business.id,
            details={"business_name": business.business_name, "has_gstin": bool(business.gstin)},
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="This GSTIN is already associated with a business.") from error
    db.refresh(business)
    return {
        "id": business.id,
        "business_name": business.business_name,
        "gstin": business.gstin,
        "state": business.state,
        "address": business.address,
        "phone": business.phone,
    }


@app.put("/api/v1/businesses/{business_id}")
def update_business(
    business_id: str,
    payload: BusinessCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    business = db.query(Business).filter(
        Business.id == business_id,
        Business.owner_id == user.id,
    ).first()
    if business is None:
        raise HTTPException(status_code=404, detail="Business profile not found.")
    for field, value in payload.model_dump().items():
        setattr(business, field, value)
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="business.updated",
        entity_type="business",
        entity_id=business.id,
        details={"changed_fields": list(payload.model_dump().keys())},
    )
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="This GSTIN is already associated with a business.") from error
    db.refresh(business)
    return {
        "id": business.id,
        "business_name": business.business_name,
        "gstin": business.gstin,
        "state": business.state,
        "address": business.address,
        "phone": business.phone,
    }


@app.get("/api/v1/customers")
def list_customers(
    business_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = (
        db.query(Customer)
        .join(Business, Customer.business_id == Business.id)
        .filter(Business.owner_id == user.id)
    )
    if business_id is not None:
        query = query.filter(Customer.business_id == business_id)
    return [
        customer_response(customer)
        for customer in query.order_by(Customer.customer_name.asc()).all()
    ]


@app.post("/api/v1/customers", status_code=201)
def create_customer(
    payload: CustomerCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    business = db.query(Business).filter(
        Business.id == payload.business_id,
        Business.owner_id == user.id,
    ).first()
    if business is None:
        raise HTTPException(status_code=404, detail="Business profile not found.")
    customer = Customer(**payload.model_dump())
    db.add(customer)
    try:
        db.flush()
        record_audit_event(
            db,
            owner_user_id=user.id,
            actor_user_id=user.id,
            action="customer.created",
            entity_type="customer",
            entity_id=customer.id,
            details={"business_id": customer.business_id},
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="A customer with this email already exists for the business.") from error
    db.refresh(customer)
    return customer_response(customer)


@app.get("/api/v1/customers/{customer_id}")
def get_customer(
    customer_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    customer = (
        db.query(Customer)
        .join(Business, Customer.business_id == Business.id)
        .filter(Customer.id == customer_id, Business.owner_id == user.id)
        .first()
    )
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return customer_response(customer)


@app.put("/api/v1/customers/{customer_id}")
def update_customer(
    customer_id: str,
    payload: CustomerCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    customer = (
        db.query(Customer)
        .join(Business, Customer.business_id == Business.id)
        .filter(Customer.id == customer_id, Business.owner_id == user.id)
        .first()
    )
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    new_business = db.query(Business).filter(
        Business.id == payload.business_id,
        Business.owner_id == user.id,
    ).first()
    if new_business is None:
        raise HTTPException(status_code=404, detail="Business profile not found.")
    for field, value in payload.model_dump().items():
        setattr(customer, field, value)
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="customer.updated",
        entity_type="customer",
        entity_id=customer.id,
        details={"business_id": customer.business_id},
    )
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="A customer with this email already exists for the business.") from error
    db.refresh(customer)
    return customer_response(customer)


@app.delete("/api/v1/customers/{customer_id}", status_code=204)
def delete_customer(
    customer_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    customer = (
        db.query(Customer)
        .join(Business, Customer.business_id == Business.id)
        .filter(Customer.id == customer_id, Business.owner_id == user.id)
        .first()
    )
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    customer_business_id = customer.business_id
    db.delete(customer)
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="customer.deleted",
        entity_type="customer",
        entity_id=customer_id,
        details={"business_id": customer_business_id},
    )
    db.commit()
    return None


@app.get("/api/v1/templates")
def list_invoice_templates(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    templates = (
        db.query(InvoiceTemplate)
        .filter(InvoiceTemplate.owner_user_id == user.id)
        .order_by(InvoiceTemplate.name.asc())
        .all()
    )
    return [invoice_template_response(template) for template in templates]


@app.post("/api/v1/templates", status_code=201)
def create_invoice_template(
    payload: InvoiceTemplateCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    validate_invoice_template(payload)
    template = InvoiceTemplate(
        owner_user_id=user.id,
        name=payload.name,
        description=payload.description,
        seller_state=payload.seller_state.strip(),
        place_of_supply_state=payload.place_of_supply_state.strip(),
        items=[item.model_dump(mode="json") for item in payload.items],
    )
    db.add(template)
    try:
        db.flush()
        record_audit_event(
            db,
            owner_user_id=user.id,
            actor_user_id=user.id,
            action="template.created",
            entity_type="invoice_template",
            entity_id=template.id,
            details={"name": template.name, "item_count": len(template.items)},
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="A template with this name already exists.") from error
    db.refresh(template)
    return invoice_template_response(template)


@app.get("/api/v1/templates/{template_id}")
def get_invoice_template(
    template_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    template = db.query(InvoiceTemplate).filter(
        InvoiceTemplate.id == template_id,
        InvoiceTemplate.owner_user_id == user.id,
    ).first()
    if template is None:
        raise HTTPException(status_code=404, detail="Invoice template not found.")
    return invoice_template_response(template)


@app.put("/api/v1/templates/{template_id}")
def update_invoice_template(
    template_id: str,
    payload: InvoiceTemplateCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    template = db.query(InvoiceTemplate).filter(
        InvoiceTemplate.id == template_id,
        InvoiceTemplate.owner_user_id == user.id,
    ).first()
    if template is None:
        raise HTTPException(status_code=404, detail="Invoice template not found.")
    validate_invoice_template(payload)
    template.name = payload.name
    template.description = payload.description
    template.seller_state = payload.seller_state.strip()
    template.place_of_supply_state = payload.place_of_supply_state.strip()
    template.items = [item.model_dump(mode="json") for item in payload.items]
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="template.updated",
        entity_type="invoice_template",
        entity_id=template.id,
        details={"name": template.name, "item_count": len(template.items)},
    )
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="A template with this name already exists.") from error
    db.refresh(template)
    return invoice_template_response(template)


@app.delete("/api/v1/templates/{template_id}", status_code=204)
def delete_invoice_template(
    template_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    template = db.query(InvoiceTemplate).filter(
        InvoiceTemplate.id == template_id,
        InvoiceTemplate.owner_user_id == user.id,
    ).first()
    if template is None:
        raise HTTPException(status_code=404, detail="Invoice template not found.")
    template_name = template.name
    db.delete(template)
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="template.deleted",
        entity_type="invoice_template",
        entity_id=template_id,
        details={"name": template_name},
    )
    db.commit()
    return None


@app.post("/api/v1/invoices/calculate")
def calculate_invoice(payload: InvoiceCalculationRequest):
    return calculate(payload)


@app.post("/api/v1/invoices", status_code=201)
def save_invoice(
    payload: InvoiceCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    calc = calculate(payload)
    seller_business = next(
        (
            business
            for business in db.query(Business).filter(Business.owner_id == user.id).all()
            if business.business_name.strip().casefold() == payload.seller_name.strip().casefold()
            and (
                not payload.seller_gstin
                or not business.gstin
                or business.gstin == payload.seller_gstin.strip().upper()
            )
        ),
        None,
    )
    saved_customer = None
    if payload.customer_id:
        if seller_business is None:
            raise HTTPException(
                status_code=422,
                detail="Create a seller business profile before linking a saved customer.",
            )
        saved_customer = (
            db.query(Customer)
            .filter(
                Customer.id == payload.customer_id,
                Customer.business_id == seller_business.id,
            )
            .first()
        )
        if saved_customer is None:
            raise HTTPException(status_code=404, detail="Customer not found for this business.")
    invoice = Invoice(
        seller_user_id=user.id,
        seller_business_id=seller_business.id if seller_business else None,
        invoice_number=payload.invoice_number.strip(),
        invoice_date=payload.invoice_date,
        seller_name=payload.seller_name.strip(),
        seller_gstin=payload.seller_gstin.strip().upper() if payload.seller_gstin else None,
        seller_state=payload.seller_state.strip(),
        seller_address=payload.seller_address.strip() if payload.seller_address else None,
        customer_name=saved_customer.customer_name if saved_customer else payload.customer_name.strip(),
        customer_gstin=(
            saved_customer.gstin
            if saved_customer and saved_customer.gstin
            else payload.customer_gstin.strip().upper() if payload.customer_gstin else None
        ),
        customer_email=(
            saved_customer.email
            if saved_customer and saved_customer.email
            else payload.customer_email.strip() if payload.customer_email else None
        ),
        customer_address=(
            saved_customer.billing_address
            if saved_customer and saved_customer.billing_address
            else payload.customer_address.strip() if payload.customer_address else None
        ),
        place_of_supply_state=payload.place_of_supply_state.strip(),
        tax_mode=calc["tax_mode"],
        override_reason=payload.override_reason.strip() if payload.override_reason else None,
        **calc["summary"],
        status="pending",
    )
    if saved_customer:
        invoice.saved_customers.append(saved_customer)
    for item in calc["items"]:
        invoice.items.append(InvoiceItemModel(
            description=item["description"],
            hsn_sac=item["hsn_sac"],
            quantity=item["quantity"],
            unit_price=item["unit_price"],
            discount_amount=item["discount_amount"],
            gst_rate=item["gst_rate"],
            taxable_value=item["taxable_value"],
            cgst_amount=item["cgst"],
            sgst_amount=item["sgst"],
            igst_amount=item["igst"],
            total_gst=item["total_gst"],
            line_total=item["line_total"],
        ))
    db.add(invoice)
    try:
        db.flush()
        record_audit_event(
            db,
            owner_user_id=user.id,
            actor_user_id=user.id,
            action="invoice.created",
            entity_type="invoice",
            entity_id=invoice.id,
            invoice_id=invoice.id,
            details={"status": invoice.status, "item_count": len(invoice.items)},
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail="Invoice number already exists for this seller.") from error
    db.refresh(invoice)
    return {
        "id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date.isoformat(),
        "seller_name": invoice.seller_name,
        "customer_name": invoice.customer_name,
        "tax_mode": invoice.tax_mode,
        "status": invoice.status,
        "summary": invoice_summary(invoice),
        "items_count": len(invoice.items),
    }


@app.get("/api/v1/invoices")
def get_invoices(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = (
        db.query(Invoice)
        .options(selectinload(Invoice.items))
        .filter(Invoice.seller_user_id == user.id)
    )
    invoices = query.order_by(Invoice.created_at.desc(), Invoice.id.desc()).all()
    return [{
        "id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date.isoformat(),
        "seller_name": invoice.seller_name,
        "customer_name": invoice.customer_name,
        "tax_mode": invoice.tax_mode,
        "grand_total": invoice.grand_total,
        "total_gst": invoice.total_gst,
        "status": invoice.status,
        "items_count": len(invoice.items),
        "created_at": invoice.created_at,
    } for invoice in invoices]


@app.get("/api/v1/invoices/{invoice_id}")
def get_invoice(
    invoice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return invoice_details(find_owned_invoice(db, invoice_id, user), include_accounting=True)


@app.put("/api/v1/invoices/{invoice_id}")
def revise_invoice(
    invoice_id: str,
    payload: InvoiceUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = (
        db.query(Invoice)
        .options(
            selectinload(Invoice.items),
            selectinload(Invoice.saved_customers),
        )
        .filter(Invoice.id == invoice_id, Invoice.seller_user_id == user.id)
        .with_for_update()
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if invoice.version != payload.expected_version:
        raise HTTPException(
            status_code=409,
            detail=f"Invoice has changed. Reload version {invoice.version} before revising it.",
        )
    if invoice.status in {"verified", "resolved"}:
        raise HTTPException(
            status_code=409,
            detail="Accepted or resolved invoices cannot be edited; create a separate corrective invoice.",
        )
    has_accounting_records = (
        db.query(InvoicePayment.id).filter(InvoicePayment.invoice_id == invoice.id).first()
        or db.query(AdjustmentNoteAllocation.id)
        .join(AdjustmentNote)
        .filter(
            AdjustmentNoteAllocation.invoice_id == invoice.id,
            AdjustmentNote.status == "issued",
        )
        .first()
    )
    if has_accounting_records:
        raise HTTPException(
            status_code=409,
            detail="Invoices with recorded payments or issued adjustment notes cannot be revised.",
        )

    calculation = calculate(payload)
    saved_customer = None
    if payload.customer_id:
        if invoice.seller_business_id is None:
            raise HTTPException(
                status_code=422,
                detail="A seller business profile is required to link a saved customer.",
            )
        saved_customer = (
            db.query(Customer)
            .filter(
                Customer.id == payload.customer_id,
                Customer.business_id == invoice.seller_business_id,
            )
            .first()
        )
        if saved_customer is None:
            raise HTTPException(status_code=404, detail="Customer not found for this business.")

    now = datetime.now(timezone.utc)
    previous_version = invoice.version
    db.add(InvoiceRevision(
        invoice_id=invoice.id,
        version=previous_version,
        actor_user_id=user.id,
        reason=payload.revision_reason,
        snapshot=invoice_revision_snapshot(invoice),
        created_at=now,
    ))

    invoice.invoice_number = payload.invoice_number.strip()
    invoice.invoice_date = payload.invoice_date
    invoice.seller_name = payload.seller_name.strip()
    invoice.seller_gstin = payload.seller_gstin.strip().upper() if payload.seller_gstin else None
    invoice.seller_state = payload.seller_state.strip()
    invoice.seller_address = payload.seller_address.strip() if payload.seller_address else None
    invoice.customer_name = payload.customer_name.strip()
    invoice.customer_gstin = payload.customer_gstin.strip().upper() if payload.customer_gstin else None
    invoice.customer_email = payload.customer_email.strip() if payload.customer_email else None
    invoice.customer_address = payload.customer_address.strip() if payload.customer_address else None
    invoice.saved_customers = [saved_customer] if saved_customer else []
    invoice.place_of_supply_state = payload.place_of_supply_state.strip()
    invoice.tax_mode = calculation["tax_mode"]
    invoice.override_reason = payload.override_reason.strip() if payload.override_reason else None
    for field, value in calculation["summary"].items():
        setattr(invoice, field, value)
    invoice.items.clear()
    for item in calculation["items"]:
        invoice.items.append(InvoiceItemModel(
            description=item["description"],
            hsn_sac=item["hsn_sac"],
            quantity=item["quantity"],
            unit_price=item["unit_price"],
            discount_amount=item["discount_amount"],
            gst_rate=item["gst_rate"],
            taxable_value=item["taxable_value"],
            cgst_amount=item["cgst"],
            sgst_amount=item["sgst"],
            igst_amount=item["igst"],
            total_gst=item["total_gst"],
            line_total=item["line_total"],
        ))
    invoice.version += 1

    active_shares = db.query(SharedInvoice).filter(
        SharedInvoice.invoice_id == invoice.id,
        SharedInvoice.is_active.is_(True),
    ).all()
    for share in active_shares:
        share.is_active = False
    invoice.customer_user_id = None

    open_issues = db.query(Discrepancy).filter(
        Discrepancy.invoice_id == invoice.id,
        Discrepancy.status == "open",
    ).all()
    invoice.status = "disputed" if open_issues else "pending"
    for issue in open_issues:
        db.add(DisputeHistory(
            discrepancy_id=issue.id,
            actor_user_id=user.id,
            action="seller_updated",
            comment=f"Invoice revision v{invoice.version}: {payload.revision_reason}",
            created_at=now,
        ))

    try:
        db.flush()
        record_audit_event(
            db,
            owner_user_id=user.id,
            actor_user_id=user.id,
            action="invoice.revised",
            entity_type="invoice",
            entity_id=invoice.id,
            invoice_id=invoice.id,
            details={
                "previous_version": previous_version,
                "version": invoice.version,
                "reason": payload.revision_reason,
                "invalidated_shares": len(active_shares),
            },
        )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Invoice number already exists for this seller.",
        ) from error
    db.refresh(invoice)
    return invoice_details(invoice, include_accounting=True)


@app.get("/api/v1/invoices/{invoice_id}/revisions")
def list_invoice_revisions(
    invoice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    find_owned_invoice(db, invoice_id, user)
    revisions = (
        db.query(InvoiceRevision)
        .filter(InvoiceRevision.invoice_id == invoice_id)
        .order_by(InvoiceRevision.version.desc())
        .all()
    )
    return [{
        "id": revision.id,
        "version": revision.version,
        "reason": revision.reason,
        "snapshot": revision.snapshot,
        "created_at": revision.created_at,
    } for revision in revisions]


def payment_response(payment: InvoicePayment) -> dict:
    return {
        "id": payment.id,
        "invoice_id": payment.invoice_id,
        "amount": payment.amount,
        "paid_on": payment.paid_on.isoformat(),
        "method": payment.method,
        "reference": payment.reference,
        "notes": payment.notes,
        "created_at": payment.created_at,
    }


def adjustment_note_response(note: AdjustmentNote) -> dict:
    return {
        "id": note.id,
        "note_number": note.note_number,
        "note_type": note.note_type,
        "reason": note.reason,
        "description": note.description,
        "issue_date": note.issue_date.isoformat(),
        "status": note.status,
        "tax_reduction_claimed": note.tax_reduction_claimed,
        "tax_incidence_passed": note.tax_incidence_passed,
        "annual_return_not_furnished": note.annual_return_not_furnished,
        "annual_return_filed_on": (
            note.annual_return_filed_on.isoformat() if note.annual_return_filed_on else None
        ),
        "summary": {
            "taxable_total": note.taxable_total,
            "cgst_total": note.cgst_total,
            "sgst_total": note.sgst_total,
            "igst_total": note.igst_total,
            "total_gst": note.total_gst,
            "grand_total": note.grand_total,
        },
        "allocations": [{
            "invoice_id": allocation.invoice_id,
            "invoice_number": allocation.invoice.invoice_number,
            "taxable_total": allocation.taxable_total,
            "cgst_total": allocation.cgst_total,
            "sgst_total": allocation.sgst_total,
            "igst_total": allocation.igst_total,
            "total_gst": allocation.total_gst,
            "grand_total": allocation.grand_total,
            "lines": [{
                "id": line.id,
                "source_item_id": line.source_item_id,
                "description": line.description,
                "quantity": line.quantity,
                "unit_price": line.unit_price,
                "discount_amount": line.discount_amount,
                "taxable_value": line.taxable_value,
                "gst_rate": line.gst_rate,
                "cgst_amount": line.cgst_amount,
                "sgst_amount": line.sgst_amount,
                "igst_amount": line.igst_amount,
                "total_gst": line.total_gst,
                "line_total": line.line_total,
            } for line in allocation.lines],
        } for allocation in note.allocations],
        "created_at": note.created_at,
    }


@app.post("/api/v1/invoices/{invoice_id}/payments", status_code=201)
def record_invoice_payment(
    invoice_id: str,
    payload: InvoicePaymentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = (
        db.query(Invoice)
        .filter(Invoice.id == invoice_id, Invoice.seller_user_id == user.id)
        .with_for_update()
        .first()
    )
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    payment = InvoicePayment(
        invoice_id=invoice.id,
        owner_user_id=user.id,
        created_by_user_id=user.id,
        amount=money(payload.amount),
        paid_on=payload.paid_on,
        method=payload.method,
        reference=payload.reference.strip() if payload.reference else None,
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(payment)
    db.flush()
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="invoice.payment_recorded",
        entity_type="invoice_payment",
        entity_id=payment.id,
        invoice_id=invoice.id,
        details={"amount": str(payment.amount), "method": payment.method},
    )
    db.commit()
    db.refresh(payment)
    return payment_response(payment)


@app.get("/api/v1/invoices/{invoice_id}/payments")
def list_invoice_payments(
    invoice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    find_owned_invoice(db, invoice_id, user)
    payments = (
        db.query(InvoicePayment)
        .filter(InvoicePayment.invoice_id == invoice_id, InvoicePayment.owner_user_id == user.id)
        .order_by(InvoicePayment.paid_on.desc(), InvoicePayment.created_at.desc())
        .all()
    )
    return [payment_response(payment) for payment in payments]


@app.post("/api/v1/adjustment-notes", status_code=201)
def issue_adjustment_note(
    payload: AdjustmentNoteCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoices: dict[str, Invoice] = {}
    for allocation_input in payload.allocations:
        invoice = (
            db.query(Invoice)
            .options(selectinload(Invoice.items))
            .filter(
                Invoice.id == allocation_input.invoice_id,
                Invoice.seller_user_id == user.id,
            )
            .with_for_update()
            .first()
        )
        if invoice is None:
            raise HTTPException(status_code=404, detail="A source invoice was not found.")
        invoices[invoice.id] = invoice

    source_invoices = list(invoices.values())
    first_invoice = source_invoices[0]
    same_customer = lambda invoice: (
        invoice.customer_gstin.strip().upper() if invoice.customer_gstin else None,
        invoice.customer_email.strip().casefold() if invoice.customer_email else None,
        invoice.customer_name.strip().casefold(),
    )
    same_seller = lambda invoice: (
        invoice.seller_business_id,
        invoice.seller_gstin.strip().upper() if invoice.seller_gstin else None,
        invoice.seller_name.strip().casefold(),
    )
    same_fiscal_year = lambda invoice: (
        invoice.invoice_date.year if invoice.invoice_date.month >= 4
        else invoice.invoice_date.year - 1
    )
    if any(
        same_customer(invoice) != same_customer(first_invoice)
        or same_seller(invoice) != same_seller(first_invoice)
        or same_fiscal_year(invoice) != same_fiscal_year(first_invoice)
        or invoice.tax_mode != first_invoice.tax_mode
        or invoice.place_of_supply_state.strip().casefold()
        != first_invoice.place_of_supply_state.strip().casefold()
        for invoice in source_invoices[1:]
    ):
        raise HTTPException(
            status_code=422,
            detail="A note may group only invoices for the same seller, recipient, financial year, and place-of-supply tax treatment.",
        )
    if payload.issue_date < max(invoice.invoice_date for invoice in source_invoices):
        raise HTTPException(
            status_code=422,
            detail="An adjustment note cannot be issued before any source invoice.",
        )

    source_fy = same_fiscal_year(first_invoice)
    reduction_deadline = date(source_fy + 1, 11, 30)
    if payload.tax_reduction_claimed:
        if payload.note_type != "credit":
            raise HTTPException(status_code=422, detail="Only credit notes can claim an output-tax reduction.")
        if payload.tax_incidence_passed is not False:
            raise HTTPException(
                status_code=422,
                detail="Confirm that the tax and interest incidence was not passed to another person.",
            )
        if payload.annual_return_not_furnished is not True:
            raise HTTPException(
                status_code=422,
                detail="Confirm that the relevant annual return had not been furnished before this note was issued.",
            )
        if payload.issue_date > reduction_deadline:
            raise HTTPException(
                status_code=422,
                detail=f"The Section 34 reporting deadline for these invoices is {reduction_deadline.isoformat()}.",
            )
        if payload.annual_return_filed_on and payload.issue_date > payload.annual_return_filed_on:
            raise HTTPException(
                status_code=422,
                detail="A credit-note tax reduction cannot be claimed after the relevant annual return was furnished.",
            )

    reason_labels = {
        "overcharged": "Overcharged value or tax",
        "goods_returned": "Goods returned",
        "goods_deficient": "Goods or services deficient",
        "undercharged": "Undercharged value or tax",
    }
    note = AdjustmentNote(
        owner_user_id=user.id,
        created_by_user_id=user.id,
        note_number=payload.note_number,
        note_type=payload.note_type,
        reason=payload.reason,
        description=payload.description,
        issue_date=payload.issue_date,
        status="issued",
        tax_reduction_claimed=payload.tax_reduction_claimed,
        tax_incidence_passed=payload.tax_incidence_passed,
        annual_return_not_furnished=payload.annual_return_not_furnished,
        annual_return_filed_on=payload.annual_return_filed_on,
        taxable_total=ZERO,
        cgst_total=ZERO,
        sgst_total=ZERO,
        igst_total=ZERO,
        total_gst=ZERO,
        grand_total=ZERO,
    )
    note_totals = {
        "taxable_total": ZERO,
        "cgst_total": ZERO,
        "sgst_total": ZERO,
        "igst_total": ZERO,
        "total_gst": ZERO,
        "grand_total": ZERO,
    }

    for allocation_input in payload.allocations:
        invoice = invoices[allocation_input.invoice_id]
        source_items = {item.id: item for item in invoice.items}
        allocation_totals = {name: ZERO for name in note_totals}
        allocation = AdjustmentNoteAllocation(
            invoice=invoice,
            taxable_total=ZERO,
            cgst_total=ZERO,
            sgst_total=ZERO,
            igst_total=ZERO,
            total_gst=ZERO,
            grand_total=ZERO,
        )
        for line_input in allocation_input.lines:
            source_item = source_items.get(line_input.source_item_id)
            if source_item is None:
                raise HTTPException(status_code=422, detail="An adjustment line must reference an item on its source invoice.")
            gross = money(line_input.quantity * line_input.unit_price)
            if line_input.discount_amount > gross:
                raise HTTPException(status_code=422, detail="Line discount cannot exceed its gross value.")
            if line_input.taxable_value > money(gross - line_input.discount_amount):
                raise HTTPException(
                    status_code=422,
                    detail="Taxable value cannot exceed quantity × unit price minus discount.",
                )
            if payload.note_type == "credit":
                previous_credit = (
                    db.query(AdjustmentNoteLine)
                    .join(AdjustmentNoteAllocation)
                    .join(AdjustmentNote)
                    .filter(
                        AdjustmentNoteLine.source_item_id == source_item.id,
                        AdjustmentNote.note_type == "credit",
                        AdjustmentNote.status == "issued",
                    )
                    .all()
                )
                used_quantity = sum((line.quantity for line in previous_credit), ZERO)
                used_taxable = sum((line.taxable_value for line in previous_credit), ZERO)
                if (
                    line_input.quantity > source_item.quantity - used_quantity
                    or line_input.taxable_value > source_item.taxable_value - used_taxable
                ):
                    raise HTTPException(
                        status_code=409,
                        detail="Credit-note quantity or taxable value exceeds the remaining unadjusted source line.",
                    )
            tax = money(line_input.taxable_value * source_item.gst_rate / ONE_HUNDRED)
            cgst = money(tax / Decimal("2")) if invoice.tax_mode == "intra" else ZERO
            sgst = tax - cgst if invoice.tax_mode == "intra" else ZERO
            igst = tax if invoice.tax_mode == "inter" else ZERO
            line_total = money(line_input.taxable_value + tax)
            line = AdjustmentNoteLine(
                source_item=source_item,
                description=source_item.description,
                quantity=line_input.quantity,
                unit_price=money(line_input.unit_price),
                discount_amount=money(line_input.discount_amount),
                taxable_value=money(line_input.taxable_value),
                gst_rate=source_item.gst_rate,
                cgst_amount=cgst,
                sgst_amount=sgst,
                igst_amount=igst,
                total_gst=tax,
                line_total=line_total,
            )
            allocation.lines.append(line)
            allocation_totals["taxable_total"] += line.taxable_value
            allocation_totals["cgst_total"] += cgst
            allocation_totals["sgst_total"] += sgst
            allocation_totals["igst_total"] += igst
            allocation_totals["total_gst"] += tax
            allocation_totals["grand_total"] += line_total
        for name, value in allocation_totals.items():
            setattr(allocation, name, money(value))
            note_totals[name] += value
        note.allocations.append(allocation)

    for name, value in note_totals.items():
        setattr(note, name, money(value))
    db.add(note)
    try:
        db.flush()
        for invoice in source_invoices:
            record_audit_event(
                db,
                owner_user_id=user.id,
                actor_user_id=user.id,
                action="adjustment_note.issued",
                entity_type="adjustment_note",
                entity_id=note.id,
                invoice_id=invoice.id,
                details={
                    "note_number": note.note_number,
                    "note_type": note.note_type,
                    "reason": reason_labels[note.reason],
                    "grand_total": str(note.grand_total),
                    "tax_reduction_claimed": note.tax_reduction_claimed,
                },
            )
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="The note number is already in use or the note allocation conflicts with existing records.",
        ) from error
    db.refresh(note)
    return adjustment_note_response(note)


@app.get("/api/v1/adjustment-notes")
def list_adjustment_notes(
    invoice_id: str | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = (
        db.query(AdjustmentNote)
        .options(
            selectinload(AdjustmentNote.allocations).selectinload(AdjustmentNoteAllocation.invoice),
            selectinload(AdjustmentNote.allocations).selectinload(AdjustmentNoteAllocation.lines),
        )
        .filter(AdjustmentNote.owner_user_id == user.id)
    )
    if invoice_id:
        find_owned_invoice(db, invoice_id, user)
        query = query.join(AdjustmentNoteAllocation).filter(
            AdjustmentNoteAllocation.invoice_id == invoice_id
        )
    notes = query.order_by(AdjustmentNote.issue_date.desc(), AdjustmentNote.created_at.desc()).all()
    return [adjustment_note_response(note) for note in notes]


@app.get("/api/v1/adjustment-notes/{note_id}")
def get_adjustment_note(
    note_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    note = (
        db.query(AdjustmentNote)
        .options(
            selectinload(AdjustmentNote.allocations).selectinload(AdjustmentNoteAllocation.invoice),
            selectinload(AdjustmentNote.allocations).selectinload(AdjustmentNoteAllocation.lines),
        )
        .filter(AdjustmentNote.id == note_id, AdjustmentNote.owner_user_id == user.id)
        .first()
    )
    if note is None:
        raise HTTPException(status_code=404, detail="Adjustment note not found.")
    return adjustment_note_response(note)


@app.get("/api/v1/adjustment-notes/{note_id}/pdf")
def download_adjustment_note_pdf(
    note_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    note = (
        db.query(AdjustmentNote)
        .options(
            selectinload(AdjustmentNote.allocations).selectinload(AdjustmentNoteAllocation.invoice),
            selectinload(AdjustmentNote.allocations).selectinload(AdjustmentNoteAllocation.lines),
        )
        .filter(AdjustmentNote.id == note_id, AdjustmentNote.owner_user_id == user.id)
        .first()
    )
    if note is None:
        raise HTTPException(status_code=404, detail="Adjustment note not found.")
    first_invoice = note.allocations[0].invoice
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=10 * mm,
        leftMargin=10 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=f"{note.note_type.title()} Note {note.note_number}",
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name="AdjustmentTitle",
        parent=styles["Title"],
        alignment=0,
        textColor=colors.HexColor("#1d4ed8"),
    ))
    styles.add(ParagraphStyle(name="AdjustmentSmall", parent=styles["Normal"], fontSize=8, leading=11))

    def safe_paragraph(value, style="Normal"):
        text_value = escape(str(value or "—")).replace("\n", "<br/>")
        return Paragraph(text_value, styles[style])

    def amount(value):
        return f"INR {Decimal(value or 0):,.2f}"

    story = [
        Paragraph(f"{note.note_type.upper()} NOTE", styles["AdjustmentTitle"]),
        Spacer(1, 8),
        Table([
            [
                safe_paragraph(
                    f"{first_invoice.seller_name}<br/>{first_invoice.seller_address or ''}"
                    f"<br/>GSTIN: {first_invoice.seller_gstin or '—'}"
                    f"<br/>State: {first_invoice.seller_state}",
                    "AdjustmentSmall",
                ),
                safe_paragraph(
                    f"Note No: {note.note_number}<br/>Date: {note.issue_date.isoformat()}"
                    f"<br/>Reason: {note.reason.replace('_', ' ')}",
                    "AdjustmentSmall",
                ),
            ],
            [
                safe_paragraph(
                    f"Recipient: {first_invoice.customer_name}<br/>{first_invoice.customer_address or ''}"
                    f"<br/>GSTIN: {first_invoice.customer_gstin or '—'}",
                    "AdjustmentSmall",
                ),
                safe_paragraph(f"Place of supply: {first_invoice.place_of_supply_state}", "AdjustmentSmall"),
            ],
        ], colWidths=[95 * mm, 95 * mm], style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("LINEBELOW", (0, 1), (-1, 1), 0.7, colors.HexColor("#2563eb")),
        ])),
        Spacer(1, 8),
        safe_paragraph(f"<b>Details:</b> {note.description}", "AdjustmentSmall"),
        Spacer(1, 8),
    ]

    rows = [[
        "Description", "Qty", "Unit price", "Discount", "Taxable", "Rate",
        "CGST", "SGST", "IGST", "Total",
    ]]
    allocation_header_rows = []
    for allocation in note.allocations:
        allocation_header_rows.append(len(rows))
        rows.append([safe_paragraph(
            f"<b>Against invoice {allocation.invoice.invoice_number} "
            f"({allocation.invoice.invoice_date.isoformat()})</b>",
            "AdjustmentSmall",
        ), "", "", "", "", "", "", "", "", ""])
        for line in allocation.lines:
            rows.append([
                safe_paragraph(line.description, "AdjustmentSmall"),
                f"{line.quantity:,.3f}",
                amount(line.unit_price),
                amount(line.discount_amount),
                amount(line.taxable_value),
                f"{line.gst_rate:g}%",
                amount(line.cgst_amount),
                amount(line.sgst_amount),
                amount(line.igst_amount),
                amount(line.line_total),
            ])
    item_table = Table(
        rows,
        colWidths=[47 * mm, 12 * mm, 18 * mm, 15 * mm, 20 * mm, 10 * mm, 16 * mm, 16 * mm, 16 * mm, 20 * mm],
        repeatRows=1,
    )
    table_styles = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eff6ff")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 6),
        ("LEADING", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for row_index in allocation_header_rows:
        table_styles.extend([
            ("SPAN", (0, row_index), (-1, row_index)),
            ("FONTNAME", (0, row_index), (-1, row_index), "Helvetica-Bold"),
            ("BACKGROUND", (0, row_index), (-1, row_index), colors.HexColor("#f8fafc")),
        ])
    item_table.setStyle(TableStyle(table_styles))
    story.extend([item_table, Spacer(1, 10)])
    totals = Table([
        ["Taxable amount", amount(note.taxable_total)],
        ["CGST", amount(note.cgst_total)],
        ["SGST", amount(note.sgst_total)],
        ["IGST", amount(note.igst_total)],
        ["Total GST", amount(note.total_gst)],
        ["Note total", amount(note.grand_total)],
    ], colWidths=[38 * mm, 38 * mm], hAlign="RIGHT")
    totals.setStyle(TableStyle([
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor("#2563eb")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.extend([
        totals,
        Spacer(1, 18),
        safe_paragraph("Authorized signature / digital signature: ________________________________", "AdjustmentSmall"),
        Spacer(1, 8),
        safe_paragraph(
            "The supplier must determine and report the applicable GST treatment under current law. "
            "This document does not file or amend a GST return.",
            "AdjustmentSmall",
        ),
    ])
    document.build(story)
    safe_number = re.sub(r"[^A-Za-z0-9._-]", "-", note.note_number).strip("-.") or note.id
    return Response(
        content=buffer.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{note.note_type}-note-{safe_number}.pdf"'},
    )


@app.get("/api/v1/invoices/{invoice_id}/pdf")
def download_invoice_pdf(
    invoice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = find_owned_invoice(db, invoice_id, user)
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"Invoice {invoice.invoice_number}",
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="InvoiceTitle", parent=styles["Title"], alignment=0, textColor=colors.HexColor("#1d4ed8")))
    styles.add(ParagraphStyle(name="Right", parent=styles["Normal"], alignment=TA_RIGHT))
    styles.add(ParagraphStyle(name="Small", parent=styles["Normal"], fontSize=8, leading=11))

    def safe_paragraph(value, style="Normal"):
        text_value = escape(str(value or "—")).replace("\n", "<br/>")
        return Paragraph(text_value, styles[style])

    def amount(value):
        return f"INR {Decimal(value or 0):,.2f}"

    story = [
        Paragraph("TAX INVOICE", styles["InvoiceTitle"]),
        Spacer(1, 8),
        Table([
            [safe_paragraph(invoice.seller_name, "Heading2"), safe_paragraph(f"Invoice No: {invoice.invoice_number}<br/>Date: {invoice.invoice_date.isoformat()}", "Right")],
            [safe_paragraph(f"{invoice.seller_address or ''}<br/>GSTIN: {invoice.seller_gstin or '—'}<br/>State: {invoice.seller_state}", "Small"), safe_paragraph(f"Bill To: {invoice.customer_name}<br/>{invoice.customer_address or ''}<br/>GSTIN: {invoice.customer_gstin or '—'}<br/>Place of Supply: {invoice.place_of_supply_state}", "Small")],
        ], colWidths=[86 * mm, 86 * mm], style=TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LINEBELOW", (0, 1), (-1, 1), 0.7, colors.HexColor("#2563eb")),
        ])),
        Spacer(1, 14),
    ]

    rows = [[
        "Description", "HSN/SAC", "Qty", "Unit Price", "GST %", "Taxable", "GST", "Line Total",
    ]]
    for item in invoice.items:
        rows.append([
            safe_paragraph(item.description, "Small"),
            safe_paragraph(item.hsn_sac or "—", "Small"),
            f"{item.quantity:,.3f}",
            amount(item.unit_price),
            f"{item.gst_rate:g}%",
            amount(item.taxable_value),
            amount(item.total_gst),
            amount(item.line_total),
        ])
    item_table = Table(rows, colWidths=[42 * mm, 16 * mm, 14 * mm, 23 * mm, 12 * mm, 23 * mm, 20 * mm, 24 * mm], repeatRows=1)
    item_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eff6ff")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("LEADING", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([item_table, Spacer(1, 14)])

    tax_rows = [
        ["Taxable amount", amount(invoice.taxable_total)],
        ["CGST", amount(invoice.cgst_total)],
        ["SGST", amount(invoice.sgst_total)],
        ["IGST", amount(invoice.igst_total)],
        ["Total GST", amount(invoice.total_gst)],
        ["Grand Total", amount(invoice.grand_total)],
    ]
    totals = Table(tax_rows, colWidths=[38 * mm, 38 * mm], hAlign="RIGHT")
    totals.setStyle(TableStyle([
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor("#2563eb")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(totals)
    document.build(story)
    safe_number = re.sub(r"[^A-Za-z0-9._-]", "-", invoice.invoice_number).strip("-.") or invoice.id
    return Response(
        content=buffer.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="invoice-{safe_number}.pdf"'},
    )


MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
DOCUMENT_TYPES = {
    "application/pdf": b"%PDF-",
    "image/jpeg": b"\xff\xd8\xff",
    "image/png": b"\x89PNG\r\n\x1a\n",
}


def document_metadata(document: InvoiceDocument) -> dict:
    return {
        "id": document.id,
        "invoice_id": document.invoice_id,
        "filename": document.filename,
        "content_type": document.content_type,
        "category": document.category,
        "byte_size": document.byte_size,
        "created_at": document.created_at,
    }


def document_extraction_response(extraction: DocumentExtraction) -> dict:
    confidence_scores = [field["confidence"] for field in extraction.fields]
    has_local_model_candidates = any(
        field.get("confidence_basis") == "local_model_estimate"
        for field in extraction.fields
    )
    return {
        "id": extraction.id,
        "invoice_id": extraction.invoice_id,
        "document_id": extraction.document_id,
        "status": extraction.status,
        "extraction_method": extraction.extraction_method,
        "engine_version": extraction.engine_version,
        "fields": extraction.fields,
        "missing_fields": extraction.missing_fields,
        "unsupported_fields": extraction.unsupported_fields,
        "overall_confidence": (
            round(sum(confidence_scores) / len(confidence_scores), 3)
            if confidence_scores
            else None
        ),
        "confidence_note": (
            "Includes uncalibrated local-model estimates; review every source excerpt."
            if has_local_model_candidates
            else "Rule-based indicator, not a calibrated probability; review source evidence."
        ),
        "created_at": extraction.created_at,
    }


def _tesseract_text(image: Image.Image) -> tuple[str, str]:
    try:
        version = str(pytesseract.get_tesseract_version()).splitlines()[0][:50]
        text = pytesseract.image_to_string(image, lang="eng", timeout=30)
    except pytesseract.pytesseract.TesseractNotFoundError as error:
        raise HTTPException(
            status_code=503,
            detail="Local Tesseract OCR is unavailable. Install Tesseract or configure TESSERACT_CMD.",
        ) from error
    except pytesseract.pytesseract.TesseractError as error:
        raise HTTPException(status_code=422, detail="OCR could not process this document.") from error
    return text, version


def _ocr_pdf_page(page: fitz.Page) -> tuple[str, str]:
    page_area = page.rect.width * page.rect.height
    if page_area <= 0 or page_area * 4 > MAX_RENDER_PIXELS:
        raise HTTPException(
            status_code=413,
            detail="PDF page dimensions exceed the local OCR limit.",
        )
    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    return _tesseract_text(image)


def _is_line_item_header(line: str) -> bool:
    normalized = re.sub(r"[^a-z%]+", " ", line.casefold()).strip()
    has_description = re.search(r"\b(description|item|product)\b", normalized)
    has_quantity = re.search(r"\b(qty|quantity)\b", normalized)
    has_price = re.search(r"\b(unit price|price|rate)\b", normalized)
    has_gst_rate = "gst %" in normalized or re.search(r"\bgst\s+rate\b", normalized)
    return bool(has_description and has_quantity and has_price and has_gst_rate)


def extract_text_line_items(
    text: str,
    *,
    source: str,
    confidence: float,
    confidence_basis: str,
) -> list[dict[str, object]]:
    lines = text.splitlines()
    header_indexes = [
        index for index, line in enumerate(lines)
        if _is_line_item_header(line)
    ]
    if not header_indexes:
        return []

    quantity_pattern = r"[0-9][0-9,]*(?:\.[0-9]{1,3})?"
    amount_pattern = r"(?:INR\s*|₹\s*)?[0-9][0-9,]*(?:\.[0-9]{1,2})?"
    rate_pattern = r"(?:0|5|12|18|28)(?:\.0{1,2})?%"
    row_pattern = re.compile(
        rf"^\s*(?P<description>.+?)\s+"
        rf"(?:(?P<hsn_sac>[0-9]{{4,8}})\s+)?"
        rf"(?P<quantity>{quantity_pattern})\s+"
        rf"(?P<unit_price>{amount_pattern})\s+"
        rf"(?P<gst_rate>{rate_pattern})"
        rf"(?:\s+(?P<taxable_value>{amount_pattern})"
        rf"\s+(?P<total_gst>{amount_pattern})"
        rf"\s+(?P<line_total>{amount_pattern}))?\s*$",
        re.IGNORECASE,
    )
    items = []
    for header_index in header_indexes:
        for line_number, raw_line in enumerate(lines[header_index + 1:], start=header_index + 2):
            line = raw_line.strip()
            match = row_pattern.fullmatch(line)
            if not match:
                continue
            description = match.group("description").strip()
            if not description or description.casefold() in {"total", "subtotal", "grand total"}:
                continue
            values = {
                name: match.group(name).strip()
                for name in (
                    "description", "hsn_sac", "quantity", "unit_price",
                    "gst_rate", "taxable_value", "total_gst", "line_total",
                )
                if match.group(name) is not None
            }
            items.append({
                "value": values,
                "confidence": confidence,
                "confidence_basis": confidence_basis,
                "evidence": f"{source} line {line_number}: {line}"[:500],
            })
    return items


def _header_column_indices(rows: list[list[str | None]]) -> tuple[int, dict[str, int]] | None:
    for row_index, row in enumerate(rows[:3]):
        headers = [(cell or "").strip().casefold() for cell in row]
        indices = {}
        for column, header in enumerate(headers):
            normalized = re.sub(r"[^a-z%]", "", header)
            if normalized.startswith("description") or normalized in {"item", "product"}:
                indices.setdefault("description", column)
            elif normalized.startswith("hsn"):
                indices.setdefault("hsn_sac", column)
            elif "quantity" in normalized or normalized.endswith("qty"):
                indices.setdefault("quantity", column)
            elif "unitprice" in normalized:
                indices.setdefault("unit_price", column)
            elif "gst" in normalized and "%" in header:
                indices.setdefault("gst_rate", column)
            elif normalized.startswith("taxable"):
                indices.setdefault("taxable_value", column)
            elif "discount" in normalized:
                indices.setdefault("discount_amount", column)
            elif normalized == "gst":
                indices.setdefault("total_gst", column)
            elif "linetotal" in normalized:
                indices.setdefault("line_total", column)
        if {"description", "quantity", "unit_price", "gst_rate"}.issubset(indices):
            return row_index, indices
    return None


def extract_pdf_line_items(page: fitz.Page, page_number: int) -> list[dict[str, object]]:
    items = []
    for table in page.find_tables().tables:
        rows = table.extract()
        header = _header_column_indices(rows)
        if header is None:
            continue
        header_index, columns = header
        for row in rows[header_index + 1:]:
            cells = [(cell or "").strip() for cell in row]
            def value(column_name: str) -> str | None:
                column = columns.get(column_name)
                return cells[column] if column is not None and column < len(cells) and cells[column] else None

            description = value("description")
            quantity = value("quantity")
            unit_price = value("unit_price")
            gst_rate = value("gst_rate")
            if (
                not description
                or description.casefold() in {"total", "subtotal", "grand total"}
                or not quantity
                or not unit_price
                or not gst_rate
            ):
                continue
            numeric_cells = (
                (quantity, r"[0-9][0-9,]*(?:\.[0-9]{1,3})?"),
                (unit_price, r"(?:INR\s*|₹\s*)?[0-9][0-9,]*(?:\.[0-9]{1,2})?"),
                (gst_rate, r"[0-9]+(?:\.[0-9]{1,2})?%"),
            )
            if any(not re.fullmatch(pattern, cell, re.IGNORECASE) for cell, pattern in numeric_cells):
                continue
            structured_values = {
                name: value(name)
                for name in (
                    "description", "hsn_sac", "quantity", "unit_price", "discount_amount",
                    "gst_rate", "taxable_value", "total_gst", "line_total",
                )
                if value(name) is not None
            }
            items.append({
                "value": structured_values,
                "confidence": 0.78,
                "confidence_basis": "table_layout_heuristic",
                "evidence": f"PDF page {page_number}, table row: {' | '.join(cells)}"[:500],
            })
    return items


def extract_document_text(
    document: InvoiceDocument,
) -> tuple[str, str, str | None, list[dict[str, object]]]:
    if document.content_type == "application/pdf":
        try:
            pdf = fitz.open(stream=document.file_data, filetype="pdf")
        except (fitz.FileDataError, RuntimeError, ValueError) as error:
            raise HTTPException(status_code=422, detail="Uploaded PDF could not be parsed.") from error
        with pdf:
            if pdf.is_encrypted:
                raise HTTPException(status_code=422, detail="Encrypted PDFs cannot be extracted.")
            if pdf.page_count == 0:
                raise HTTPException(status_code=422, detail="PDF contains no pages.")
            if pdf.page_count > MAX_DOCUMENT_PAGES:
                raise HTTPException(status_code=413, detail="PDF exceeds the 20-page extraction limit.")
            extracted_pages = []
            line_items = []
            methods = set()
            engine_version = None
            for page_number, page in enumerate(pdf, start=1):
                page_text = page.get_text("text").strip()
                page_used_ocr = False
                if page_text:
                    methods.add("pdf_text")
                else:
                    page_text, engine_version = _ocr_pdf_page(page)
                    methods.add("tesseract_ocr")
                    page_used_ocr = True
                if page_text:
                    page_items = extract_pdf_line_items(page, page_number)
                    if not page_items:
                        source = f"Scanned PDF page {page_number}" if page_used_ocr else f"PDF page {page_number}"
                        page_items = extract_text_line_items(
                            page_text,
                            source=source,
                            confidence=0.62 if page_used_ocr else 0.70,
                            confidence_basis=(
                                "ocr_table_row_pattern"
                                if page_used_ocr
                                else "pdf_text_row_pattern"
                            ),
                        )
                    line_items.extend(page_items)
                extracted_pages.append(page_text)
                if sum(map(len, extracted_pages)) > MAX_EXTRACTED_TEXT_CHARS:
                    raise HTTPException(status_code=413, detail="Extracted text exceeds the 200 KB character limit.")
            method = "mixed" if len(methods) > 1 else next(iter(methods), "pdf_text")
            return "\n".join(extracted_pages), method, engine_version, line_items

    try:
        with Image.open(BytesIO(document.file_data)) as uploaded_image:
            if uploaded_image.width * uploaded_image.height > MAX_RENDER_PIXELS:
                raise HTTPException(status_code=413, detail="Image dimensions exceed the local OCR limit.")
            uploaded_image.load()
            image = ImageOps.exif_transpose(uploaded_image).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise HTTPException(status_code=422, detail="Uploaded image could not be parsed.") from error
    text, version = _tesseract_text(image)
    if len(text) > MAX_EXTRACTED_TEXT_CHARS:
        raise HTTPException(status_code=413, detail="Extracted text exceeds the 200 KB character limit.")
    line_items = extract_text_line_items(
        text,
        source="OCR",
        confidence=0.62,
        confidence_basis="ocr_table_row_pattern",
    )
    return text, "tesseract_ocr", version, line_items


def extract_invoice_fields(
    text: str,
    line_items: list[dict[str, object]],
) -> tuple[list[dict[str, object]], list[str], list[str]]:
    fields: list[dict[str, object]] = []
    found = set()
    for field_name, label_pattern, confidence in EXTRACTION_LABELS:
        if field_name == "invoice_date":
            value_pattern = r"(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})"
        elif field_name == "invoice_number":
            value_pattern = r"([A-Z0-9][A-Z0-9./_-]{0,99})"
        else:
            value_pattern = r"(?:₹|INR)?\s*([0-9][0-9,]*(?:\.\d{1,2})?)"
        match = re.search(
            rf"^\s*{label_pattern}\s*[:#-]\s*{value_pattern}",
            text,
            flags=re.IGNORECASE | re.MULTILINE,
        )
        if match:
            evidence = match.group(0).strip()[:250]
            fields.append({
                "field_name": field_name,
                "value": match.group(1).strip(),
                "confidence": confidence,
                "confidence_basis": "label_rule",
                "evidence": evidence,
            })
            found.add(field_name)

    upper_text = text.upper()
    for match in GSTIN_SEARCH_PATTERN.finditer(upper_text):
        value = match.group(0)
        line = next(
            (line.strip() for line in text.splitlines() if value in line.upper()),
            value,
        )
        fields.append({
            "field_name": "gstin",
            "value": value,
            "confidence": 0.98,
            "confidence_basis": "format_pattern",
            "evidence": line[:250],
        })
        found.add("gstin")
    for index, item in enumerate(line_items, start=1):
        fields.append({
            "field_name": f"line_item_{index}",
            **item,
        })
    unsupported_fields = [] if line_items else ["line_items"]
    missing = [field_name for field_name in REQUIRED_EXTRACTED_FIELDS if field_name not in found]
    return fields, missing, unsupported_fields


@app.get("/api/v1/invoices/{invoice_id}/documents")
def list_invoice_documents(
    invoice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = find_owned_invoice(db, invoice_id, user)
    return [document_metadata(document) for document in invoice.documents]


@app.post("/api/v1/invoices/{invoice_id}/documents", status_code=201)
async def upload_invoice_document(
    invoice_id: str,
    file: UploadFile = File(...),
    category: Literal["purchase_order", "quotation", "supporting"] = Form("supporting"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = find_owned_invoice(db, invoice_id, user)
    content_type = (file.content_type or "").lower()
    signature = DOCUMENT_TYPES.get(content_type)
    if signature is None:
        raise HTTPException(status_code=415, detail="Only PDF, JPEG, and PNG documents are allowed.")
    content = await file.read(MAX_DOCUMENT_BYTES + 1)
    if len(content) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Document exceeds the 10 MB upload limit.")
    if not content.startswith(signature):
        raise HTTPException(status_code=415, detail="Uploaded file content does not match its declared type.")
    filename = re.split(r"[\\/]", file.filename or "document")[-1]
    filename = re.sub(r"[^A-Za-z0-9._ -]", "_", filename).strip(" .")[:255] or "document"
    document = InvoiceDocument(
        invoice_id=invoice.id,
        uploaded_by_user_id=user.id,
        filename=filename,
        content_type=content_type,
        category=category,
        byte_size=len(content),
        file_data=content,
    )
    db.add(document)
    db.flush()
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="document.uploaded",
        entity_type="document",
        entity_id=document.id,
        invoice_id=invoice.id,
        details={
            "category": document.category,
            "content_type": document.content_type,
            "byte_size": document.byte_size,
        },
    )
    db.commit()
    db.refresh(document)
    return document_metadata(document)


@app.get("/api/v1/invoices/{invoice_id}/extractions")
def list_document_extractions(
    invoice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    find_owned_invoice(db, invoice_id, user)
    extractions = (
        db.query(DocumentExtraction)
        .filter(
            DocumentExtraction.invoice_id == invoice_id,
            DocumentExtraction.performed_by_user_id == user.id,
        )
        .order_by(DocumentExtraction.created_at.desc())
        .all()
    )
    return [document_extraction_response(extraction) for extraction in extractions]


@app.post("/api/v1/invoices/{invoice_id}/documents/{document_id}/extract", status_code=201)
def extract_uploaded_document(
    invoice_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = find_owned_invoice(db, invoice_id, user)
    document = db.query(InvoiceDocument).filter(
        InvoiceDocument.id == document_id,
        InvoiceDocument.invoice_id == invoice_id,
    ).first()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    text_content, method, engine_version, line_items = extract_document_text(document)
    fields, missing_fields, unsupported_fields = extract_invoice_fields(
        text_content,
        line_items,
    )
    if LOCAL_LLM_MODEL:
        ai_fields, ai_line_items = extract_local_model_candidates(
            text_content,
            LOCAL_LLM_MODEL,
            {
                "seller_name": invoice.seller_name,
                "seller_gstin": invoice.seller_gstin,
                "seller_state": invoice.seller_state,
                "customer_name": invoice.customer_name,
                "customer_gstin": invoice.customer_gstin,
                "place_of_supply_state": invoice.place_of_supply_state,
            },
        )
        for ai_field in ai_fields:
            existing = next(
                (field for field in fields if field["field_name"] == ai_field["field_name"]),
                None,
            )
            if existing is None:
                fields.append(ai_field)
                if ai_field["field_name"] in missing_fields:
                    missing_fields.remove(ai_field["field_name"])
            elif existing["value"] != ai_field["value"]:
                fields.append({
                    **ai_field,
                    "field_name": f"ai_candidate:{ai_field['field_name']}",
                })
                unsupported_fields.append(
                    f"conflicting_local_model_candidate:{ai_field['field_name']}"
                )

        existing_line_items = [
            field for field in fields
            if field["field_name"].startswith("line_item_")
        ]
        if ai_line_items and not existing_line_items:
            for index, item in enumerate(ai_line_items, start=1):
                fields.append({"field_name": f"line_item_{index}", **item})
            unsupported_fields = [
                field for field in unsupported_fields
                if field != "line_items"
            ]
        elif ai_line_items:
            unsupported_fields.append("local_model_line_items_not_added_rule_candidates")
        elif not ai_fields:
            unsupported_fields.append("local_model_returned_no_candidates")
        method = f"{method}+local_ai"

    extraction = DocumentExtraction(
        invoice_id=invoice_id,
        document_id=document.id,
        performed_by_user_id=user.id,
        status="completed" if fields else "no_text",
        extraction_method=method,
        engine_version=engine_version,
        fields=fields,
        missing_fields=missing_fields,
        unsupported_fields=unsupported_fields,
    )
    db.add(extraction)
    db.flush()
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="document.extracted",
        entity_type="document_extraction",
        entity_id=extraction.id,
        invoice_id=invoice_id,
        details={
            "status": extraction.status,
            "method": extraction.extraction_method,
            "field_count": len(extraction.fields),
        },
    )
    db.commit()
    db.refresh(extraction)
    return document_extraction_response(extraction)


@app.get("/api/v1/invoices/{invoice_id}/documents/{document_id}")
def download_invoice_document(
    invoice_id: str,
    document_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    find_owned_invoice(db, invoice_id, user)
    document = db.query(InvoiceDocument).filter(
        InvoiceDocument.id == document_id,
        InvoiceDocument.invoice_id == invoice_id,
    ).first()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    filename = document.filename.replace('"', "")
    return Response(
        content=document.file_data,
        media_type=document.content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Content-Type-Options": "nosniff"},
    )


@app.post("/api/v1/invoices/{invoice_id}/share", status_code=201)
def share_invoice(
    invoice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = find_owned_invoice(db, invoice_id, user)
    share = SharedInvoice(
        invoice_id=invoice.id,
        shared_by_user_id=user.id,
        share_token=secrets.token_urlsafe(32),
    )
    db.add(share)
    invoice.status = "shared"
    db.flush()
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="invoice.shared",
        entity_type="shared_invoice",
        entity_id=share.id,
        invoice_id=invoice.id,
        details={"status": invoice.status},
    )
    db.commit()
    return {
        "share_token": share.share_token,
        "share_path": f"/shared/{share.share_token}",
        "status": invoice.status,
    }


@app.get("/api/v1/shared/{share_token}")
def view_shared_invoice(share_token: str, db: Session = Depends(get_db)):
    share = find_active_share(db, share_token)
    if share.viewed_at is None:
        share.viewed_at = datetime.now(timezone.utc)
        if share.invoice.seller_user_id:
            record_audit_event(
                db,
                owner_user_id=share.invoice.seller_user_id,
                actor_user_id=None,
                action="invoice.viewed",
                entity_type="shared_invoice",
                entity_id=share.id,
                invoice_id=share.invoice_id,
                details={"recipient_access": "guest"},
            )
        db.commit()
    return invoice_details(share.invoice)


@app.post("/api/v1/customer/invoices/claim")
def claim_customer_invoice(
    payload: SharedInvoiceClaim,
    user: User = Depends(get_customer_user),
    db: Session = Depends(get_db),
):
    share = find_active_share(db, payload.share_token)
    invoice = share.invoice
    if (
        not invoice.customer_email
        or invoice.customer_email.strip().casefold() != user.email.casefold()
    ):
        raise HTTPException(
            status_code=403,
            detail="This share link is not addressed to this account.",
        )
    if invoice.customer_user_id and invoice.customer_user_id != user.id:
        raise HTTPException(
            status_code=409,
            detail="This invoice is already linked to another customer account.",
        )

    if invoice.customer_user_id is None:
        invoice.customer_user_id = user.id
        if invoice.seller_user_id:
            record_audit_event(
                db,
                owner_user_id=invoice.seller_user_id,
                actor_user_id=user.id,
                action="invoice.recipient_account_linked",
                entity_type="invoice",
                entity_id=invoice.id,
                invoice_id=invoice.id,
                details={"recipient_access": "share_token"},
            )
        db.commit()
    return {"invoice_id": invoice.id, "status": invoice.status}


@app.get("/api/v1/customer/invoices")
def list_customer_invoices(
    user: User = Depends(get_customer_user),
    db: Session = Depends(get_db),
):
    invoices = (
        db.query(Invoice)
        .options(selectinload(Invoice.shares))
        .filter(Invoice.customer_user_id == user.id)
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .all()
    )
    results = []
    for invoice in invoices:
        active_share = next(
            (share for share in invoice.shares if share.is_active),
            None,
        )
        if active_share is None:
            continue
        results.append({
            "id": invoice.id,
            "invoice_number": invoice.invoice_number,
            "invoice_date": invoice.invoice_date.isoformat(),
            "seller_name": invoice.seller_name,
            "customer_name": invoice.customer_name,
            "status": invoice.status,
            "grand_total": invoice.grand_total,
            "share_token": active_share.share_token,
        })
    return results


@app.post("/api/v1/invoices/{invoice_id}/verify")
def verify_invoice(
    invoice_id: str,
    payload: DiscrepancyCreate | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = find_owned_invoice(db, invoice_id, user)
    if payload is not None:
        add_discrepancy(db, invoice, payload, user.id)
        verification_status = "discrepancy_found"
    else:
        verification_status = "verified"
        invoice.status = "verified"
    db.add(InvoiceVerification(
        invoice_id=invoice.id,
        verified_by_user_id=user.id,
        status=verification_status,
        notes=payload.description if payload else None,
    ))
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="invoice.verification_recorded",
        entity_type="invoice",
        entity_id=invoice.id,
        invoice_id=invoice.id,
        details={"verification_status": verification_status},
    )
    db.commit()
    return {"invoice_id": invoice.id, "status": invoice.status, "verification_status": verification_status}


@app.post("/api/v1/shared/{share_token}/verify")
def verify_shared_invoice(share_token: str, db: Session = Depends(get_db)):
    share = find_active_share(db, share_token)
    invoice = share.invoice
    open_discrepancies = db.query(Discrepancy).filter(
        Discrepancy.invoice_id == invoice.id,
        Discrepancy.status == "open",
    ).all()
    unrevised_discrepancies = [
        issue
        for issue in open_discrepancies
        if not db.query(DisputeHistory.id).filter(
            DisputeHistory.discrepancy_id == issue.id,
            DisputeHistory.action == "seller_updated",
            DisputeHistory.created_at > issue.created_at,
        ).first()
    ]
    if unrevised_discrepancies:
        raise HTTPException(
            status_code=409,
            detail="The seller must revise this invoice or resolve open discrepancies before it can be accepted.",
        )
    accepted_at = datetime.now(timezone.utc)
    for issue in open_discrepancies:
        issue.status = "resolved"
        issue.resolved_at = accepted_at
        db.add(DisputeHistory(
            discrepancy_id=issue.id,
            actor_user_id=None,
            action="resolved",
            comment=f"Recipient accepted revised invoice version {invoice.version}.",
            created_at=accepted_at,
        ))
    invoice.status = "verified"
    db.add(InvoiceVerification(
        invoice_id=invoice.id,
        status="verified",
        notes="Accepted by recipient using a valid share link.",
    ))
    if invoice.seller_user_id:
        record_audit_event(
            db,
            owner_user_id=invoice.seller_user_id,
            actor_user_id=None,
            action="invoice.recipient_verified",
            entity_type="invoice",
            entity_id=invoice.id,
            invoice_id=invoice.id,
            details={
                "status": invoice.status,
                "accepted_revised_discrepancies": len(open_discrepancies),
                "version": invoice.version,
            },
        )
    db.commit()
    return {"invoice_id": invoice.id, "status": invoice.status}


@app.post("/api/v1/shared/{share_token}/discrepancies", status_code=201)
def report_shared_discrepancy(
    share_token: str,
    payload: DiscrepancyCreate,
    db: Session = Depends(get_db),
):
    share = find_active_share(db, share_token)
    issue = add_discrepancy(db, share.invoice, payload, None)
    if share.invoice.seller_user_id:
        record_audit_event(
            db,
            owner_user_id=share.invoice.seller_user_id,
            actor_user_id=None,
            action="discrepancy.reported",
            entity_type="discrepancy",
            entity_id=issue.id,
            invoice_id=share.invoice_id,
            details={"reporter": "shared_link", "status": issue.status},
        )
    db.commit()
    db.refresh(issue)
    return {"id": issue.id, "invoice_id": share.invoice.id, "status": issue.status}


@app.post("/api/v1/invoices/{invoice_id}/discrepancies", status_code=201)
def report_discrepancy(
    invoice_id: str,
    payload: DiscrepancyCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = find_owned_invoice(db, invoice_id, user)
    issue = add_discrepancy(db, invoice, payload, user.id)
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="discrepancy.reported",
        entity_type="discrepancy",
        entity_id=issue.id,
        invoice_id=invoice.id,
        details={"reporter": "seller", "status": issue.status},
    )
    db.commit()
    db.refresh(issue)
    return {"id": issue.id, "invoice_id": invoice.id, "status": issue.status}


def state_code_for(state: str) -> str | None:
    normalized = state.strip().casefold()
    return next((code for code, name in STATE_CODES.items() if name.casefold() == normalized), None)


@app.post("/api/v1/invoices/{invoice_id}/reconcile")
def reconcile_invoice(
    invoice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = find_owned_invoice(db, invoice_id, user)
    issues: list[DiscrepancyCreate] = []

    expected_mode = (
        "intra"
        if invoice.seller_state.strip().casefold() == invoice.place_of_supply_state.strip().casefold()
        else "inter"
    )
    if invoice.tax_mode != expected_mode:
        issues.append(DiscrepancyCreate(
            discrepancy_type="tax_mode",
            field_name="tax_mode",
            expected_value=expected_mode,
            actual_value=invoice.tax_mode,
            description="Tax mode does not match seller and place-of-supply states.",
        ))

    totals = {"taxable_total": ZERO, "cgst_total": ZERO, "sgst_total": ZERO, "igst_total": ZERO}
    for item in invoice.items:
        expected_taxable = money(item.quantity * item.unit_price - item.discount_amount)
        expected_gst = money(expected_taxable * item.gst_rate / ONE_HUNDRED)
        expected_cgst = money(expected_gst / Decimal("2")) if expected_mode == "intra" else ZERO
        expected_sgst = expected_gst - expected_cgst if expected_mode == "intra" else ZERO
        expected_igst = expected_gst if expected_mode == "inter" else ZERO
        expected_line_total = money(expected_taxable + expected_gst)
        checks = (
            ("gst_rate", item.gst_rate in ALLOWED_GST_RATES, str(item.gst_rate), "unsupported slab"),
            ("taxable_value", item.taxable_value == expected_taxable, str(expected_taxable), str(item.taxable_value)),
            ("cgst_amount", item.cgst_amount == expected_cgst, str(expected_cgst), str(item.cgst_amount)),
            ("sgst_amount", item.sgst_amount == expected_sgst, str(expected_sgst), str(item.sgst_amount)),
            ("igst_amount", item.igst_amount == expected_igst, str(expected_igst), str(item.igst_amount)),
            ("total_gst", item.total_gst == expected_gst, str(expected_gst), str(item.total_gst)),
            ("line_total", item.line_total == expected_line_total, str(expected_line_total), str(item.line_total)),
        )
        for field, valid, expected, actual in checks:
            if not valid:
                issues.append(DiscrepancyCreate(
                    discrepancy_type="calculation",
                    field_name=f"item:{item.id}:{field}",
                    expected_value=expected,
                    actual_value=actual,
                    description=f"Invoice item {field} does not match the GST calculation.",
                ))
        totals["taxable_total"] += item.taxable_value
        totals["cgst_total"] += item.cgst_amount
        totals["sgst_total"] += item.sgst_amount
        totals["igst_total"] += item.igst_amount

    expected_summary = {name: money(value) for name, value in totals.items()}
    expected_summary["total_gst"] = money(
        expected_summary["cgst_total"] + expected_summary["sgst_total"] + expected_summary["igst_total"]
    )
    expected_summary["grand_total"] = money(expected_summary["taxable_total"] + expected_summary["total_gst"])
    for field, expected in expected_summary.items():
        actual = getattr(invoice, field)
        if actual != expected:
            issues.append(DiscrepancyCreate(
                discrepancy_type="summary",
                field_name=field,
                expected_value=str(expected),
                actual_value=str(actual),
                description=f"Invoice {field} does not equal the sum of its line items.",
            ))

    if invoice.seller_gstin:
        gstin = invoice.seller_gstin.strip().upper()
        if not GSTIN_PATTERN.fullmatch(gstin):
            issues.append(DiscrepancyCreate(
                discrepancy_type="gstin_format",
                field_name="seller_gstin",
                expected_value="15-character GSTIN format",
                actual_value=gstin,
                description="Seller GSTIN does not match the expected format.",
            ))
        else:
            gstin_state = STATE_CODES.get(gstin[:2])
            if gstin_state is None or gstin_state.casefold() != invoice.seller_state.strip().casefold():
                issues.append(DiscrepancyCreate(
                    discrepancy_type="gstin_state",
                    field_name="seller_gstin",
                    expected_value=invoice.seller_state,
                    actual_value=gstin_state or f"state code {gstin[:2]}",
                    description="Seller GSTIN state code does not match the seller state.",
                ))

    existing = {
        (issue.discrepancy_type, issue.field_name)
        for issue in invoice.discrepancies
        if issue.status == "open"
    }
    new_issues = [issue for issue in issues if (issue.discrepancy_type, issue.field_name) not in existing]
    if new_issues:
        for issue in new_issues:
            add_discrepancy(db, invoice, issue, None)
        log_status = "discrepancy_found"
        invoice.status = "disputed"
    else:
        log_status = "reconciled"
    db.add(InvoiceVerification(
        invoice_id=invoice.id,
        status=log_status,
        reconciliation_summary=(
            f"{len(issues)} mismatch(es) found." if issues else "All GST and invoice totals reconcile."
        ),
    ))
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="invoice.reconciled",
        entity_type="invoice",
        entity_id=invoice.id,
        invoice_id=invoice.id,
        details={
            "status": log_status,
            "discrepancies_found": len(issues),
            "new_discrepancies": len(new_issues),
        },
    )
    db.commit()
    return {
        "invoice_id": invoice.id,
        "status": invoice.status,
        "reconciled": not issues,
        "discrepancies_found": len(issues),
        "new_discrepancies": len(new_issues),
    }


@app.post("/api/v1/invoices/{invoice_id}/reconcile-reference")
def reconcile_invoice_reference(
    invoice_id: str,
    payload: ReferenceInvoiceValues,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    invoice = find_owned_invoice(db, invoice_id, user)
    reference_document = None
    if payload.document_id:
        reference_document = db.query(InvoiceDocument).filter(
            InvoiceDocument.id == payload.document_id,
            InvoiceDocument.invoice_id == invoice.id,
            InvoiceDocument.category.in_(("purchase_order", "quotation")),
        ).first()
        if reference_document is None:
            raise HTTPException(status_code=404, detail="Purchase order or quotation document not found.")

    references = payload.model_dump(
        exclude_none=True,
        exclude={"document_id", "items", "amount_tolerance", "quantity_tolerance"},
    )
    mismatches: list[dict] = []
    for field, expected in references.items():
        actual = getattr(invoice, field)
        difference_amount = None
        if isinstance(actual, Decimal):
            expected = money(expected)
            difference_amount = money(actual - expected)
            matches = abs(difference_amount) <= payload.amount_tolerance
        elif isinstance(actual, date):
            matches = actual == expected
        else:
            expected = expected.strip()
            actual = actual or ""
            if field in {"seller_gstin", "customer_gstin"}:
                expected = expected.upper()
                actual = actual.upper()
            matches = actual.casefold() == expected.casefold()
        if not matches:
            mismatches.append({
                "field_name": field,
                "reference_value": expected.isoformat() if isinstance(expected, date) else str(expected),
                "invoice_value": actual.isoformat() if isinstance(actual, date) else str(actual),
                "difference_amount": difference_amount,
                "quantity_difference": None,
                "invoice_item_id": None,
                "severity": "high" if difference_amount is not None else "medium",
            })

    fields_compared = len(references)
    invoice_items = list(invoice.items)
    reference_items = list(payload.items or [])
    item_comparison_requested = payload.items is not None
    matched_invoice_items: set[int] = set()
    matched_reference_items: set[int] = set()
    item_pairs: list[tuple[int, int, str, Decimal | None]] = []

    def normalized_description(value: str) -> str:
        return " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())

    for reference_index, reference_item in enumerate(reference_items):
        if not reference_item.hsn_sac:
            continue
        invoice_index = next((
            index for index, invoice_item in enumerate(invoice_items)
            if index not in matched_invoice_items
            and invoice_item.hsn_sac
            and invoice_item.hsn_sac.strip().upper() == reference_item.hsn_sac
        ), None)
        if invoice_index is not None:
            item_pairs.append((reference_index, invoice_index, "hsn_sac", None))
            matched_reference_items.add(reference_index)
            matched_invoice_items.add(invoice_index)

    for reference_index, reference_item in enumerate(reference_items):
        if reference_index in matched_reference_items:
            continue
        key = normalized_description(reference_item.description)
        invoice_index = next((
            index for index, invoice_item in enumerate(invoice_items)
            if index not in matched_invoice_items
            and normalized_description(invoice_item.description) == key
        ), None)
        if invoice_index is not None:
            item_pairs.append((
                reference_index,
                invoice_index,
                "description_exact",
                Decimal("1.0000"),
            ))
            matched_reference_items.add(reference_index)
            matched_invoice_items.add(invoice_index)

    fuzzy_threshold = Decimal("0.9000")
    ambiguity_margin = Decimal("0.0500")
    reference_scores: dict[int, list[tuple[int, Decimal]]] = {}
    invoice_scores: dict[int, list[tuple[int, Decimal]]] = {}
    fuzzy_matching_skipped = len(reference_items) * len(invoice_items) > 5000
    if not fuzzy_matching_skipped:
        for reference_index, reference_item in enumerate(reference_items):
            if reference_index in matched_reference_items:
                continue
            reference_description = normalized_description(reference_item.description)
            if len(reference_description) < 8:
                continue
            for invoice_index, invoice_item in enumerate(invoice_items):
                if invoice_index in matched_invoice_items:
                    continue
                if (
                    reference_item.hsn_sac
                    and invoice_item.hsn_sac
                    and reference_item.hsn_sac != invoice_item.hsn_sac.strip().upper()
                ):
                    continue
                invoice_description = normalized_description(invoice_item.description)
                if len(invoice_description) < 8:
                    continue
                matcher = SequenceMatcher(
                    None,
                    reference_description,
                    invoice_description,
                    autojunk=False,
                )
                if matcher.real_quick_ratio() < float(fuzzy_threshold):
                    continue
                if matcher.quick_ratio() < float(fuzzy_threshold):
                    continue
                score = Decimal(str(matcher.ratio())).quantize(Decimal("0.0001"))
                if score >= fuzzy_threshold:
                    reference_scores.setdefault(reference_index, []).append((invoice_index, score))
                    invoice_scores.setdefault(invoice_index, []).append((reference_index, score))

    def unique_best(candidates: list[tuple[int, Decimal]]) -> tuple[int, Decimal] | None:
        ranked = sorted(candidates, key=lambda candidate: (-candidate[1], candidate[0]))
        if not ranked:
            return None
        if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < ambiguity_margin:
            return None
        return ranked[0]

    for reference_index, candidates in reference_scores.items():
        best_invoice = unique_best(candidates)
        if best_invoice is None:
            continue
        invoice_index, score = best_invoice
        best_reference = unique_best(invoice_scores[invoice_index])
        if best_reference is None or best_reference[0] != reference_index:
            continue
        item_pairs.append((reference_index, invoice_index, "description_fuzzy", score))
        matched_reference_items.add(reference_index)
        matched_invoice_items.add(invoice_index)

    item_match_details = []
    for reference_index, invoice_index, match_method, similarity_score in item_pairs:
        reference_item = reference_items[reference_index]
        invoice_item = invoice_items[invoice_index]
        human_review_required = match_method == "description_fuzzy"
        item_match = {
            "reference_item_number": reference_index + 1,
            "invoice_item_id": invoice_item.id,
            "reference_description": reference_item.description,
            "invoice_description": invoice_item.description,
            "match_method": match_method,
            "similarity_score": str(similarity_score) if similarity_score is not None else None,
            "human_review_required": human_review_required,
        }
        item_match_details.append(item_match)
        fields_compared += 9
        comparisons = [
            ("description", reference_item.description, invoice_item.description, None, None, "medium"),
            ("hsn_sac", reference_item.hsn_sac or "", invoice_item.hsn_sac or "", None, None, "medium"),
            ("quantity", reference_item.quantity, invoice_item.quantity, None, invoice_item.quantity - reference_item.quantity, "high"),
            ("unit_price", reference_item.unit_price, invoice_item.unit_price, money(invoice_item.unit_price - reference_item.unit_price), None, "high"),
            ("discount_amount", reference_item.discount_amount, invoice_item.discount_amount, money(invoice_item.discount_amount - reference_item.discount_amount), None, "high"),
            ("gst_rate", reference_item.gst_rate, invoice_item.gst_rate, None, None, "high"),
        ]
        expected_taxable = money(
            money(reference_item.quantity * reference_item.unit_price)
            - reference_item.discount_amount
        )
        comparisons.append((
            "taxable_value",
            expected_taxable,
            invoice_item.taxable_value,
            money(invoice_item.taxable_value - expected_taxable),
            None,
            "high",
        ))
        expected_gst = money(expected_taxable * reference_item.gst_rate / ONE_HUNDRED)
        expected_line_total = money(expected_taxable + expected_gst)
        comparisons.extend([
            (
                "total_gst",
                expected_gst,
                invoice_item.total_gst,
                money(invoice_item.total_gst - expected_gst),
                None,
                "high",
            ),
            (
                "line_total",
                expected_line_total,
                invoice_item.line_total,
                money(invoice_item.line_total - expected_line_total),
                None,
                "high",
            ),
        ])
        for field, expected, actual, difference_amount, quantity_difference, severity in comparisons:
            if field == "quantity":
                matches = abs(quantity_difference) <= payload.quantity_tolerance
            elif field in {
                "unit_price",
                "discount_amount",
                "taxable_value",
                "total_gst",
                "line_total",
            }:
                matches = abs(difference_amount) <= payload.amount_tolerance
            elif field == "description":
                matches = (
                    match_method == "description_fuzzy"
                    or normalized_description(str(expected)) == normalized_description(str(actual))
                )
            elif field == "hsn_sac":
                matches = str(expected).strip().casefold() == str(actual).strip().casefold()
            else:
                matches = expected == actual
            if not matches:
                mismatches.append({
                    "field_name": f"item:{reference_index + 1}:{field}",
                    "reference_value": str(expected),
                    "invoice_value": str(actual),
                    "difference_amount": difference_amount,
                    "quantity_difference": quantity_difference,
                    "invoice_item_id": invoice_item.id,
                    "severity": severity,
                    "match_method": match_method,
                    "similarity_score": (
                        str(similarity_score) if similarity_score is not None else None
                    ),
                })

    for reference_index, reference_item in enumerate(reference_items):
        if reference_index in matched_reference_items:
            continue
        fields_compared += 1
        mismatches.append({
            "field_name": f"item:{reference_index + 1}:missing_invoice_item",
            "reference_value": reference_item.model_dump_json(),
            "invoice_value": "No matching invoice item",
            "difference_amount": None,
            "quantity_difference": None,
            "invoice_item_id": None,
            "severity": "high",
        })

    if item_comparison_requested:
        for invoice_index, invoice_item in enumerate(invoice_items):
            if invoice_index in matched_invoice_items:
                continue
            fields_compared += 1
            mismatches.append({
                "field_name": f"invoice_item:{invoice_index + 1}:not_in_reference",
                "reference_value": "No matching reference item",
                "invoice_value": invoice_item.description,
                "difference_amount": None,
                "quantity_difference": None,
                "invoice_item_id": invoice_item.id,
                "severity": "high",
            })

    source_name = reference_document.filename if reference_document else "Manually entered reference values"
    reconciliation = ReferenceReconciliation(
        invoice_id=invoice.id,
        source_document_id=reference_document.id if reference_document else None,
        performed_by_user_id=user.id,
        source_document_name=source_name,
        fields_compared=fields_compared,
        mismatch_count=len(mismatches),
    )
    db.add(reconciliation)
    db.flush()
    for item_match in item_match_details:
        db.add(ReferenceReconciliationMatch(
            reconciliation_id=reconciliation.id,
            reference_item_number=item_match["reference_item_number"],
            invoice_item_id=item_match["invoice_item_id"],
            reference_description=item_match["reference_description"],
            invoice_description=item_match["invoice_description"],
            match_method=item_match["match_method"],
            similarity_score=(
                Decimal(item_match["similarity_score"])
                if item_match["similarity_score"] is not None
                else None
            ),
            human_review_required=item_match["human_review_required"],
        ))

    open_discrepancies = {
        issue.field_name: issue
        for issue in invoice.discrepancies
        if issue.status == "open" and issue.discrepancy_type == "reference_document"
    }
    new_discrepancies = 0
    response_findings = []
    for mismatch in mismatches:
        expected = mismatch["reference_value"]
        actual = mismatch["invoice_value"]
        discrepancy_field = mismatch["field_name"]
        discrepancy = open_discrepancies.get(discrepancy_field)
        if discrepancy is None:
            issue = DiscrepancyCreate(
                discrepancy_type="reference_document",
                field_name=discrepancy_field,
                expected_value=expected[:255],
                actual_value=actual[:255],
                description=(
                    f"{discrepancy_field} differs between {source_name} and invoice "
                    f"{invoice.invoice_number}; human review is required."
                ),
            )
            discrepancy = add_discrepancy(db, invoice, issue, user.id)
            new_discrepancies += 1
        finding = ReferenceReconciliationFinding(
            reconciliation_id=reconciliation.id,
            discrepancy_id=discrepancy.id,
            invoice_item_id=mismatch["invoice_item_id"],
            field_name=discrepancy_field,
            reference_value=expected,
            invoice_value=actual,
            difference_amount=mismatch["difference_amount"],
            quantity_difference=mismatch["quantity_difference"],
            severity=mismatch["severity"],
            human_review_required=True,
        )
        db.add(finding)
        response_findings.append({
            "field_name": discrepancy_field,
            "reference_value": expected,
            "invoice_value": actual,
            "difference_amount": str(mismatch["difference_amount"]) if mismatch["difference_amount"] is not None else None,
            "quantity_difference": str(mismatch["quantity_difference"]) if mismatch["quantity_difference"] is not None else None,
            "severity": mismatch["severity"],
            "human_review_required": True,
            "source_document": source_name,
            "discrepancy_id": discrepancy.id,
            "match_method": mismatch.get("match_method"),
            "similarity_score": mismatch.get("similarity_score"),
        })

    db.add(InvoiceVerification(
        invoice_id=invoice.id,
        verified_by_user_id=user.id,
        status="reference_mismatch" if mismatches else "reference_matched",
        notes=f"Compared {fields_compared} supplied reference field(s).",
        reconciliation_summary=(
            f"{len(mismatches)} reference mismatch(es) found."
            if mismatches else "All supplied reference fields match."
        ),
    ))
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="invoice.reference_reconciled",
        entity_type="invoice",
        entity_id=invoice.id,
        invoice_id=invoice.id,
        details={
            "fields_compared": fields_compared,
            "mismatch_count": len(mismatches),
            "fuzzy_match_count": sum(
                match["match_method"] == "description_fuzzy"
                for match in item_match_details
            ),
            "fuzzy_matching_skipped": fuzzy_matching_skipped,
            "source_document_id": reference_document.id if reference_document else None,
        },
    )
    db.commit()
    return {
        "invoice_id": invoice.id,
        "reconciliation_id": reconciliation.id,
        "status": invoice.status,
        "matched": not mismatches,
        "source_document": source_name,
        "fields_compared": fields_compared,
        "mismatches_found": len(mismatches),
        "new_discrepancies": new_discrepancies,
        "fuzzy_matching_skipped": fuzzy_matching_skipped,
        "item_matches": item_match_details,
        "findings": response_findings,
    }


@app.get("/api/v1/invoices/{invoice_id}/reference-reconciliations")
def list_reference_reconciliations(
    invoice_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    find_owned_invoice(db, invoice_id, user)
    runs = (
        db.query(ReferenceReconciliation)
        .options(
            selectinload(ReferenceReconciliation.findings),
            selectinload(ReferenceReconciliation.item_matches),
        )
        .filter(ReferenceReconciliation.invoice_id == invoice_id)
        .order_by(ReferenceReconciliation.created_at.desc())
        .all()
    )
    return [{
        "id": run.id,
        "invoice_id": run.invoice_id,
        "source_document_id": run.source_document_id,
        "source_document_name": run.source_document_name,
        "performed_by_user_id": run.performed_by_user_id,
        "fields_compared": run.fields_compared,
        "mismatch_count": run.mismatch_count,
        "created_at": run.created_at,
        "item_matches": [{
            "reference_item_number": match.reference_item_number,
            "invoice_item_id": match.invoice_item_id,
            "reference_description": match.reference_description,
            "invoice_description": match.invoice_description,
            "match_method": match.match_method,
            "similarity_score": match.similarity_score,
            "human_review_required": match.human_review_required,
        } for match in run.item_matches],
        "findings": [{
            "id": finding.id,
            "discrepancy_id": finding.discrepancy_id,
            "invoice_item_id": finding.invoice_item_id,
            "field_name": finding.field_name,
            "reference_value": finding.reference_value,
            "invoice_value": finding.invoice_value,
            "difference_amount": finding.difference_amount,
            "quantity_difference": finding.quantity_difference,
            "severity": finding.severity,
            "human_review_required": finding.human_review_required,
        } for finding in run.findings],
    } for run in runs]


@app.get("/api/v1/discrepancies")
def list_discrepancies(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    issues = (
        db.query(Discrepancy)
        .options(selectinload(Discrepancy.history), selectinload(Discrepancy.invoice))
        .join(Invoice, Discrepancy.invoice_id == Invoice.id)
        .filter(Invoice.seller_user_id == user.id)
        .order_by(Discrepancy.created_at.desc())
        .all()
    )
    findings_by_discrepancy = {}
    if issues:
        evidence_rows = (
            db.query(
                ReferenceReconciliationFinding,
                ReferenceReconciliation.source_document_name,
            )
            .join(
                ReferenceReconciliation,
                ReferenceReconciliation.id
                == ReferenceReconciliationFinding.reconciliation_id,
            )
            .filter(
                ReferenceReconciliationFinding.discrepancy_id.in_(
                    [issue.id for issue in issues]
                )
            )
            .order_by(ReferenceReconciliation.created_at.desc())
            .all()
        )
        for finding, source_document_name in evidence_rows:
            findings_by_discrepancy.setdefault(
                finding.discrepancy_id,
                (finding, source_document_name),
            )

    def explain(issue):
        evidence = findings_by_discrepancy.get(issue.id)
        finding, source_document_name = evidence if evidence else (None, None)
        field_name = finding.field_name if finding else issue.field_name
        reference_value = finding.reference_value if finding else issue.expected_value
        invoice_value = finding.invoice_value if finding else issue.actual_value
        missing_values = []
        if reference_value is None:
            missing_values.append("reference value")
        if invoice_value is None:
            missing_values.append("invoice value")

        if finding:
            summary = (
                f"The recorded reference comparison for {field_name} has "
                f"reference value {reference_value} and invoice value {invoice_value}."
            )
            facts = [
                f"Reference value: {reference_value}",
                f"Invoice value: {invoice_value}",
            ]
            recorded_differences = []
            if finding.difference_amount is not None:
                recorded_differences.append(
                    f"monetary difference {finding.difference_amount}"
                )
            if finding.quantity_difference is not None:
                recorded_differences.append(
                    f"quantity difference {finding.quantity_difference}"
                )
            if recorded_differences:
                facts.append(
                    "Stored reconciliation difference (not recalculated): "
                    + "; ".join(recorded_differences)
                )
        elif not missing_values:
            summary = (
                f"The report records expected value {reference_value} and actual "
                f"value {invoice_value} for {field_name}."
            )
            facts = [
                f"Reported expected value: {reference_value}",
                f"Reported actual value: {invoice_value}",
            ]
        else:
            summary = (
                f"A discrepancy was reported for {field_name or 'an unspecified field'}, "
                "but the comparison values are incomplete."
            )
            facts = ["No structured reconciliation evidence was recorded for this report."]

        return {
            "type": "deterministic",
            "summary": summary,
            "facts": facts,
            "source_document": source_document_name,
            "missing_values": missing_values,
            "possible_explanations": [],
            "requires_human_review": True,
            "invoice_changed": False,
            "review_guidance": (
                "Check these recorded values against the source before deciding whether "
                "to correct or resolve the discrepancy."
            ),
        }

    return [{
        "id": issue.id,
        "invoice_id": issue.invoice_id,
        "invoice_number": issue.invoice.invoice_number,
        "customer_name": issue.invoice.customer_name,
        "discrepancy_type": issue.discrepancy_type,
        "field_name": issue.field_name,
        "expected_value": issue.expected_value,
        "actual_value": issue.actual_value,
        "description": issue.description,
        "explanation": explain(issue),
        "status": issue.status,
        "created_at": issue.created_at,
        "resolved_at": issue.resolved_at,
        "history": [{
            "id": entry.id,
            "action": entry.action,
            "actor_user_id": entry.actor_user_id,
            "comment": entry.comment,
            "created_at": entry.created_at,
        } for entry in issue.history],
    } for issue in issues]


@app.get("/api/v1/audit-events")
def list_audit_events(
    invoice_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = (
        db.query(AuditEvent, Invoice.invoice_number)
        .outerjoin(Invoice, AuditEvent.invoice_id == Invoice.id)
        .filter(AuditEvent.owner_user_id == user.id)
    )
    if invoice_id:
        find_owned_invoice(db, invoice_id, user)
        query = query.filter(AuditEvent.invoice_id == invoice_id)
    events = query.order_by(
        AuditEvent.created_at.desc(),
        AuditEvent.id.desc(),
    ).limit(limit).all()
    return [
        audit_event_response(event, invoice_number)
        for event, invoice_number in events
    ]


@app.post("/api/v1/discrepancies/{discrepancy_id}/respond")
def respond_to_discrepancy(
    discrepancy_id: str,
    payload: DisputeResponse,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    issue = (
        db.query(Discrepancy)
        .options(selectinload(Discrepancy.invoice))
        .filter(Discrepancy.id == discrepancy_id)
        .first()
    )
    if issue is None or issue.invoice.seller_user_id != user.id:
        raise HTTPException(status_code=404, detail="Discrepancy not found.")
    if issue.status != "open":
        raise HTTPException(status_code=409, detail="Closed discrepancies cannot receive responses.")
    history = DisputeHistory(
        discrepancy_id=issue.id,
        actor_user_id=user.id,
        action="seller_updated",
        comment=payload.comment.strip(),
    )
    db.add(history)
    db.flush()
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action="discrepancy.responded",
        entity_type="discrepancy",
        entity_id=issue.id,
        invoice_id=issue.invoice_id,
        details={"response_recorded": True},
    )
    db.commit()
    db.refresh(history)
    return {
        "id": history.id,
        "discrepancy_id": issue.id,
        "action": history.action,
        "created_at": history.created_at,
    }


@app.post("/api/v1/discrepancies/{discrepancy_id}/resolve")
def resolve_discrepancy(
    discrepancy_id: str,
    payload: DiscrepancyResolution,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    issue = (
        db.query(Discrepancy)
        .options(selectinload(Discrepancy.invoice))
        .filter(Discrepancy.id == discrepancy_id)
        .first()
    )
    if issue is None:
        raise HTTPException(status_code=404, detail="Discrepancy not found.")
    if issue.invoice.seller_user_id != user.id:
        raise HTTPException(status_code=404, detail="Discrepancy not found.")
    if issue.status != "open":
        raise HTTPException(status_code=409, detail="Discrepancy is already closed.")
    issue.status = payload.status
    issue.resolved_at = datetime.now(timezone.utc)
    db.add(DisputeHistory(
        discrepancy_id=issue.id,
        actor_user_id=user.id,
        action=payload.status,
        comment=payload.comment,
    ))
    db.flush()
    open_count = (
        db.query(Discrepancy)
        .filter(Discrepancy.invoice_id == issue.invoice_id, Discrepancy.status == "open")
        .count()
    )
    if open_count == 0:
        issue.invoice.status = "resolved"
    record_audit_event(
        db,
        owner_user_id=user.id,
        actor_user_id=user.id,
        action=f"discrepancy.{payload.status}",
        entity_type="discrepancy",
        entity_id=issue.id,
        invoice_id=issue.invoice_id,
        details={"invoice_status": issue.invoice.status},
    )
    db.commit()
    return {"id": issue.id, "status": issue.status, "invoice_status": issue.invoice.status}


@app.post(
    "/api/v1/invoices/{invoice_id}/agent-runs",
    response_model=AgentRunResponse,
    status_code=201,
)
def start_invoice_agent_run(
    invoice_id: str,
    payload: AgentOrchestrationRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return run_agent_review(
        invoice_id=invoice_id,
        request=payload,
        user=user,
        db=db,
    )


@app.get(
    "/api/v1/agent-runs/{run_id}",
    response_model=AgentRunResponse,
)
def get_invoice_agent_run(
    run_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_owned_agent_run(run_id=run_id, user=user, db=db)
