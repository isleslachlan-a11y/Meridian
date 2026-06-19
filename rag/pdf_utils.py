"""
Meridian — Tiered PDF extraction pipeline.

Classifies each PDF into a quality tier and applies the best available
extractor. Primary document type is scanned_ocr (AS/NZS standards from
the Standards Australia portal pre-2015): pymupdf handles these better
than pdfminer because it uses a different text extraction path that
recovers thin OCR overlays more reliably.

Tiers:
  digital     — native PDF, clean text layer → pdfminer
  scanned_ocr — printer scan with OCR layer  → pymupdf
  unreadable  — no extractable text          → manual ocrmypdf step
"""

from __future__ import annotations

import os
import re
import statistics
from typing import Optional

# ── Tier thresholds ───────────────────────────────────────────────────────────

_DIGITAL_MIN_CHARS = 800
_WORD_LEN_LOW = 4.0
_WORD_LEN_HIGH = 9.0
_HYPHEN_RATE_THRESHOLD = 0.02
_MARKUP_MARKERS = ("%PDF", "1 0 obj", "endobj")
_SAMPLE_START = 4   # 0-indexed (skip first 4 pages — front matter)
_SAMPLE_END = 15    # sample up to page 15

# ── Text cleaning patterns ────────────────────────────────────────────────────

_HYPHEN_NEWLINE_RE = re.compile(r'(\w+)-\n(\w+)')
_CLAUSE_NUM_RE = re.compile(r'(\d)\s\.\s(\d)')
_SPACED_CHAR_RE = re.compile(r'\b([a-zA-Z] ){4,}[a-zA-Z]\b')
_LIGATURES = [("ﬁ", "fi"), ("ﬂ", "fl"), ("ﬀ", "ff"), ("ﬃ", "ffi"), ("ﬄ", "ffl")]


# ── Classification ────────────────────────────────────────────────────────────

def classify_pdf(filepath: str) -> dict:
    """Classify a PDF into digital, scanned_ocr, or unreadable.

    Samples pages 5-15 (skipping front matter) and measures extraction
    quality metrics to determine the best extractor for the document.

    Returns:
        dict with keys: filepath, tier, confidence, avg_chars_per_page,
        avg_word_length, hyphenation_rate, recommended_extractor, notes
    """
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer

    result: dict = {
        "filepath": filepath,
        "tier": "unreadable",
        "confidence": 0.0,
        "avg_chars_per_page": 0.0,
        "avg_word_length": 0.0,
        "hyphenation_rate": 0.0,
        "recommended_extractor": "ocrmypdf",
        "notes": "",
    }

    try:
        all_pages = list(extract_pages(filepath))
        total_pages = len(all_pages)
        if total_pages == 0:
            result["notes"] = "No pages found"
            return result

        sample_start = min(_SAMPLE_START, total_pages - 1)
        sample_end = min(_SAMPLE_END, total_pages)
        sample_pages = all_pages[sample_start:sample_end]

        page_texts = []
        for page_layout in sample_pages:
            text = "".join(
                el.get_text()
                for el in page_layout
                if isinstance(el, LTTextContainer)
            )
            page_texts.append(text)

        all_text = "\n".join(page_texts)
        if not all_text.strip():
            result["notes"] = "No text extracted from sample pages"
            return result

        # Raw markup check
        if any(m in all_text[:200] for m in _MARKUP_MARKERS):
            result["notes"] = "Raw PDF markup in extracted text"
            return result

        # Metrics
        pages_with_text = [p for p in page_texts if p.strip()]
        n = len(pages_with_text)
        if n == 0:
            result["notes"] = "All sampled pages empty"
            return result

        avg_chars = sum(len(p) for p in pages_with_text) / n
        words = all_text.split()
        filtered_words = [w for w in words if 1 <= len(w) <= 20]
        avg_word_len = statistics.mean(len(w) for w in filtered_words) if filtered_words else 0.0
        hyphen_count = sum(1 for w in words if w.endswith("-"))
        hyphen_rate = hyphen_count / len(words) if words else 0.0

        result["avg_chars_per_page"] = round(avg_chars, 1)
        result["avg_word_length"] = round(avg_word_len, 2)
        result["hyphenation_rate"] = round(hyphen_rate, 4)

        # Tier classification
        if avg_chars < 50:
            result["tier"] = "unreadable"
            result["confidence"] = 0.9
            result["recommended_extractor"] = "ocrmypdf"
            result["notes"] = f"Avg {avg_chars:.0f} chars/page — below readable threshold"
        elif (
            avg_chars >= _DIGITAL_MIN_CHARS
            and _WORD_LEN_LOW <= avg_word_len <= _WORD_LEN_HIGH
            and hyphen_rate < _HYPHEN_RATE_THRESHOLD
        ):
            result["tier"] = "digital"
            result["confidence"] = 0.85
            result["recommended_extractor"] = "pdfminer"
            result["notes"] = "Clean text layer — native PDF"
        else:
            result["tier"] = "scanned_ocr"
            result["confidence"] = 0.80
            result["recommended_extractor"] = "pymupdf"
            reasons = []
            if avg_chars < _DIGITAL_MIN_CHARS:
                reasons.append(f"low chars/page ({avg_chars:.0f})")
            if not (_WORD_LEN_LOW <= avg_word_len <= _WORD_LEN_HIGH):
                reasons.append(f"unusual word length ({avg_word_len:.1f})")
            if hyphen_rate >= _HYPHEN_RATE_THRESHOLD:
                reasons.append(f"high hyphenation ({hyphen_rate:.3f})")
            result["notes"] = "Scanned/OCR: " + "; ".join(reasons)

    except Exception as exc:
        result["notes"] = f"Classification error: {exc}"

    return result


