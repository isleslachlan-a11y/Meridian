"""
Meridian — Filename-to-metadata mapping for indexed standards documents.

Every indexed chunk carries structured metadata (standard name, discipline,
publisher) sourced from this map. Add new entries to STANDARD_METADATA when
indexing new documents — the key is a lowercase substring of the filename
with dots and hyphens stripped.
"""

from __future__ import annotations

import os

STANDARD_METADATA: dict[str, dict] = {
    "as1668.2": {
        "standard": "AS 1668.2",
        "full_title": "Mechanical ventilation in buildings",
        "discipline": "mechanical",
        "series": "AS 1668",
        "publisher": "Standards Australia",
    },
    "as1668.4": {
        "standard": "AS 1668.4",
        "full_title": "Natural ventilation of buildings",
        "discipline": "mechanical",
        "series": "AS 1668",
        "publisher": "Standards Australia",
    },
    "as3500.1": {
        "standard": "AS 3500.1",
        "full_title": "Water services",
        "discipline": "hydraulic",
        "series": "AS 3500",
        "publisher": "Standards Australia",
    },
    "as3500.2": {
        "standard": "AS 3500.2",
        "full_title": "Sanitary plumbing and drainage",
        "discipline": "hydraulic",
        "series": "AS 3500",
        "publisher": "Standards Australia",
    },
    "as3500.3": {
        "standard": "AS 3500.3",
        "full_title": "Stormwater drainage",
        "discipline": "hydraulic",
        "series": "AS 3500",
        "publisher": "Standards Australia",
    },
    "as3500.4": {
        "standard": "AS 3500.4",
        "full_title": "Heated water services",
        "discipline": "hydraulic",
        "series": "AS 3500",
        "publisher": "Standards Australia",
    },
    "asnzs3666": {
        "standard": "AS/NZS 3666",
        "full_title": "Air-handling and water systems - Microbial control",
        "discipline": "mechanical",
        "series": "AS/NZS 3666",
        "publisher": "Standards Australia",
    },
    "ncc_vol1": {
        "standard": "NCC Volume 1",
        "full_title": "National Construction Code Volume 1",
        "discipline": "general",
        "series": "NCC",
        "publisher": "ABCB",
    },
    "ncc_vol3": {
        "standard": "NCC Volume 3",
        "full_title": "National Construction Code Volume 3 - Plumbing Code",
        "discipline": "hydraulic",
        "series": "NCC",
        "publisher": "ABCB",
    },
    "da09": {
        "standard": "AIRAH DA09",
        "full_title": "Air Conditioning Load Estimation",
        "discipline": "mechanical",
        "series": "AIRAH DA",
        "publisher": "AIRAH",
    },
    "cibse_a": {
        "standard": "CIBSE Guide A",
        "full_title": "Environmental Design",
        "discipline": "mechanical",
        "series": "CIBSE Guide",
        "publisher": "CIBSE",
    },
    "cibse_b": {
        "standard": "CIBSE Guide B",
        "full_title": "Heating, Ventilating, Air Conditioning and Refrigeration",
        "discipline": "mechanical",
        "series": "CIBSE Guide",
        "publisher": "CIBSE",
    },
    "bsria": {
        "standard": "BSRIA Guide",
        "full_title": "BSRIA Design Guide",
        "discipline": "mechanical",
        "series": "BSRIA",
        "publisher": "BSRIA",
    },
    "airah": {
        "standard": "AIRAH Guide",
        "full_title": "AIRAH Technical Handbook",
        "discipline": "mechanical",
        "series": "AIRAH",
        "publisher": "AIRAH",
    }, 
}


def get_metadata_for_file(filepath: str) -> dict:
    """Return the metadata dict for a given PDF filepath.

    Matches by checking whether any STANDARD_METADATA key (dots/hyphens stripped)
    appears as a substring of the cleaned filename. Returns a minimal fallback
    dict if no match is found.
    """
    filename = os.path.basename(filepath).lower()
    filename_clean = filename.replace("-", "").replace("_", "").replace(" ", "").replace(".", "")

    for key, meta in STANDARD_METADATA.items():
        key_clean = key.replace(".", "").replace("-", "")
        if key_clean in filename_clean:
            return dict(meta)

    return {
        "standard": "Unknown",
        "discipline": "general",
        "publisher": "Unknown",
    }
