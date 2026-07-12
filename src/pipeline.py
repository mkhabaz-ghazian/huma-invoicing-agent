"""
Orchestrates the four stages from the brief:

  1. Email monitoring   -> inbox.scan_inbox
  2. PDF identification -> (built into scan_inbox: only *.pdf is yielded)
  3. Intelligent parsing-> extraction_gemini_adk.extract_with_gemini or extraction_mock.extract_mock
  4. Odoo integration    -> odoo_mock.create_vendor_bill / review_queue.add
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Literal, Optional

from dotenv import load_dotenv

from . import odoo_mock, review_queue
from .inbox import scan_inbox
from .schemas import Action, ExtractedInvoice, ValidationResult
from .suppliers import load_suppliers
from .validation import validate_invoice

load_dotenv()

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = REPO_ROOT / "data" / "sample_invoices"
DEFAULT_SUPPLIERS_XLSX = REPO_ROOT / "data" / "approved_suppliers.xlsx"
RUN_LOG_PATH = REPO_ROOT / "output" / "run_log.json"

Mode = Literal["auto", "gemini", "mock"]


@dataclass
class PipelineItemResult:
    filename: str
    extraction: ExtractedInvoice
    validation: ValidationResult
    odoo_record_id: Optional[int] = None


def _resolve_mode(mode: Mode) -> Literal["gemini", "mock"]:
    if mode == "gemini":
        return "gemini"
    if mode == "mock":
        return "mock"
    return "gemini" if os.environ.get("GOOGLE_API_KEY") else "mock"


def _extract(pdf_bytes: bytes, filename: str, resolved_mode: str) -> ExtractedInvoice:
    if resolved_mode == "gemini":
        from .extraction_gemini_adk import extract_with_gemini

        return extract_with_gemini(pdf_bytes, filename)
    from .extraction_mock import extract_mock

    return extract_mock(pdf_bytes, filename)


def run_pipeline(
    data_dir: Path = DEFAULT_DATA_DIR,
    suppliers_xlsx: Path = DEFAULT_SUPPLIERS_XLSX,
    mode: Mode = "auto",
    odoo_backend: Literal["mock", "real"] = "mock",
) -> List[PipelineItemResult]:
    resolved_mode = _resolve_mode(mode)
    print(f"[pipeline] extraction mode = {resolved_mode!r} "
          f"({'live Gemini/ADK call' if resolved_mode == 'gemini' else 'offline regex stub, no API key found'})")
    print(f"[pipeline] odoo backend = {odoo_backend!r}")

    odoo_mock.reset()
    review_queue.reset()

    suppliers = load_suppliers(suppliers_xlsx)
    posted_keys = set()

    results: List[PipelineItemResult] = []

    for msg in scan_inbox(data_dir):
        print(f"\n[pipeline] processing {msg.filename} ...")
        try:
            invoice = _extract(msg.pdf_bytes, msg.filename, resolved_mode)
        except Exception as exc:  # noqa: BLE001
            print(f"[pipeline]   extraction FAILED: {exc}")
            invoice = ExtractedInvoice(source_filename=msg.filename, extraction_mode=resolved_mode)  # type: ignore[arg-type]
            result = ValidationResult(
                action=Action.FLAG_INCOMPLETE,
                reasons=[f"Extraction raised an exception: {exc}"],
                missing_fields=["ALL - extraction failed"],
            )
            review_queue.add(invoice, result)
            results.append(PipelineItemResult(filename=msg.filename, extraction=invoice, validation=result))
            continue

        result = validate_invoice(invoice, suppliers, posted_keys)
        print(f"[pipeline]   vendor={invoice.vendor_name!r} invoice_number={invoice.invoice_number!r} "
              f"-> {result.action.value}")

        odoo_id = None
        if result.action == Action.AUTO_POST:
            if odoo_backend == "real":
                from .odoo_real import create_vendor_bill as odoo_create_real
                odoo_id = odoo_create_real(invoice)
                print(f"[pipeline]   posted to REAL Odoo, account.move id={odoo_id}")
            else:
                record = odoo_mock.create_vendor_bill(
                    invoice,
                    supplier_id=result.matched_supplier_id,
                    supplier_name=result.matched_supplier_name,
                )
                odoo_id = record["id"]
            vendor_key = result.matched_supplier_id or (invoice.vendor_name or "").strip().lower()
            posted_keys.add(f"{vendor_key}::{(invoice.invoice_number or '').strip().lower()}")
        elif result.action == Action.NO_ACTION_ALREADY_PAID:
            odoo_mock.post_chatter_message(
                res_id=None,
                message=(
                    f"Received '{invoice.source_filename}' - already-paid receipt, "
                    f"no vendor bill created. {result.reasons[0] if result.reasons else ''}"
                ),
            )
        else:
            review_queue.add(invoice, result)

        results.append(
            PipelineItemResult(filename=msg.filename, extraction=invoice, validation=result, odoo_record_id=odoo_id)
        )

    _write_run_log(results, resolved_mode)
    return results


def _write_run_log(results: List[PipelineItemResult], resolved_mode: str) -> None:
    RUN_LOG_PATH.parent.mkdir(exist_ok=True)
    payload = {
        "extraction_mode": resolved_mode,
        "items": [
            {
                "filename": r.filename,
                "action": r.validation.action.value,
                "reasons": r.validation.reasons,
                "missing_fields": r.validation.missing_fields,
                "matched_supplier_id": r.validation.matched_supplier_id,
                "odoo_record_id": r.odoo_record_id,
                "extraction": r.extraction.model_dump(),
            }
            for r in results
        ],
    }
    with open(RUN_LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, default=str)


def print_summary(results: List[PipelineItemResult]) -> None:
    print("\n" + "=" * 78)
    print(f"{'File':<32} {'Action':<24} {'Notes'}")
    print("-" * 78)
    for r in results:
        note = r.validation.reasons[0] if r.validation.reasons else ""
        print(f"{r.filename:<32} {r.validation.action.value:<24} {note[:60]}")
    print("=" * 78)
    counts: dict = {}
    for r in results:
        counts[r.validation.action.value] = counts.get(r.validation.action.value, 0) + 1
    print("Totals:", counts)
    print(f"\nFull details: output/run_log.json")
    print(f"Posted vendor bills: output/odoo_mock_db.json")
    print(f"Odoo chatter / audit trail: output/audit_log.json")
    print(f"Human review queue (SE / incomplete / duplicate): output/review_queue.json")