# ── Extractors ────────────────────────────────────────────────────────────────

def extract_with_pdfminer(filepath: str) -> list[str]:
    """Best for digital-native PDFs. Returns one string per page."""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer

    pages = []
    for page_layout in extract_pages(filepath):
        text = "".join(
            el.get_text()
            for el in page_layout
            if isinstance(el, LTTextContainer)
        )
        pages.append(text)
    return pages


def extract_with_pymupdf(filepath: str) -> list[str]:
    """Best for scanned PDFs with OCR text layer. Returns one string per page.

    pymupdf uses a different text extraction algorithm that handles thin OCR
    overlays better than pdfminer.
    """
    import fitz  # pymupdf

    doc = fitz.open(filepath)
    pages = []
    for page in doc:
        text = page.get_text("text", flags=fitz.TEXT_PRESERVE_LIGATURES)
        pages.append(text)
    doc.close()
    return pages


# ── Text cleaning ─────────────────────────────────────────────────────────────

def clean_extracted_text(text: str, tier: str) -> str:
    """Apply tier-appropriate cleaning to extracted page text.

    All tiers: ligature normalisation, non-printable char removal,
    excess whitespace collapse, page number line removal.

    scanned_ocr additionally: hyphenation repair, clause number repair,
    spaced-out character sequence collapsing.
    """
    # Ligature normalisation
    for ligature, replacement in _LIGATURES:
        text = text.replace(ligature, replacement)

    # Remove null bytes and non-printable chars (keep newlines, tabs, extended ASCII)
    text = re.sub(r'[^\x09\x0A\x20-\x7E\x80-\xFF]', '', text)

    # Collapse 3+ consecutive newlines to 2
    text = re.sub(r'\n{3,}', '\n\n', text)

    # Remove pure page-number lines and "Page N" lines
    lines = text.split('\n')
    cleaned_lines = [
        line for line in lines
        if not re.match(r'^\s*\d{1,4}\s*$', line)
        and not re.match(r'^\s*[Pp]age\s+\d+\s*$', line)
    ]
    text = '\n'.join(cleaned_lines)

    if tier == "scanned_ocr":
        # Repair hyphenated line-breaks: "ventila-\ntion" → "ventilation"
        text = _HYPHEN_NEWLINE_RE.sub(r'\1\2', text)

        # Repair spaced clause numbers: "3 . 1 0 . 1" → "3.10.1"
        for _ in range(3):
            text = _CLAUSE_NUM_RE.sub(r'\1.\2', text)

        # Collapse spaced-out characters: "v e n t i l a t i o n" → "ventilation"
        # Only collapses sequences of 5+ single chars (4 spaces + 1 final char minimum)
        text = _SPACED_CHAR_RE.sub(lambda m: m.group(0).replace(' ', ''), text)

    return text.strip()


