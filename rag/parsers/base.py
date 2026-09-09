"""
rag/parsers/base.py

Abstract base class for all document-specific parsers in Meridian.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ParsedChunk:
    """
    A single chunk extracted from a standards document with full citation metadata.
    All string fields default to empty string so callers can safely call .strip().
    """
    text: str
    document_id: str          # e.g. "AS 1668.2-2012"
    clause_id: str            # e.g. "2.8.5.3", "C2.8.3", "A::A1"
    section_title: str        # e.g. "Mechanical Ventilation — Supply Systems"
    clause_title: str         # e.g. "Air-handling system supplying air to multiple enclosures"
    section_number: str       # e.g. "2", "A"

    is_normative: bool = True
    is_commentary: bool = False
    is_table: bool = False
    is_appendix: bool = False
    normative_uncertain: bool = False  # True when an appendix's (normative)/(informative)
                                        # designation could not be confidently read; is_normative
                                        # defaults to False in that case rather than assuming normative

    table_id: str = ""        # e.g. "A1", "2.1" (populated when is_table=True)
    table_title: str = ""

    cross_refs: list[str] = field(default_factory=list)

    page_number: int = 0
    source_file: str = ""
    # Normalised clause-header bounding box: (x0, top, x1, bottom) in 0-1 space,
    # top-left origin, captured at header-detection time (Prompt 35).  None when
    # not yet captured (existing indexes) or when the header line could not be
    # located among pdfplumber word objects.
    bbox: tuple[float, float, float, float] | None = None

    # State schedule fields — only populated for state variation chunks
    is_state_schedule: bool = False
    state: str = ""               # e.g. "NSW"
    state_name: str = ""          # e.g. "New South Wales"
    modifies_clause: str = ""     # base clause this modifies e.g. "F6D6"
    modification_type: str = ""   # "replace_full" | "replace_sub" | "insert" | "new_clause"

    def to_metadata(self) -> dict:
        """Return metadata dict for LlamaIndex node extra_info."""
        return {
            "document_id": self.document_id,
            "clause_id": self.clause_id,
            "section_title": self.section_title,
            "clause_title": self.clause_title,
            "section_number": self.section_number,
            "is_normative": self.is_normative,
            "is_commentary": self.is_commentary,
            "is_table": self.is_table,
            "is_appendix": self.is_appendix,
            "normative_uncertain": self.normative_uncertain,
            "table_id": self.table_id,
            "table_title": self.table_title,
            "cross_refs": self.cross_refs,
            "page_number": self.page_number,
            "source_file": self.source_file,
            "bbox": self.bbox,
            "is_state_schedule": self.is_state_schedule,
            "state": self.state,
            "state_name": self.state_name,
            "modifies_clause": self.modifies_clause,
            "modification_type": self.modification_type,
            # Standard metadata fields expected by the rest of the pipeline
            "standard": self.document_id,
        }


class DocumentParser(ABC):
    """
    Abstract base class for document-specific parsers.

    Subclasses implement parse() to return a list of ParsedChunk objects.
    The indexer calls parse() and converts chunks to LlamaIndex TextNode objects,
    bypassing SimpleDirectoryReader and pdf_utils entirely for this document.
    """

    def _locate_header_bbox(
        self,
        first_token: str,
        words: list[dict],
        width: float,
        height: float,
    ) -> "tuple[float, float, float, float] | None":
        """Return the normalised bbox of the clause-header line, or None.

        Searches pdfplumber word objects for the first occurrence of
        first_token that is the leftmost word on its baseline (top ±3 pt).
        The leftmost check distinguishes a clause header (token IS the first
        word at the left margin) from the same token appearing in a cross-
        reference mid-sentence.  Returns None when no qualifying match is
        found or page dimensions are degenerate.

        Coordinate convention: (x0, top, x1, bottom) in 0-1 space,
        top-left origin — matches pdfplumber's native origin.
        """
        if not words or width <= 0 or height <= 0 or not first_token:
            return None
        anchor = None
        for w in words:
            if w.get("text", "").strip() != first_token:
                continue
            top_ref = w["top"]
            line_words = [lw for lw in words if abs(lw.get("top", 0) - top_ref) <= 3]
            if not any(lw["x0"] < w["x0"] - 2 for lw in line_words if lw is not w):
                anchor = w
                break
        if anchor is None:
            return None
        top_ref = anchor["top"]
        line_words = [w for w in words if abs(w.get("top", 0) - top_ref) <= 3]
        x0 = min(w["x0"] for w in line_words)
        top = min(w["top"] for w in line_words)
        x1 = max(w["x1"] for w in line_words)
        bottom = max(w["bottom"] for w in line_words)
        return (x0 / width, top / height, x1 / width, bottom / height)

    @abstractmethod
    def parse(self, filepath: str | Path) -> list[ParsedChunk]:
        """
        Parse the given PDF and return structured chunks.

        Args:
            filepath: Absolute path to the PDF file.

        Returns:
            List of ParsedChunk objects. Must not be empty for a valid document.

        Raises:
            ValueError: If the file cannot be parsed.
        """
        ...

    @property
    @abstractmethod
    def document_id(self) -> str:
        """Human-readable document identifier, e.g. 'AS 1668.2-2012'."""
        ...
