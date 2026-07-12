"""
Anything that isn't auto-posted lands here, in output/review_queue.json. This is the stand-in for "a clear, user-facing
notification" and the "manual Supplier Evaluation review" queue.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from .schemas import ExtractedInvoice, ValidationResult

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"
QUEUE_PATH = OUTPUT_DIR / "review_queue.json"


def _load() -> List[Dict[str, Any]]:
    if not QUEUE_PATH.exists():
        return []
    with open(QUEUE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(data: List[Dict[str, Any]]) -> None:
    OUTPUT_DIR.mkdir(exist_ok=True)
    with open(QUEUE_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)


def reset() -> None:
    _save([])


def add(invoice: ExtractedInvoice, result: ValidationResult) -> None:
    entries = _load()
    entries.append(
        {
            "flagged_at": datetime.now(timezone.utc).isoformat(),
            "action": result.action.value,
            "source_filename": invoice.source_filename,
            "vendor_name": invoice.vendor_name,
            "invoice_number": invoice.invoice_number,
            "reasons": result.reasons,
            "missing_fields": result.missing_fields,
            "extraction_mode": invoice.extraction_mode,
        }
    )
    _save(entries)


def load() -> List[Dict[str, Any]]:
    return _load()