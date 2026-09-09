"""GET /documents/page — entitlement-gated PDF page server (Prompt 36 Phase 2).

Serving licensed PDF pages requires the same auth/entitlement/corpus-gate
chain as /query.  Callers must hold a valid JWT for a tenant authorised to
access the corpus that owns the requested document.

Copyright / licensing constraints — do not weaken these:
  1. Only the single requested page is sliced out and rendered.  The browser
     never receives the full document.
  2. All 403 / denial-logging paths from get_request_context() apply here
     identically to every other protected endpoint.
  3. Draft-corpus responses carry an "UNVERIFIED CORPUS" watermark overlay
     (ctx.corpus_watermark == True) and the X-Corpus-Watermark: true header
     so the frontend can surface the same banner used elsewhere.
  4. Cache-Control: no-store prevents browser or CDN caching of licensed pages.

Endpoint
--------
GET /documents/page?document_id=<id>&page=<n>

  document_id  Canonical document identifier from the SSE sources payload,
               e.g. "AS 1668.2-2012" or "NCC 2022 Volume Three".
               URL-encode in the client (encodeURIComponent).

  page         1-indexed PDF page number, matching ParsedChunk.page_number.

Returns PNG (image/png).  The frontend Phase 3 viewer renders it with <img>;
no pdfjs is needed server-side.

File discovery
--------------
_build_doc_file_map() scans documents/ on first call, runs
get_parser_for_document() against each PDF, and maps
document_id → absolute path.  This avoids hardcoding filenames for licensed
documents while staying consistent with the parser registry.
"""

from __future__ import annotations

import io
import threading
from pathlib import Path
from typing import Annotated

import fitz  # PyMuPDF

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from backend.app.context import RequestContext, get_request_context
from config import get_config
from rag.parsers import get_parser_for_document

router = APIRouter(tags=["documents"])

# ── Page render settings ──────────────────────────────────────────────────────

_RENDER_SCALE = 2.0          # 144 dpi effective — clear for a split panel
_WATERMARK_TEXT = "UNVERIFIED CORPUS"
_WATERMARK_FONTSIZE = 48
_WATERMARK_COLOR = (0.85, 0.0, 0.0)   # red
_WATERMARK_OPACITY = 0.35

# ── Lazy document → file map ──────────────────────────────────────────────────

_doc_file_map: dict[str, Path] | None = None
_doc_file_map_lock = threading.Lock()


def _build_doc_file_map() -> dict[str, Path]:
    """Scan documents/ and map document_id → absolute PDF path.

    Uses the same get_parser_for_document() registry as the indexer so the
    mapping stays consistent with what was actually indexed.  Documents with
    no registered parser (fallback generic pipeline) are excluded — they don't
    have a stable document_id to key on.

    First match per document_id wins (matches PARSER_REGISTRY "first key wins"
    behaviour).
    """
    cfg = get_config()
    docs_root = Path(cfg.DOCS_DIR).resolve()
    result: dict[str, Path] = {}

    if not docs_root.exists():
        return result

    for pdf_path in sorted(docs_root.rglob("*.pdf")):
        parser = get_parser_for_document(pdf_path)
        if parser is None:
            continue
        doc_id = parser.document_id
        if doc_id not in result:
            result[doc_id] = pdf_path

    return result


def _get_doc_file_map() -> dict[str, Path]:
    """Return the cached document → file map, building it on first call."""
    global _doc_file_map
    if _doc_file_map is None:
        with _doc_file_map_lock:
            if _doc_file_map is None:
                _doc_file_map = _build_doc_file_map()
    return _doc_file_map


# ── Endpoint ──────────────────────────────────────────────────────────────────

@router.get("/documents/page")
def get_document_page(
    document_id: Annotated[str, Query(description="Canonical document_id from sources payload")],
    page: Annotated[int, Query(ge=1, description="1-indexed PDF page number")],
    ctx: RequestContext = Depends(get_request_context),
) -> Response:
    """Serve a single PDF page as PNG.

    Raises:
        403 — auth/entitlement/corpus-gate failure (handled by main.py)
        404 — unknown document_id or PDF file missing from disk
        400 — page number out of range for this document
    """
    doc_map = _get_doc_file_map()
    pdf_path = doc_map.get(document_id)

    if pdf_path is None:
        raise HTTPException(
            status_code=404,
            detail=f"Document '{document_id}' not found in the indexed document set.",
        )
    if not pdf_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Document '{document_id}' is registered but the source PDF is missing.",
        )

    try:
        doc = fitz.open(str(pdf_path))
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Failed to open document.",
        )

    try:
        page_count = doc.page_count
        page_idx = page - 1  # fitz is 0-indexed
        if page_idx < 0 or page_idx >= page_count:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Page {page} is out of range for '{document_id}' "
                    f"({page_count} pages)."
                ),
            )

        fitz_page = doc[page_idx]

        if ctx.corpus_watermark:
            _apply_watermark(fitz_page)

        matrix = fitz.Matrix(_RENDER_SCALE, _RENDER_SCALE)
        pixmap = fitz_page.get_pixmap(matrix=matrix, alpha=False)
        png_bytes = pixmap.tobytes("png")

    finally:
        doc.close()

    headers = {
        "Cache-Control": "no-store",
        "X-Document-Page-Count": str(page_count),
        "X-Corpus-Watermark": "true" if ctx.corpus_watermark else "false",
    }
    return Response(content=png_bytes, media_type="image/png", headers=headers)


# ── Watermark helper ──────────────────────────────────────────────────────────

def _apply_watermark(page: fitz.Page) -> None:
    """Draw a diagonal 'UNVERIFIED CORPUS' stamp on the in-memory page object.

    Modifies the page in memory only — never written to the source PDF.
    The watermark is rendered into the pixmap when page.get_pixmap() is
    called immediately after.

    Uses TextWriter + morph matrix because page.insert_text() only accepts
    rotate values that are multiples of 90.
    """
    rect = page.rect
    font = fitz.Font("helv")
    writer = fitz.TextWriter(rect)
    pivot = fitz.Point(rect.width / 2, rect.height / 2)
    writer.append(pivot, _WATERMARK_TEXT, fontsize=_WATERMARK_FONTSIZE, font=font)
    # fitz.Matrix(degrees) produces a rotation matrix; morph=(pivot, mat)
    # rotates all text positions around the pivot point.
    writer.write_text(
        page,
        color=_WATERMARK_COLOR,
        opacity=_WATERMARK_OPACITY,
        morph=(pivot, fitz.Matrix(45)),
        overlay=True,
    )
