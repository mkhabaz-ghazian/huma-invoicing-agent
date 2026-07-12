"""
Pydantic data models shared across the pipeline.

The extraction always return a fully-formed ExtractedInvoice, with missing fields set to None rather than raising. Extraction never decides
what's "acceptable", it just reports what it saw (or didn't see). The only place that decides pass/fail is validation.py.
"""
from __future__ import annotations

from enum import Enum
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: str = Field(description="Description of the line item.")
    quantity: Optional[float] = Field(default=None, description="Quantity billed.")
    unit_price: Optional[float] = Field(default=None, description="Price per unit.")
    amount: Optional[float] = Field(default=None, description="Line total (qty * unit_price).")


class ExtractedInvoice(BaseModel):
    """The 7 required fields from the brief, plus a couple of extra signals used for the receipt/already-paid
    judgement call. Note: Extra fields are additive, so they don't change what "complete" means for the 7 mandatory fields
    """
    source_filename: str

    # Required fields
    vendor_name: Optional[str] = Field(default=None, description="Entity issuing the bill.")
    invoice_number: Optional[str] = Field(default=None, description="Unique identifier for the bill.")
    invoice_date: Optional[str] = Field(default=None, description="Date the invoice was issued (as printed).")
    total_amount: Optional[float] = Field(default=None, description="Final amount due, including taxes.")
    line_items: List[LineItem] = Field(default_factory=list, description="Description/qty/unit price rows.")
    payment_terms: Optional[str] = Field(default=None, description="e.g. Net 30, or an immediate/card charge.")
    due_date: Optional[str] = Field(default=None, description="Deadline for payment (as printed).")

    # Extra signals used for judgement calls
    currency: Optional[str] = Field(default=None, description="ISO-ish currency code inferred from symbols.")
    document_type: Literal["invoice", "receipt", "credit_note", "unknown"] = "unknown"
    payment_status: Literal["paid", "unpaid", "unknown"] = "unknown"

    extraction_mode: Literal["gemini_adk", "mock_offline"] = "mock_offline"
    extraction_notes: Optional[str] = Field(
        default=None, description="Free-text notes from the extractor."
    )


class Action(str, Enum):
    AUTO_POST = "AUTO_POST"
    FLAG_INCOMPLETE = "FLAG_INCOMPLETE"
    FLAG_NEW_VENDOR_SE = "FLAG_NEW_VENDOR_SE"
    FLAG_DUPLICATE = "FLAG_DUPLICATE"
    NO_ACTION_ALREADY_PAID = "NO_ACTION_ALREADY_PAID"


class ValidationResult(BaseModel):
    action: Action
    reasons: List[str] = Field(default_factory=list)
    missing_fields: List[str] = Field(default_factory=list)
    matched_supplier_id: Optional[str] = None
    matched_supplier_name: Optional[str] = None