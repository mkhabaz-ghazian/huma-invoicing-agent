"""
Loads and matches against the Approved Supplier List (data/approved_suppliers.xlsx).

Matching strategy: exact normalized match on Vendor (Partner) Name or
Registered/Legal Name first, then a fuzzy fallback (difflib) for near-misses
(e.g. "Google Cloud EMEA Ltd" vs "Google Cloud EMEA Limited"). Exact-first
keeps a financial control from silently fuzzy-matching an unapproved vendor
onto an approved one.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import openpyxl

FUZZY_MATCH_THRESHOLD = 0.87


@dataclass
class Supplier:
    supplier_id: str
    vendor_name: str
    legal_name: str
    category: str
    status: str
    payment_terms: str
    currency: str
    vat_id: str
    date_approved: str
    approved_by: str
    notes: str

    @property
    def is_approved(self) -> bool:
        return (self.status or "").strip().lower() == "approved"


def normalize(name: str) -> str:
    """Lowercase, strip punctuation and common corporate suffixes so that
    'Atlassian Pty Ltd' and 'atlassian pty. ltd' compare equal."""
    if not name:
        return ""
    n = name.lower()
    n = re.sub(r"[.,]", "", n)
    n = re.sub(
        r"\b(inc|ltd|limited|llc|plc|pty|sarl|gmbh|corp|corporation|co)\b\.?",
        "",
        n,
    )
    n = re.sub(r"\s+", " ", n).strip()
    return n


def load_suppliers(xlsx_path: str | Path) -> List[Supplier]:
    """Parses the 'Approved Suppliers' sheet. The sheet has a title row,
    a description row, a blank row, then a header row before the data. so I locate the header row dynamically by looking for 'Supplier ID' rather than hardcoding a row number."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    ws = wb.active

    rows = list(ws.iter_rows(values_only=True))
    header_idx = None
    for i, row in enumerate(rows):
        if row and row[0] == "Supplier ID":
            header_idx = i
            break
    if header_idx is None:
        raise ValueError(f"Could not find header row ('Supplier ID') in {xlsx_path}")

    suppliers: List[Supplier] = []
    for row in rows[header_idx + 1 :]:
        if not row or not row[0] or not str(row[0]).startswith("SUP-"):
            continue  # stop at trailing notes/blank rows
        (
            supplier_id,
            vendor_name,
            legal_name,
            category,
            status,
            terms,
            currency,
            vat_id,
            date_approved,
            approved_by,
            notes,
        ) = (list(row) + [None] * 11)[:11]
        suppliers.append(
            Supplier(
                supplier_id=str(supplier_id or ""),
                vendor_name=str(vendor_name or ""),
                legal_name=str(legal_name or ""),
                category=str(category or ""),
                status=str(status or ""),
                payment_terms=str(terms or ""),
                currency=str(currency or ""),
                vat_id=str(vat_id or ""),
                date_approved=str(date_approved or ""),
                approved_by=str(approved_by or ""),
                notes=str(notes or ""),
            )
        )
    return suppliers


def find_supplier(vendor_name: Optional[str], suppliers: List[Supplier]) -> Optional[Supplier]:
    """Returns the best-matching Supplier record for an extracted vendor
    name, or None if nothing matches well enough."""
    if not vendor_name:
        return None

    target = normalize(vendor_name)
    if not target:
        return None

    # 1. Exact normalized match
    for s in suppliers:
        if normalize(s.vendor_name) == target or normalize(s.legal_name) == target:
            return s

    # 2. Fuzzy fallback
    best: Optional[Supplier] = None
    best_score = 0.0
    for s in suppliers:
        for candidate in (s.vendor_name, s.legal_name):
            score = difflib.SequenceMatcher(None, target, normalize(candidate)).ratio()
            if score > best_score:
                best_score = score
                best = s

    if best is not None and best_score >= FUZZY_MATCH_THRESHOLD:
        return best
    return None