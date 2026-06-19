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
