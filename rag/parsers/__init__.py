"""
rag/parsers/__init__.py

Document-specific parser registry for Meridian.

When a PDF is ingested, get_parser_for_document() checks the registry
for a matching specific parser. If found, that parser is used in place
of the generic pdf_utils pipeline. If not found, None is returned and
the caller falls back to the generic pipeline.

To add a new specific parser:
  1. Create rag/parsers/<name>.py implementing DocumentParser
  2. Import it here and add an entry to PARSER_REGISTRY

Registry keys are matched against the PDF filename (case-insensitive,
partial match). Order matters — first match wins. Be specific.
"""

from pathlib import Path
from typing import Optional

from .base import DocumentParser
from .as1668_2 import AS16682Parser
from .as1668_4 import AS16684Parser
from .ncc_vol1 import NCCVol1Parser
from .ncc_vol2 import NCCVol2Parser
from .ncc_vol3 import NCCVol3Parser
from .airah_handbook import AIRAHHandbookParser
from .as3500 import AS35001Parser, AS35002Parser, AS35003Parser, AS35004Parser

# Registry: maps filename substring (lowercase) to parser class.
# Order matters — first match wins. More specific keys must come before general ones.
PARSER_REGISTRY: dict[str, type[DocumentParser]] = {
    "1668.2": AS16682Parser,
    "1668_2": AS16682Parser,
    "1668.4": AS16684Parser,
    "1668_4": AS16684Parser,
    # Vol Three before generic "ncc_2022" so ambiguous filenames like
    # "ncc_2022_volume_3.pdf" match Vol Three first.
    "ncc_vol3": NCCVol3Parser,
    "ncc_volume_3": NCCVol3Parser,
    "ncc_2022_vol3": NCCVol3Parser,
    "ncc_2022_volume_3": NCCVol3Parser,
    "volume_three": NCCVol3Parser,
    "plumbing_code": NCCVol3Parser,
    # Vol Two before generic "ncc_2022" for the same reason as Vol Three above.
    "ncc_vol2": NCCVol2Parser,
    "ncc_volume_2": NCCVol2Parser,
    "ncc_2022_vol2": NCCVol2Parser,
    "ncc_2022_volume_2": NCCVol2Parser,
    "volume_two": NCCVol2Parser,
    "ncc_2022": NCCVol1Parser,
    "ncc_vol1": NCCVol1Parser,
    "ncc_volume_1": NCCVol1Parser,
    "2022_ncc_volume_1": NCCVol1Parser,
    "airah_handbook": AIRAHHandbookParser,
    "airah technical handbook": AIRAHHandbookParser,
    "airah_technical_handbook": AIRAHHandbookParser,
    # 3500.2/3/4 are checked before 3500.1 — "water_services_2021" (3500.1)
    # is a substring of "heated_water_services_2021" (3500.4) and would
    # otherwise win on a part-4 filename match.
    "3500.2": AS35002Parser,
    "3500_2": AS35002Parser,
    "sanitary_plumbing": AS35002Parser,
    "3500.3": AS35003Parser,
    "3500_3": AS35003Parser,
    "stormwater_2021": AS35003Parser,
    "3500.4": AS35004Parser,
    "3500_4": AS35004Parser,
    "heated_water_2021": AS35004Parser,
    "3500.1": AS35001Parser,
    "3500_1": AS35001Parser,
    "water_services_2021": AS35001Parser,
}


def get_parser_for_document(filepath: str | Path) -> Optional[DocumentParser]:
    """Return a specific parser for the given PDF, or None if none is registered."""
    name = Path(filepath).name.lower()
    for key, parser_cls in PARSER_REGISTRY.items():
        if key in name:
            return parser_cls()
    return None


__all__ = [
    "get_parser_for_document",
    "DocumentParser",
    "PARSER_REGISTRY",
    "NCCVol2Parser",
    "NCCVol3Parser",
]
