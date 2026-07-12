#!/usr/bin/env python3
"""
Entry point for the Huma invoicing agent prototype.

Usage:
    python main.py                  # auto: uses Gemini if GOOGLE_API_KEY is set, else the offline mock
    python main.py --mode mock      # force the offline stub (no API calls)
    python main.py --mode gemini    # force the real Gemini/ADK path (requires GOOGLE_API_KEY in .env)
    python main.py --data-dir path/to/other/pdfs
"""
from __future__ import annotations

import argparse
from pathlib import Path

from src.pipeline import DEFAULT_DATA_DIR, DEFAULT_SUPPLIERS_XLSX, print_summary, run_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Huma automated invoicing agent (prototype)")
    parser.add_argument("--mode", choices=["auto", "gemini", "mock"], default="auto")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--suppliers-xlsx", type=Path, default=DEFAULT_SUPPLIERS_XLSX)
    parser.add_argument("--odoo", choices=["mock", "real"], default="mock", dest="odoo_backend")
    args = parser.parse_args()

    results = run_pipeline(data_dir=args.data_dir, suppliers_xlsx=args.suppliers_xlsx, mode=args.mode, odoo_backend=args.odoo_backend)
    print_summary(results)


if __name__ == "__main__":
    main()