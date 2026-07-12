"""
No real Odoo instance/credentials were available for this task, so this
module simulates the two Odoo behaviours the brief cares about:

  1. Creating a Vendor Bill on account.move (create_vendor_bill)
  2. Writing an audit trail entry to the record's chatter (post_chatter_message)

Both are persisted to local JSON files under output/ so a reviewer can open
them and see exactly what would have been sent to Odoo's API.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .schemas import ExtractedInvoice

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"
BILLS_PATH = OUTPUT_DIR / "odoo_mock_db.json"
CHATTER_PATH = OUTPUT_DIR / "audit_log.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(path: Path, data: List[Dict[str, Any]]) -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)


def reset() -> None:
    """Wipes the mock DB / audit log. Called at the start of each pipeline run so demo output doesn't accumulate across runs."""
    _save(BILLS_PATH, [])
    _save(CHATTER_PATH, [])


def load_posted_bills() -> List[Dict[str, Any]]:
    return _load(BILLS_PATH)


def create_vendor_bill(invoice: ExtractedInvoice, supplier_id: str, supplier_name: str) -> Dict[str, Any]:
    """Simulates account.move.create({..., 'move_type': 'in_invoice'}).

    Real equivalent (odoorpc / xmlrpc):
        move_id = models.execute_kw(db, uid, password, 'account.move', 'create', [{
            'move_type': 'in_invoice',
            'partner_id': partner_id,
            'ref': invoice.invoice_number,
            'invoice_date': invoice.invoice_date,
            'invoice_date_due': invoice.due_date,
            'invoice_line_ids': [(0, 0, {...}) for each line item],
        }])
    """
    bills = _load(BILLS_PATH)
    move_id = len(bills) + 1
    record = {
        "id": move_id,
        "move_type": "in_invoice",
        "state": "posted",
        "partner_supplier_id": supplier_id,
        "partner_name": supplier_name,
        "ref": invoice.invoice_number,
        "invoice_date": invoice.invoice_date,
        "invoice_date_due": invoice.due_date,
        "amount_total": invoice.total_amount,
        "currency": invoice.currency,
        "invoice_line_ids": [li.model_dump() for li in invoice.line_items],
        "source_filename": invoice.source_filename,
        "created_at": _now(),
        "created_by": "invoicing-agent (automated)",
    }
    bills.append(record)
    _save(BILLS_PATH, bills)

    post_chatter_message(
        res_id=move_id,
        message=(
            f"Vendor bill auto-created by Invoicing Agent from '{invoice.source_filename}'. "
            f"Vendor: {supplier_name} ({supplier_id}). Invoice #: {invoice.invoice_number}. "
            f"Total: {invoice.currency or ''} {invoice.total_amount}."
        ),
    )
    return record


def post_chatter_message(res_id: Optional[int], message: str, res_model: str = "account.move") -> None:
    """Simulates mail.thread's message_post(), i.e. Odoo's chatter/audit log.

    Real equivalent:
        models.execute_kw(db, uid, password, 'account.move', 'message_post',
                           [res_id], {'body': message})
    """
    entries = _load(CHATTER_PATH)
    entries.append(
        {
            "res_model": res_model,
            "res_id": res_id,
            "timestamp": _now(),
            "author": "Invoicing Agent (automated)",
            "message": message,
        }
    )
    _save(CHATTER_PATH, entries)