"""
Meridian — AI-powered knowledge card extraction from documents.

Extracts structured engineering knowledge cards from text or PDFs using
models.ModelRole.KNOWLEDGE_CARD_EXTRACTION (see models.py for the resolved
model ID). Only called when the user explicitly requests extraction. Text is
chunked to stay within context limits; duplicate titles are deduplicated.
"""

from __future__ import annotations

import json
import os
from typing import Callable, Optional

from models import ModelRole, resolve_model


_EXTRACTION_PROMPT = """\
You are extracting structured engineering knowledge cards from a technical document.

For each distinct engineering concept, rule, method, value, or design guideline
you find, create a knowledge card.

Return ONLY a JSON array. No preamble, no explanation.
Each card must have exactly these fields:
{{
  "title": "concise name of the concept (max 8 words)",
  "topic": "broad topic category (2-4 words)",
  "discipline": "mechanical|hydraulic|fire|electrical|general",
  "tags": ["tag1", "tag2", "tag3"],
  "summary": "1-2 sentence plain English summary",
  "content": "full explanation in markdown, including:\\n  - key values or formulas\\n  - applicable conditions or limits\\n  - standard clause reference if present\\n  maximum 300 words",
  "source": "{source_name}",
  "source_page": "page number if visible, else empty string"
}}

Rules:
- Each card covers ONE concept only
- Include specific numbers, limits, and formula symbols
- Tags must include the standard reference if one is cited (e.g. 'AS 1668.2 Cl. 4.3')
- Do not create cards for introductory or administrative content
  (contents pages, forewords, bibliographies)
- Maximum {max_cards} cards
- If no engineering content is found, return []

Document source: {source_name}
Discipline: {discipline}

Document text:
{text}
"""


def extract_cards_from_text(
    text: str,
    source_name: str,
    discipline: str = "general",
    max_cards: int = 20,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> list[dict]:
    """Extract knowledge cards from document text using the Claude API.

    Splits text into overlapping chunks and processes each chunk independently.
    Deduplicates cards by title before returning.

    Args:
        text:              Full document text.
        source_name:       Human-readable document name (used in card source field).
        discipline:        Primary discipline for extraction hints.
        max_cards:         Maximum total cards to return.
        progress_callback: Optional callable(current, total, message) for progress.

    Returns:
        List of card dicts ready to pass to add_card().
    """
    import anthropic

    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

    chunk_size = 8000
    overlap = 500
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunks.append(text[start:end])
        start = end - overlap if end < len(text) else end

    if not chunks:
        return []

    cards_per_chunk = max(1, max_cards // len(chunks))
    all_cards: list[dict] = []
    seen_titles: set[str] = set()

    for i, chunk in enumerate(chunks):
        if progress_callback:
            progress_callback(
                i + 1,
                len(chunks),
                f"Extracting cards from section {i + 1} of {len(chunks)}...",
            )

        prompt = _EXTRACTION_PROMPT.format(
            source_name=source_name,
            discipline=discipline,
            max_cards=cards_per_chunk,
            text=chunk,
        )

        try:
            response = client.messages.create(
                # ModelRole.KNOWLEDGE_CARD_EXTRACTION -- a FIXED role, mode
                # is not meaningful for this Knowledge Hub feature (it has
                # no concise/standard/detailed concept of its own), so
                # "standard" is passed only to satisfy resolve_model()'s
                # required mode argument.
                model=resolve_model(ModelRole.KNOWLEDGE_CARD_EXTRACTION, "standard"),
                max_tokens=4096,
                messages=[{"role": "user", "content": prompt}],
            )

            raw = response.content[0].text.strip()

            # Strip markdown code fences if present
            if raw.startswith("```"):
                lines = raw.split("\n", 1)
                raw = lines[1] if len(lines) > 1 else raw
                raw = raw.rsplit("```", 1)[0]

            extracted = json.loads(raw)
            if not isinstance(extracted, list):
                continue

            for card in extracted:
                title = card.get("title", "").strip()
                title_key = title.lower()
                if title_key and title_key not in seen_titles:
                    seen_titles.add(title_key)
                    card["ai_generated"] = True
                    card["pinned"] = False
                    card.setdefault("source_page", "")
                    all_cards.append(card)

        except (json.JSONDecodeError, IndexError, KeyError):
            continue
        except Exception:
            continue

    return all_cards[:max_cards]


def extract_cards_from_pdf(
    filepath: str,
    source_name: str,
    discipline: str = "general",
    max_cards: int = 40,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> list[dict]:
    """Extract knowledge cards from a PDF file.

    Uses the same tiered extraction pipeline as the RAG indexer (pdfminer →
    pymupdf fallback). Falls back to pdfminer.high_level directly if the
    rag.pdf_utils module is unavailable.

    Args:
        filepath:          Path to the PDF file.
        source_name:       Document name shown in card source fields.
        discipline:        Primary discipline for extraction guidance.
        max_cards:         Maximum total cards to extract.
        progress_callback: Optional progress callback.

    Returns:
        List of card dicts ready to pass to add_card().
    """
    full_text = ""

    try:
        from rag.pdf_utils import extract_pdf
        pages, _report = extract_pdf(filepath)
        full_text = "\n\n".join(pages)
    except Exception:
        try:
            from pdfminer.high_level import extract_text
            full_text = extract_text(filepath) or ""
        except Exception:
            return []

    if not full_text.strip():
        return []

    return extract_cards_from_text(
        full_text,
        source_name,
        discipline,
        max_cards,
        progress_callback,
    )
