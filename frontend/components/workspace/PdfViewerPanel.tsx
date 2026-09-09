"use client";

/**
 * PdfViewerPanel — right-side split panel that renders a single PDF page
 * as a PNG (served by GET /documents/page) with a header-line highlight
 * marker overlaid at the captured bbox position (Prompt 36 Phase 3).
 *
 * Layout contract with the parent (Drawing Library Phase D): hosted as the
 * "Clause" tab's content inside RightPanelTabs.tsx, which owns the shared
 * outer column (width/border) that used to live on this component's own
 * root div -- everything below the root (header, notices, scroll body,
 * overlay positioning, fetch/error handling) is unchanged from Phase 4.
 *   - onDismiss() → parent clears the Clause tab's content, which drops it
 *     from the visible tab bar (a tab only shows when it has content).
 *
 * Two sub-states beyond normal loading:
 *   "no_position"  — bbox is null; page is still opened (page_number always
 *                    reliable), header marker is omitted, a notice is shown.
 *   HTTP errors   — 403/404/400 each get a distinct message (never collapsed).
 */

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { getDocumentPage } from "@/lib/api";

// ── Props ─────────────────────────────────────────────────────────────────────

export interface PdfViewerPanelProps {
  documentId: string;
  /** Display name extracted from the inline citation, e.g. "AS 1668.2" */
  standard: string;
  clauseId: string;
  /** 1-indexed PDF page number — always present. */
  page: number;
  /**
   * Normalised bbox from ParsedChunk: (x0, top, x1, bottom) in 0-1 space,
   * top-left origin.  Null when the header could not be located at index time
   * (table chunk or cross-reference disambiguation).
   */
  bbox: [number, number, number, number] | null;
  onDismiss: () => void;
}

// ── Helpers ───────────────────────────────────────────────────────────────────

function errorMessage(err: Error): { heading: string; detail: string } {
  const msg = err.message;
  if (msg.includes("(403)")) {
    return {
      heading: "Access denied",
      detail: "You do not have entitlement to view this document.",
    };
  }
  if (msg.includes("(404)")) {
    return {
      heading: "Document not available",
      detail: "This source PDF is not available on the server.",
    };
  }
  if (msg.includes("(400)")) {
    return {
      heading: "Page out of range",
      detail: "The cited page number falls outside this document.",
    };
  }
  return {
    heading: "Could not load page",
    detail: msg,
  };
}

// ── Component ─────────────────────────────────────────────────────────────────

