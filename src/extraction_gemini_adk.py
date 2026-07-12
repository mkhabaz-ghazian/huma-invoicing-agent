"""
Google ADK wrapping a Gemini model with native PDF document understanding.

Gemini reads the PDF's vision layout and embedded text layer together, so it isn't thrown by the two-column headers that
extraction_mock.py's regexes had to work around.

ADK's LlmAgent(output_schema=<PydanticModel>) makes the agent's final
response a JSON string conforming to that schema, same ergonomics as
calling google-genai directly, inside an agent/Runner/session abstraction
that's easy to extend later. output_schema cannot be combined with `tools`
on most models fine here, this agent's only job is reading the document.
"""
from __future__ import annotations

import asyncio
import json
import os
import uuid
from typing import Optional

from dotenv import load_dotenv
from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from .schemas import ExtractedInvoice

load_dotenv()

APP_NAME = "huma_invoicing_agent"
MODEL_NAME = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")

_INSTRUCTION = """You are an invoice-data-extraction agent for an accounts
payable pipeline. You will be given a single vendor bill / invoice / receipt
as a PDF. Read it carefully, including tables and any two-column headers,
and extract the following as a JSON object matching the provided schema:

- vendor_name: the entity ISSUING the bill (not "Huma", the recipient).
- invoice_number: the unique identifier for the bill. If the document is a
  receipt use the receipt number. If truly no such identifier is printed
  anywhere on the document, return null - do not invent one.
- invoice_date: the date the document was issued, as printed.
- due_date: the payment deadline, as printed. If the document shows the
  payment was already collected immediately (e.g. "charged to card",
  "PAID", a receipt for a completed payment) and no future due date is
  printed, return null rather than guessing a date.
- total_amount: the final numeric amount due, including tax, as a number
  (no currency symbol or thousands separators).
- currency: your best guess at the ISO currency code from symbols/context.
- payment_terms: e.g. "Net 30", "Net 14", or a description of an immediate
  card charge.
- line_items: each row of the itemised table (description, quantity,
  unit_price, amount). Omit subtotal/tax/total summary rows.
- document_type: "invoice", "receipt", or "credit_note".
- payment_status: "paid" if the document indicates the amount has already
  been collected/settled, otherwise "unpaid".
- extraction_notes: briefly flag anything you are unsure about. Leave null
  if you're confident in every field.

Only report what is actually printed on the document. If a field is not
present anywhere, set it to null, do not guess or fabricate values.
"""


def _build_agent() -> LlmAgent:
    return LlmAgent(
        model=MODEL_NAME,
        name="invoice_extraction_agent",
        description="Extracts structured vendor-bill data from a PDF using Gemini's native document understanding.",
        instruction=_INSTRUCTION,
        output_schema=ExtractedInvoice,
        output_key="extracted_invoice_json",
    )


async def _extract_async(pdf_bytes: bytes, filename: str) -> ExtractedInvoice:
    agent = _build_agent()
    session_service = InMemorySessionService()
    runner = Runner(agent=agent, app_name=APP_NAME, session_service=session_service)

    user_id = "invoicing-pipeline"
    session_id = f"extract-{uuid.uuid4().hex[:8]}"
    await session_service.create_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)

    content = types.Content(
        role="user",
        parts=[
            types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf"),
            types.Part(text=f"Extract the required fields from this document ({filename})."),
        ],
    )

    final_text: Optional[str] = None
    async for event in runner.run_async(user_id=user_id, session_id=session_id, new_message=content):
        if event.is_final_response() and event.content and event.content.parts:
            final_text = event.content.parts[0].text

    if not final_text:
        raise RuntimeError(f"Gemini/ADK extraction returned no response for {filename}")

    data = json.loads(final_text)
    data["source_filename"] = filename
    data["extraction_mode"] = "gemini_adk"
    return ExtractedInvoice.model_validate(data)


def extract_with_gemini(pdf_bytes: bytes, filename: str) -> ExtractedInvoice:
    """Sync wrapper - pipeline.py stays sync/simple, this hides the asyncio
    plumbing ADK's Runner requires."""
    return asyncio.run(_extract_async(pdf_bytes, filename))