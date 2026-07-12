"""
Mock "email monitoring" (stage 1) and mock "PDF identification" (stage 2).

Due to no real inbox/IMAP/Gmail access being available for this exercise, so this
module simulates an inbox by treating each PDF in data/sample_invoices/ as
an already-filtered "message with an application/pdf attachment" arriving
in filename order.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


@dataclass
class InboxMessage:
    message_id: str
    filename: str
    pdf_bytes: bytes
    simulated_sender: str


def scan_inbox(data_dir: str | Path) -> Iterator[InboxMessage]:
    """Yields one InboxMessage per PDF, sorted by filename so the demo run
    is deterministic and reproducible."""
    data_dir = Path(data_dir)
    pdf_paths = sorted(data_dir.glob("*.pdf"))
    for i, path in enumerate(pdf_paths, start=1):
        yield InboxMessage(
            message_id=f"mock-msg-{i:03d}",
            filename=path.name,
            pdf_bytes=path.read_bytes(),
            simulated_sender=f"billing@{path.stem.split('_')[1].lower() if '_' in path.stem else 'vendor'}.example.com",
        )