# ── Master extraction function ────────────────────────────────────────────────

def extract_pdf(filepath: str) -> tuple[list[str], dict]:
    """Classify a PDF and extract its text using the best available strategy.

    Returns:
        (pages, report) where pages is a list of cleaned per-page strings and
        report is a dict with classification and extraction metrics.
    """
    report: dict = {
        "filepath": filepath,
        "tier": "unknown",
        "confidence": 0.0,
        "recommended_extractor": "pdfminer",
        "notes": "",
        "extractor_used": "none",
        "total_pages": 0,
        "total_chars_extracted": 0,
        "avg_chars_after_cleaning": 0.0,
        "extraction_warnings": [],
    }

    classification = classify_pdf(filepath)
    report.update({
        "tier": classification["tier"],
        "confidence": classification["confidence"],
        "recommended_extractor": classification["recommended_extractor"],
        "notes": classification["notes"],
    })

    tier = classification["tier"]
    primary = "pymupdf" if tier in ("scanned_ocr", "unreadable") else "pdfminer"
    fallback = "pdfminer" if primary == "pymupdf" else "pymupdf"

    _extractors = {
        "pdfminer": extract_with_pdfminer,
        "pymupdf": extract_with_pymupdf,
    }

    def _avg_chars(pages: list[str]) -> float:
        non_empty = [p for p in pages if p.strip()]
        return sum(len(p) for p in non_empty) / len(non_empty) if non_empty else 0.0

    pages: list[str] = []
    extractor_used = primary
    try:
        pages = _extractors[primary](filepath)
    except Exception as exc:
        report["extraction_warnings"].append(f"{primary} failed: {exc}")

    if _avg_chars(pages) < 100:
        try:
            fallback_pages = _extractors[fallback](filepath)
            if _avg_chars(fallback_pages) > _avg_chars(pages):
                pages = fallback_pages
                extractor_used = fallback
                report["extraction_warnings"].append(
                    f"Fell back to {fallback} — {primary} yielded < 100 avg chars/page"
                )
        except Exception as exc:
            report["extraction_warnings"].append(f"{fallback} fallback also failed: {exc}")

    report["extractor_used"] = extractor_used
    report["total_pages"] = len(pages)

    cleaned = [clean_extracted_text(p, tier) for p in pages]
    non_empty = [p for p in cleaned if p.strip()]
    total_chars = sum(len(p) for p in cleaned)
    report["total_chars_extracted"] = total_chars
    report["avg_chars_after_cleaning"] = total_chars / len(non_empty) if non_empty else 0.0

    return cleaned, report


# ── LlamaIndex document builder ───────────────────────────────────────────────

def pages_to_documents(
    pages: list[str],
    filepath: str,
    metadata: dict,
) -> list:
    """Convert extracted page strings to LlamaIndex Document objects.

    Skips pages with fewer than 50 chars after cleaning. Attaches filepath,
    page number, and any caller-supplied metadata to every document.
    """
    from llama_index.core import Document

    docs = []
    filename = os.path.basename(filepath)
    for i, page_text in enumerate(pages):
        if len(page_text.strip()) < 50:
            continue
        docs.append(
            Document(
                text=page_text,
                metadata={
                    "source_file": filename,
                    "filepath": filepath,
                    "page_number": i + 1,
                    **metadata,
                },
            )
        )
    return docs
