"""
Deterministic compliance rules. Financial controls (completeness, approved-supplier, duplicate) need to be
reproducible and auditable, so this is plain Python, unit-testable and independent of model behaviour/prompt drift. The LLM's job (via ADK/Gemini)
is limited to reading the document; the LLM never decides whether something gets posted.

Rule order:
  1. Already-paid receipt short-circuit -> NO_ACTION_ALREADY_PAID
  2. Completeness check                -> FLAG_INCOMPLETE
  3. Duplicate check                   -> FLAG_DUPLICATE
  4. Approved-supplier check           -> FLAG_NEW_VENDOR_SE
  5. Otherwise                         -> AUTO_POST
"""
from __future__ import annotations

from typing import List

from .schemas import Action, ExtractedInvoice, ValidationResult
from .suppliers import Supplier, find_supplier

REQUIRED_FIELDS = [
    "vendor_name",
    "invoice_number",
    "invoice_date",
    "total_amount",
    "payment_terms",
]


def _is_immediate_charge(invoice: ExtractedInvoice) -> bool:
    """An invoice charged immediately to a card on file has no future due
    date by design (AWS and Sentry both do this). Treat that as a normal,
    complete state rather than a missing field."""
    if invoice.payment_status == "paid":
        return True
    terms = (invoice.payment_terms or "").lower()
    return "card" in terms or "charged" in terms


def _missing_required_fields(invoice: ExtractedInvoice) -> List[str]:
    missing = []
    for field in REQUIRED_FIELDS:
        value = getattr(invoice, field)
        if value in (None, "", []):
            missing.append(field)
    if not invoice.line_items:
        missing.append("line_items")
    if not invoice.due_date and not _is_immediate_charge(invoice):
        missing.append("due_date")
    return missing


def _duplicate_key(vendor_key: str, invoice_number: str) -> str:
    return f"{vendor_key}::{invoice_number.strip().lower()}"


def validate_invoice(
    invoice: ExtractedInvoice,
    suppliers: List[Supplier],
    posted_keys: set,
) -> ValidationResult:
    """
    posted_keys: set of duplicate-keys for invoices already posted in this
    run. The caller adds to this set after an AUTO_POST decision - this
    function stays side-effect free and easy to unit test.
    """
    matched = find_supplier(invoice.vendor_name, suppliers)

    # 1. Already-paid receipt: informational, not an error, not a bill to post.
    if invoice.document_type == "receipt" and invoice.payment_status == "paid":
        return ValidationResult(
            action=Action.NO_ACTION_ALREADY_PAID,
            reasons=[
                "Document is a receipt for a payment already collected "
                "(no vendor bill to create)."
            ],
            matched_supplier_id=matched.supplier_id if matched else None,
            matched_supplier_name=matched.vendor_name if matched else None,
        )

    # 2. Completeness
    missing = _missing_required_fields(invoice)
    if missing:
        return ValidationResult(
            action=Action.FLAG_INCOMPLETE,
            reasons=[f"Missing required field(s): {', '.join(missing)}."],
            missing_fields=missing,
            matched_supplier_id=matched.supplier_id if matched else None,
            matched_supplier_name=matched.vendor_name if matched else None,
        )

    # 3. Duplicate (vendor + invoice number)
    vendor_key = matched.supplier_id if matched else (invoice.vendor_name or "").strip().lower()
    dup_key = _duplicate_key(vendor_key, invoice.invoice_number)
    if dup_key in posted_keys:
        return ValidationResult(
            action=Action.FLAG_DUPLICATE,
            reasons=[
                f"Invoice number '{invoice.invoice_number}' for this vendor "
                "has already been posted."
            ],
            matched_supplier_id=matched.supplier_id if matched else None,
            matched_supplier_name=matched.vendor_name if matched else None,
        )

    # 4. Approved supplier
    if matched is None or not matched.is_approved:
        return ValidationResult(
            action=Action.FLAG_NEW_VENDOR_SE,
            reasons=[
                f"Vendor '{invoice.vendor_name}' is not on the Approved Supplier List."
            ],
            matched_supplier_id=matched.supplier_id if matched else None,
            matched_supplier_name=matched.vendor_name if matched else None,
        )

    # 5. All checks passed
    return ValidationResult(
        action=Action.AUTO_POST,
        reasons=["All required fields present; vendor approved; no duplicate found."],
        matched_supplier_id=matched.supplier_id,
        matched_supplier_name=matched.vendor_name,
    )