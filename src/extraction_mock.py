"""
OFFLINE STUB, not the real extraction path.
This module exists so the full ingest -> extract -> validate -> post/flag
pipeline can be demoed without a Gemini API key. It pulls text out of the
PDF with pdfplumber and pulls fields out of that text with a small set of
hand-tuned, line-based regexes plus a hardcoded vendor-name lookup table.
"""
from __future__ import annotations

import io
import re
from typing import List, Optional

import pdfplumber

from .schemas import ExtractedInvoice, LineItem

_VENDOR_ALIASES = [
    ("amazon web services", "Amazon Web Services EMEA SARL"),
    ("google cloud", "Google Cloud EMEA Limited"),
    ("atlassian", "Atlassian Pty Ltd"),
    ("functional software", "Functional Software, Inc. (Sentry)"),
    ("sentry", "Functional Software, Inc. (Sentry)"),
    ("communere", "Communere Ltd"),
    ("northwind", "Northwind Office Supplies Ltd"),
    ("github", "GitHub, Inc."),
]

_CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP"}

_INVOICE_NUMBER_PATTERNS = [
    re.compile(r"Invoice\s*(?:number|no\.?)\s*[:\-]?\s*([A-Za-z0-9][\w\-]*)", re.IGNORECASE),
    re.compile(r"Receipt\s*#\s*[:\-]?\s*([A-Za-z0-9][\w\-]*)", re.IGNORECASE),
    re.compile(r"\bInvoice\s+(\d[\w\-]*)\b", re.IGNORECASE),
]
_INVOICE_DATE_PATTERNS = [
    re.compile(r"Invoice\s*date\s*[:\-]?\s*(.+)", re.IGNORECASE),
    re.compile(r"Issue\s*date\s*[:\-]?\s*(.+)", re.IGNORECASE),
    re.compile(r"Date\s*paid\s*[:\-]?\s*(.+)", re.IGNORECASE),
    re.compile(r"(?<!due\s)date\s+(.+)", re.IGNORECASE),
]
_DUE_DATE_PATTERN = re.compile(r"Due\s*date\s*[:\-]?\s*(.+)", re.IGNORECASE)
_TOTAL_PATTERN = re.compile(r"Total\s*due\s*[:\-]?\s*([\$€£]?)\s*([\d,]+\.\d{2})", re.IGNORECASE)
_PAYMENT_TERMS_PATTERN = re.compile(r"Payment\s*terms\s*[:\-]?\s*(.+)", re.IGNORECASE)
_LINE_ITEM_PATTERN = re.compile(
    r"^(.*?)\s+(\d+(?:\.\d+)?)\s+[\$€£]?([\d,]+\.\d{2})\s+[\$€£]?([\d,]+\.\d{2})$"
)


def _extract_vendor_name(full_text: str) -> Optional[str]: # 
    lowered = full_text.lower()
    for key, canonical in _VENDOR_ALIASES:
        if key in lowered:
            return canonical
    # Fallback: first non-empty line, with common doc-type words stripped.
    for line in full_text.splitlines():
        line = line.strip()
        if not line:
            continue
        for kw in ("TAX INVOICE", "INVOICE", "RECEIPT"):
            line = line.replace(kw, "").strip()
        if line:
            return line
    return None


def _first_match(patterns: List[re.Pattern], lines: List[str]) -> Optional[str]:
    for pattern in patterns:
        for line in lines:
            m = pattern.search(line)
            if m:
                return m.group(1).strip()
    return None


def _extract_total_and_currency(lines: List[str]):
    for line in lines:
        m = _TOTAL_PATTERN.search(line)
        if m:
            symbol, amount = m.groups()
            currency = _CURRENCY_SYMBOLS.get(symbol) if symbol else None
            if currency is None:
                for sym, code in _CURRENCY_SYMBOLS.items():
                    if sym in line:
                        currency = code
                        break
            return float(amount.replace(",", "")), currency
    return None, None


def _extract_line_items(lines: List[str]) -> List[LineItem]:
    items: List[LineItem] = []
    in_table = False
    for line in lines:
        if re.search(r"Description\s+Qty\s+Unit\s*price\s+Amount", line, re.IGNORECASE):
            in_table = True
            continue
        if in_table and re.match(r"Subtotal", line, re.IGNORECASE):
            break
        if in_table:
            m = _LINE_ITEM_PATTERN.match(line.strip())
            if m:
                desc, qty, unit_price, amount = m.groups()
                items.append(
                    LineItem(
                        description=desc.strip(),
                        quantity=float(qty),
                        unit_price=float(unit_price.replace(",", "")),
                        amount=float(amount.replace(",", "")),
                    )
                )
    return items


def _infer_document_type_and_status(full_text: str):
    lowered = full_text.lower()
    document_type = "unknown"
    payment_status = "unknown"

    if "receipt" in lowered and "receipt #" in lowered:
        document_type = "receipt"
    elif "tax invoice" in lowered or "invoice" in lowered:
        document_type = "invoice"

    if re.search(r"^\s*paid\s*$", full_text, re.IGNORECASE | re.MULTILINE) or "date paid" in lowered:
        payment_status = "paid"
    elif "payment already collected" in lowered:
        payment_status = "paid"
    elif document_type == "invoice":
        payment_status = "unpaid"

    return document_type, payment_status


def _open_bytes(pdf_bytes: bytes):
    return pdfplumber.open(io.BytesIO(pdf_bytes))


def extract_mock(pdf_bytes: bytes, filename: str) -> ExtractedInvoice:
    with _open_bytes(pdf_bytes) as pdf:
        full_text = "\n".join(page.extract_text() or "" for page in pdf.pages)

    lines = full_text.splitlines()

    vendor_name = _extract_vendor_name(full_text)
    invoice_number = _first_match(_INVOICE_NUMBER_PATTERNS, lines)
    invoice_date = _first_match(_INVOICE_DATE_PATTERNS, lines)

    due_date_match = None
    for line in lines:
        m = _DUE_DATE_PATTERN.search(line)
        if m:
            due_date_match = m.group(1).strip()
            break

    payment_terms = None
    for line in lines:
        m = _PAYMENT_TERMS_PATTERN.search(line)
        if m:
            payment_terms = m.group(1).strip()
            break

    total_amount, currency = _extract_total_and_currency(lines)
    line_items = _extract_line_items(lines)
    document_type, payment_status = _infer_document_type_and_status(full_text)

    return ExtractedInvoice(
        source_filename=filename,
        vendor_name=vendor_name,
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        total_amount=total_amount,
        line_items=line_items,
        payment_terms=payment_terms,
        due_date=due_date_match,
        currency=currency,
        document_type=document_type,
        payment_status=payment_status,
        extraction_mode="mock_offline",
        extraction_notes=(
            "Extracted by the offline regex stub (no Gemini API key configured). "
            "Tuned to the 8 sample invoices only."
        ),
    )