export default function PdfViewerPanel({
  documentId,
  standard,
  clauseId,
  page,
  bbox,
  onDismiss,
}: PdfViewerPanelProps) {
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [pageCount, setPageCount] = useState(0);
  const [watermark, setWatermark] = useState(false);
  const [fetchError, setFetchError] = useState<Error | null>(null);

  // Rendered image dimensions — updated by ResizeObserver for overlay recalc.
  const [imgSize, setImgSize] = useState({ w: 0, h: 0 });

  const scrollRef = useRef<HTMLDivElement>(null);
  const imgRef = useRef<HTMLImageElement>(null);
  const resizeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // ── Fetch page PNG ──────────────────────────────────────────────────────────
  useEffect(() => {
    let cancelled = false;
    let createdUrl: string | null = null;

    setStatus("loading");
    setFetchError(null);
    setImgSize({ w: 0, h: 0 });

    getDocumentPage(documentId, page)
      .then(({ blob, pageCount: pc, watermark: wm }) => {
        if (cancelled) return;
        createdUrl = URL.createObjectURL(blob);
        setBlobUrl(createdUrl);
        setPageCount(pc);
        setWatermark(wm);
        setStatus("ready");
      })
      .catch((err: Error) => {
        if (cancelled) return;
        setFetchError(err);
        setStatus("error");
      });

    return () => {
      cancelled = true;
      // Revoke the blob URL created in this effect cycle so the browser
      // releases the in-memory PNG.  A new URL is created on the next fetch.
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [documentId, page]);

  // Revoke on unmount (for the URL created by the last completed fetch).
  useEffect(() => {
    return () => {
      if (blobUrl) URL.revokeObjectURL(blobUrl);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── ResizeObserver — track rendered image size for overlay positioning ──────
  useEffect(() => {
    const img = imgRef.current;
    if (!img || status !== "ready") return;

    const update = () => {
      if (resizeTimerRef.current) clearTimeout(resizeTimerRef.current);
      resizeTimerRef.current = setTimeout(() => {
        setImgSize({ w: img.offsetWidth, h: img.offsetHeight });
      }, 40); // ~2 frames debounce
    };

    const obs = new ResizeObserver(update);
    obs.observe(img);
    // Initial measure after the image has been laid out.
    update();
    return () => {
      obs.disconnect();
      if (resizeTimerRef.current) clearTimeout(resizeTimerRef.current);
    };
  }, [status, blobUrl]);

  // ── Scroll to anchor after overlay positions are known ──────────────────────
  useLayoutEffect(() => {
    if (!bbox || imgSize.h === 0 || !scrollRef.current) return;
    // Scroll so the header line is roughly 10% from the top of the panel.
    const targetScrollTop = (bbox[1] - 0.10) * imgSize.h;
    scrollRef.current.scrollTop = Math.max(0, targetScrollTop);
  }, [bbox, imgSize]);

  // ── Overlay geometry — computed from bbox × rendered img size ───────────────
  const overlayStyle =
    bbox && imgSize.w > 0 && imgSize.h > 0
      ? {
          left: Math.round(bbox[0] * imgSize.w),
          top: Math.round(bbox[1] * imgSize.h),
          width: Math.round((bbox[2] - bbox[0]) * imgSize.w),
          height: Math.max(2, Math.round((bbox[3] - bbox[1]) * imgSize.h)),
        }
      : null;

  // ── Render ──────────────────────────────────────────────────────────────────
  return (
    <div className="flex flex-col min-h-0 h-full">
      {/* Header */}
      <div className="flex items-start justify-between gap-3 px-4 py-3 border-b border-border shrink-0">
        <div className="min-w-0">
          <p className="text-xs text-muted font-mono truncate">{documentId}</p>
          <p className="font-semibold text-sm text-pine-950 truncate">
            {standard} Cl.&nbsp;{clauseId}
          </p>
          {pageCount > 0 && (
            <p className="text-xs text-muted">
              Page {page} of {pageCount}
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Close document viewer"
          className="text-muted hover:text-pine-950 text-lg leading-none shrink-0 mt-0.5"
        >
          ✕
        </button>
      </div>

      {/* Watermark notice -- corpus/binding-status axis (draft/unvalidated
          corpus), NOT the trust-tier axis. Maps to --color-corpus-status-validated
          (the closest available state -- see the token-adoption follow-on's
          Phase 0 report: this component only receives a boolean `watermark`,
          not the full status enum, so this is an approximation). NOT adopted:
          --color-corpus-status-validated (amber-600) measures 3.0:1 as text
          against --color-surface -- the same under-the-floor value
          --color-precedent had before its own amber-600 -> 700 fix. The
          existing amber-800 text here already clears 4.5:1; adopting the
          token as-is would regress it. Reported, not silently patched. */}
      {watermark && status === "ready" && (
        <div className="px-4 py-2 bg-amber-50 border-b border-amber-200 shrink-0">
          <p className="text-xs text-amber-800">
            Unverified corpus — this document has not been fully validated.
          </p>
        </div>
      )}

      {/* No-position notice -- citation-resolution axis (orthogonal to
          corpus trust), citation-no-position state. Renamed from
          "positional-gap" -- that name implied it was a trust tier, which
          it never was; see globals.css's axis-2 header note. */}
      {!bbox && status === "ready" && (
        <div className="px-4 py-2 bg-citation-no-position-subtle border-b border-citation-no-position shrink-0">
          <p className="text-xs text-citation-no-position-ink">
            Header position not available for this clause — showing the page only.
          </p>
        </div>
      )}

      {/* Body */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto overflow-x-hidden min-h-0">
        {status === "loading" && (
          <div className="flex items-center justify-center h-full py-20">
            <p className="text-muted text-sm">Loading page…</p>
          </div>
        )}

        {status === "error" && fetchError && (() => {
          const { heading, detail } = errorMessage(fetchError);
          return (
            <div className="px-6 py-12 flex flex-col gap-2">
              <p className="font-semibold text-sm text-pine-950">{heading}</p>
              <p className="text-sm text-muted">{detail}</p>
            </div>
          );
        })()}

        {status === "ready" && blobUrl && (
          /* Position-relative wrapper so the overlay can be absolute inside. */
          <div className="relative inline-block w-full">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              ref={imgRef}
              src={blobUrl}
              alt={`${standard} Cl. ${clauseId} — page ${page}`}
              className="block w-full h-auto"
              onLoad={() => {
                // Trigger an initial size capture after the browser lays the
                // image out for the first time (onLoad fires before paint).
                if (imgRef.current) {
                  setImgSize({
                    w: imgRef.current.offsetWidth,
                    h: imgRef.current.offsetHeight,
                  });
                }
              }}
            />

            {/* Header-line highlight marker */}
            {overlayStyle && (
              <div
                aria-hidden
                className="absolute pointer-events-none"
                style={{
                  left: overlayStyle.left,
                  top: overlayStyle.top,
                  width: overlayStyle.width,
                  height: overlayStyle.height,
                  backgroundColor: "rgba(253, 224, 71, 0.35)",  // yellow-300 ~35%
                  outline: "2px solid rgba(202, 138, 4, 0.85)", // amber-600
                  borderRadius: 2,
                }}
              />
            )}
          </div>
        )}
      </div>
    </div>
  );
}
