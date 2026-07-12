"""
Real Odoo integration via XML-RPC . NOT wired into main.py's default
pipeline. odoo_mock.py stays the default so the core submission doesn't
depend on a live external service. This module exists to prove the real
integration works end-to-end against a live Odoo instance.
"""
from __future__ import annotations

import os
import xmlrpc.client
from typing import Optional

from dateutil import parser as dateparser
from dotenv import load_dotenv

from .schemas import ExtractedInvoice

load_dotenv()

ODOO_URL = os.environ.get("ODOO_URL", "").rstrip("/")
ODOO_DB = os.environ.get("ODOO_DB")
ODOO_USERNAME = os.environ.get("ODOO_USERNAME")
ODOO_API_KEY = os.environ.get("ODOO_API_KEY")


def _to_iso_date(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    try:
        return dateparser.parse(raw, fuzzy=True).date().isoformat()
    except (ValueError, OverflowError):
        return None


def _connect():
    if not all([ODOO_URL, ODOO_DB, ODOO_USERNAME, ODOO_API_KEY]):
        raise RuntimeError(
            "Missing ODOO_URL / ODOO_DB / ODOO_USERNAME / ODOO_API_KEY in .env"
        )
    common = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/common")
    uid = common.authenticate(ODOO_DB, ODOO_USERNAME, ODOO_API_KEY, {})
    if not uid:
        raise RuntimeError("Odoo authentication failed - check .env values")
    models = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/object")
    return uid, models


def _get_or_create_partner(models, uid, vendor_name: str) -> int:
    partner_ids = models.execute_kw(
        ODOO_DB, uid, ODOO_API_KEY, "res.partner", "search",
        [[["name", "=", vendor_name]]],
    )
    if partner_ids:
        return partner_ids[0]
    return models.execute_kw(
        ODOO_DB, uid, ODOO_API_KEY, "res.partner", "create",
        [{"name": vendor_name, "supplier_rank": 1}],
    )


def create_vendor_bill(invoice: ExtractedInvoice) -> int:
    """Creates a real account.move (move_type='in_invoice' = Vendor Bill)
    and posts a chatter message on it. Returns the new record's id."""
    uid, models = _connect()
    partner_id = _get_or_create_partner(models, uid, invoice.vendor_name)

    line_vals = [
        (0, 0, {
            "name": li.description,
            "quantity": li.quantity or 1,
            "price_unit": li.unit_price if li.unit_price is not None else (li.amount or 0),
        })
        for li in invoice.line_items
    ] or [(0, 0, {"name": f"Invoice {invoice.invoice_number}", "quantity": 1, "price_unit": invoice.total_amount or 0})]

    move_id = models.execute_kw(
        ODOO_DB, uid, ODOO_API_KEY, "account.move", "create",
        [{
            "move_type": "in_invoice",
            "partner_id": partner_id,
            "ref": invoice.invoice_number,
            "invoice_date": _to_iso_date(invoice.invoice_date),
            "invoice_line_ids": line_vals,
        }],
    )

    models.execute_kw(
        ODOO_DB, uid, ODOO_API_KEY, "account.move", "message_post",
        [[move_id]],
        {"body": (
            f"Vendor bill auto-created by Invoicing Agent from '{invoice.source_filename}'. "
            f"Invoice #: {invoice.invoice_number}. Total: {invoice.currency or ''} {invoice.total_amount}."
        )},
    )
    return move_id