"use client";

/**
 * PdfViewerPanel — renders a single PDF page as a PNG (served by
 * GET /documents/page) with a header-line highlight marker overlaid at the
 * captured bbox position (Prompt 36 Phase 3), plus zoom controls and an
 * expanded (maximised) reading mode (PDF viewer resize/zoom/expand prompt).
 *
 * Layout contract with the parent: hosted inside ResizablePdfPane.tsx's
 * <aside> (Chat.tsx and RightPanelTabs.tsx) or CalcStepClauseViewer.tsx's
 * own fixed slide-over -- the parent owns width/border; everything below
 * the root (header, notices, scroll body, zoom toolbar, overlay
 * positioning, fetch/error handling, expand) lives here.
 *   - onDismiss() → parent clears this content (drops the Clause tab /
 *     closes the panel, depending on host).
 *
 * Two sub-states beyond normal loading:
 *   "no_position"  — bbox is null; page is still opened (page_number always
 *                    reliable), header marker is omitted, a notice is shown.
 *   HTTP errors   — 403/404/400 each get a distinct message (never collapsed).
 *
 * ## Zoom
 * `zoom` is a plain multiplier against the image's own natural pixel size
 * (`naturalWidth`/`naturalHeight` of the loaded PNG) -- 1.0 = the raster at
 * its native fixed render scale (see backend/app/routers/documents.py's
 * `_RENDER_SCALE`, 144 DPI). This is CSS-only, not a re-render from the
 * server at a different resolution: the backend always renders at one
 * fixed scale, so zoom past roughly 150-175% will visibly soften -- there
 * is no extra source detail beyond that, which is a real resolution
 * ceiling, not a bug here (see this feature's Phase 0 report / CLAUDE.md).
 *
 * `zoomMode` is "fit-width" (default, matches the old always-on
 * `w-full h-auto` behaviour) / "fit-page" / "custom". fit-width and
 * fit-page are DERIVED from live container/image measurements on every
 * render, never frozen into a stored number, so they correctly recompute
 * when the pane is resized (ResizablePdfPane.tsx) without any explicit
 * "on resize, recompute" handler -- and switching zoomMode never touches
 * pane width, satisfying "zoom and pane width are independent."
 *
 * Zoom resets to fit-width when `documentId` changes (a genuinely new
 * document) but survives a `page`/`bbox` change within the same document
 * (Phase 2's explicit requirement) -- plain React state already gives this
 * for free as long as the component instance isn't remounted; the one
 * explicit reset effect is keyed on [documentId] alone, never [page].
 *
 * ## Expand
 * Self-contained: `expanded` is local state, so the SAME component
 * instance (same scroll position, same zoom, same already-fetched image)
 * just renders inside a fixed-viewport overlay instead of inline --
 * nothing to hand off between normal and expanded. Escape closes it and
 * restores focus to whatever triggered it; a real focus trap (Tab/
 * Shift+Tab cycling within the overlay) runs while open -- this is the
 * first genuinely multi-control modal in this codebase (TermsGate.tsx's
 * dialog has exactly one focusable element and never needed one).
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

// ── Zoom constants ────────────────────────────────────────────────────────────

type ZoomMode = "fit-width" | "fit-page" | "custom";

// Discrete steps (Phase 2 spec), common PDF-viewer convention -- not a
// fixed increment, so stepping "in" from an odd fit-derived percentage
// (e.g. 83% from fit-width) lands on a sensible round step (90%), not
// 83% + 10% = 93%.
const ZOOM_STEPS = [0.5, 0.67, 0.75, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2] as const;
const MIN_ZOOM = ZOOM_STEPS[0];
const MAX_ZOOM = ZOOM_STEPS[ZOOM_STEPS.length - 1];
const ZOOM_EPSILON = 0.005;

function nextZoomStep(current: number, direction: 1 | -1): number {
  if (direction === 1) {
    const next = ZOOM_STEPS.find((s) => s > current + ZOOM_EPSILON);
    return next ?? MAX_ZOOM;
  }
  const prev = [...ZOOM_STEPS].reverse().find((s) => s < current - ZOOM_EPSILON);
  return prev ?? MIN_ZOOM;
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

// ── Icons (hand-rolled inline SVG, matching this codebase's convention --
//    no icon package dependency anywhere in this project) ─────────────────────

function ZoomOutIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M20 20l-4.35-4.35M8 10.5h5" strokeLinecap="round" />
    </svg>
  );
}

function ZoomInIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M20 20l-4.35-4.35M10.5 8v5M8 10.5h5" strokeLinecap="round" />
    </svg>
  );
}

function FitWidthIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <rect x="4" y="6" width="16" height="12" rx="1" />
      <path d="M2 12h2.5M19.5 12H22" strokeLinecap="round" />
      <path d="M6.5 9l-2 3 2 3M17.5 9l2 3-2 3" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function FitPageIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <rect x="7" y="4" width="10" height="16" rx="1" />
      <path d="M12 2v2.5M12 19.5V22" strokeLinecap="round" />
      <path d="M9 6.5l3-2 3 2M9 17.5l3 2 3-2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function ExpandIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <path d="M9 3H3v6M15 3h6v6M9 21H3v-6M15 21h6v-6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function CollapseIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <path d="M4 9h6V3M20 9h-6V3M4 15h6v6M20 15h-6v6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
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

  // Natural pixel size of the loaded PNG -- the zoom = 1.0 reference point.
  const [naturalSize, setNaturalSize] = useState({ w: 0, h: 0 });
  // Live size of the scrollable viewport the image renders into -- drives
  // fit-width/fit-page. Observed on the scroll container (a stable
  // element), not the <img> -- the image's own rendered size is now a
  // FUNCTION of zoom, not something to re-measure after each zoom change.
  const [containerSize, setContainerSize] = useState({ w: 0, h: 0 });

  const [zoomMode, setZoomMode] = useState<ZoomMode>("fit-width");
  const [customZoom, setCustomZoom] = useState(1);
  const [expanded, setExpanded] = useState(false);

  const scrollRef = useRef<HTMLDivElement>(null);
  const imgRef = useRef<HTMLImageElement>(null);
  const resizeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const overlayRootRef = useRef<HTMLDivElement>(null);
  const expandTriggerRef = useRef<HTMLElement | null>(null);
  // Guards the initial clause-header auto-scroll to firing once per
  // (documentId, page), never re-firing on a later zoom-driven size change.
  const scrolledAnchorKeyRef = useRef<string | null>(null);
  // Set right before a zoom change that should preserve a specific document
  // position under a specific viewport point (cursor for scroll-zoom,
  // viewport centre for button/keyboard zoom); consumed by the scroll-
  // restore layout effect below, once the new size has been applied.
  const pendingZoomAnchorRef = useRef<{ docX: number; docY: number; viewX: number; viewY: number } | null>(null);

  // ── Fetch page PNG ──────────────────────────────────────────────────────────
  useEffect(() => {
    let cancelled = false;
    let createdUrl: string | null = null;

    setStatus("loading");
    setFetchError(null);
    setNaturalSize({ w: 0, h: 0 });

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

  // Zoom resets to fit-width only on a genuinely new document -- see this
  // component's own module docstring ("## Zoom") for why documentId only,
  // never page. Adjusted during render, not in an effect -- same
  // prop-triggered-reset pattern RightPanelTabs.tsx already uses for its
  // own tab auto-activation (React's own documented alternative to an
  // effect for "state that depends on a prop change").
  const [prevDocumentId, setPrevDocumentId] = useState(documentId);
  if (documentId !== prevDocumentId) {
    setPrevDocumentId(documentId);
    setZoomMode("fit-width");
    setCustomZoom(1);
  }

  // ── Container size (for fit-width/fit-page) ─────────────────────────────────
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;

    const update = () => {
      if (resizeTimerRef.current) clearTimeout(resizeTimerRef.current);
      // Same ~2-frame debounce the previous img-size observer used here --
      // avoids recomputing on every intermediate frame while
      // ResizablePdfPane's drag-resize is in progress (Phase 1's "no
      // reflow on every frame" requirement applies to fit-width/fit-page
      // recompute too, since both derive from this measurement).
      resizeTimerRef.current = setTimeout(() => {
        setContainerSize({ w: el.clientWidth, h: el.clientHeight });
      }, 40);
    };

    const obs = new ResizeObserver(update);
    obs.observe(el);
    update();
    return () => {
      obs.disconnect();
      if (resizeTimerRef.current) clearTimeout(resizeTimerRef.current);
    };
  }, [expanded]); // re-measure immediately on expand/collapse (new container box)

  // ── Effective zoom -- derived every render, never frozen ────────────────────
  const effectiveZoom =
    naturalSize.w === 0 || containerSize.w === 0
      ? 1
      : zoomMode === "fit-width"
        ? containerSize.w / naturalSize.w
        : zoomMode === "fit-page"
          ? Math.min(containerSize.w / naturalSize.w, containerSize.h / naturalSize.h)
          : customZoom;

  const renderedSize = {
    w: naturalSize.w * effectiveZoom,
    h: naturalSize.h * effectiveZoom,
  };

  // ── Scroll to clause anchor once per page load ──────────────────────────────
  useLayoutEffect(() => {
    if (!bbox || renderedSize.h === 0 || !scrollRef.current) return;
    const key = `${documentId}:${page}`;
    if (scrolledAnchorKeyRef.current === key) return; // already anchored this page
    scrolledAnchorKeyRef.current = key;
    // Scroll so the header line is roughly 10% from the top of the panel.
    const targetScrollTop = (bbox[1] - 0.1) * renderedSize.h;
    scrollRef.current.scrollTop = Math.max(0, targetScrollTop);
  }, [bbox, renderedSize.h, documentId, page]);

  // ── Restore the zoom anchor's document position after a zoom change ─────────
  useLayoutEffect(() => {
    const pending = pendingZoomAnchorRef.current;
    if (!pending || !scrollRef.current) return;
    pendingZoomAnchorRef.current = null;
    const { docX, docY, viewX, viewY } = pending;
    scrollRef.current.scrollLeft = docX * effectiveZoom - viewX;
    scrollRef.current.scrollTop = docY * effectiveZoom - viewY;
  }, [effectiveZoom]);

  // ── Zoom actions ──────────────────────────────────────────────────────────
  // anchor: the viewport point (client coords) whose underlying document
  // position must stay put -- omitted means "viewport centre" (Phase 2:
  // button/keyboard zoom anchors on viewport centre; scroll-zoom anchors on
  // the cursor, which passes its own clientX/Y here).
  function applyZoom(newZoom: number, anchor?: { clientX: number; clientY: number }) {
    const container = scrollRef.current;
    const clamped = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, newZoom));
    if (!container || naturalSize.w === 0) {
      setZoomMode("custom");
      setCustomZoom(clamped);
      return;
    }
    const rect = container.getBoundingClientRect();
    const viewX = anchor ? anchor.clientX - rect.left : container.clientWidth / 2;
    const viewY = anchor ? anchor.clientY - rect.top : container.clientHeight / 2;
    const docX = (container.scrollLeft + viewX) / effectiveZoom;
    const docY = (container.scrollTop + viewY) / effectiveZoom;
    pendingZoomAnchorRef.current = { docX, docY, viewX, viewY };
    setZoomMode("custom");
    setCustomZoom(clamped);
  }

  function stepZoom(direction: 1 | -1, anchor?: { clientX: number; clientY: number }) {
    applyZoom(nextZoomStep(effectiveZoom, direction), anchor);
  }

  function resetZoom() {
    setZoomMode("fit-width");
  }

  // Ctrl/Cmd + scroll to zoom -- a native (non-React-synthetic) listener,
  // registered with { passive: false }, so preventDefault() reliably blocks
  // the browser's own page-zoom gesture. Normal scroll (no modifier) is
  // left completely alone, never intercepted.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    function onWheel(e: WheelEvent) {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      stepZoom(e.deltaY < 0 ? 1 : -1, { clientX: e.clientX, clientY: e.clientY });
    }
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
    // Re-subscribes on every zoom/size change so the closure's
    // effectiveZoom/applyZoom stay current -- cheap for a wheel listener,
    // and avoids a separate ref-mirroring mechanism for one handler.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [effectiveZoom, naturalSize.w, containerSize.w, containerSize.h]);

  // Keyboard shortcuts -- scoped to the viewer having focus (attached to
  // this component's own root, so React's bubbling only reaches it from a
  // focused descendant within the viewer itself; never a global/window
  // listener, so it can never hijack the browser's own zoom shortcuts
  // elsewhere on the page).
  function onViewerKeyDown(e: React.KeyboardEvent) {
    if (e.key === "+" || e.key === "=") {
      e.preventDefault();
      stepZoom(1);
    } else if (e.key === "-" || e.key === "_") {
      e.preventDefault();
      stepZoom(-1);
    } else if (e.key === "0") {
      e.preventDefault();
      resetZoom();
    }
  }

  // ── Expand: focus trap + Escape + focus restore ─────────────────────────────
  useEffect(() => {
    if (!expanded) return;
    expandTriggerRef.current = document.activeElement as HTMLElement | null;

    function getFocusable(): HTMLElement[] {
      const root = overlayRootRef.current;
      if (!root) return [];
      return Array.from(
        root.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), textarea, input, select, [tabindex]:not([tabindex="-1"])',
        ),
      );
    }

    // Focus something inside the overlay the instant it opens -- a modal
    // must never leave focus behind on a now-hidden trigger.
    getFocusable()[0]?.focus();

    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.stopPropagation();
        setExpanded(false);
        return;
      }
      if (e.key !== "Tab") return;
      const items = getFocusable();
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }

    // Capture phase so Escape/Tab are trapped even if a descendant also
    // listens and would otherwise stop propagation before this runs.
    document.addEventListener("keydown", onKeyDown, true);
    return () => {
      document.removeEventListener("keydown", onKeyDown, true);
      // Restore focus to whatever triggered expand -- only if it's still
      // attached to the document (it always is here: the expand button
      // itself, never removed while the overlay is open).
      expandTriggerRef.current?.focus?.();
    };
  }, [expanded]);

  const zoomPercent = Math.round(effectiveZoom * 100);
  const zoomInDisabled = effectiveZoom >= MAX_ZOOM - ZOOM_EPSILON;
  const zoomOutDisabled = effectiveZoom <= MIN_ZOOM + ZOOM_EPSILON;

  const toolbarButtonClass = (active: boolean) =>
    `flex items-center justify-center w-7 h-7 rounded-md transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 ${
      active ? "bg-normative text-on-normative" : "text-muted hover:bg-surface hover:text-pine-950"
    }`;

  // ── Shared content (identical inline and expanded) ──────────────────────────
  const content = (
    <>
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

      {/* Zoom / expand toolbar */}
      <div className="flex items-center gap-1 px-3 py-1.5 border-b border-border shrink-0">
        <button
          type="button"
          onClick={() => stepZoom(-1)}
          disabled={zoomOutDisabled}
          aria-label="Zoom out"
          title="Zoom out"
          className={`${toolbarButtonClass(false)} disabled:opacity-40 disabled:pointer-events-none`}
        >
          <ZoomOutIcon />
        </button>
        <span className="font-mono text-xs text-muted w-10 text-center tabular-nums" aria-live="off">
          {zoomPercent}%
        </span>
        <button
          type="button"
          onClick={() => stepZoom(1)}
          disabled={zoomInDisabled}
          aria-label="Zoom in"
          title="Zoom in"
          className={`${toolbarButtonClass(false)} disabled:opacity-40 disabled:pointer-events-none`}
        >
          <ZoomInIcon />
        </button>

        <span className="w-px h-5 bg-border mx-1" aria-hidden="true" />

        <button
          type="button"
          onClick={() => setZoomMode("fit-width")}
          aria-pressed={zoomMode === "fit-width"}
          aria-label="Fit width"
          title="Fit width"
          className={toolbarButtonClass(zoomMode === "fit-width")}
        >
          <FitWidthIcon />
        </button>
        <button
          type="button"
          onClick={() => setZoomMode("fit-page")}
          aria-pressed={zoomMode === "fit-page"}
          aria-label="Fit page"
          title="Fit page"
          className={toolbarButtonClass(zoomMode === "fit-page")}
        >
          <FitPageIcon />
        </button>

        <span className="flex-1" />

        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          aria-pressed={expanded}
          aria-label={expanded ? "Exit expanded view" : "Expand for close reading"}
          title={expanded ? "Exit expanded view (Esc)" : "Expand"}
          className={toolbarButtonClass(false)}
        >
          {expanded ? <CollapseIcon /> : <ExpandIcon />}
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
      <div
        ref={scrollRef}
        tabIndex={0}
        className="flex-1 overflow-auto min-h-0 focus:outline-none"
      >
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
          /* Position-relative wrapper so the overlay can be absolute inside.
             Explicit pixel width/height (not w-full h-auto) once naturalSize
             is known -- zoom is now a real, independent size, not always
             "stretch to container width." */
          <div className="relative inline-block">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              ref={imgRef}
              src={blobUrl}
              alt={`${standard} Cl. ${clauseId} — page ${page}`}
              className="block select-none"
              style={
                naturalSize.w > 0
                  ? { width: renderedSize.w, height: renderedSize.h }
                  : { width: "100%", height: "auto" }
              }
              onLoad={() => {
                if (imgRef.current) {
                  setNaturalSize({
                    w: imgRef.current.naturalWidth,
                    h: imgRef.current.naturalHeight,
                  });
                }
              }}
            />

            {/* Header-line highlight marker */}
            {bbox && naturalSize.w > 0 && (
              <div
                aria-hidden
                className="absolute pointer-events-none"
                style={{
                  left: Math.round(bbox[0] * renderedSize.w),
                  top: Math.round(bbox[1] * renderedSize.h),
                  width: Math.round((bbox[2] - bbox[0]) * renderedSize.w),
                  height: Math.max(2, Math.round((bbox[3] - bbox[1]) * renderedSize.h)),
                  backgroundColor: "rgba(253, 224, 71, 0.35)",  // yellow-300 ~35%
                  outline: "2px solid rgba(202, 138, 4, 0.85)", // amber-600
                  borderRadius: 2,
                }}
              />
            )}
          </div>
        )}
      </div>
    </>
  );

  if (expanded) {
    return (
      <div
        ref={overlayRootRef}
        role="dialog"
        aria-modal="true"
        aria-label={`${standard} clause ${clauseId}, expanded view`}
        onKeyDown={onViewerKeyDown}
        className="fixed inset-0 z-50 bg-surface flex flex-col"
      >
        {content}
      </div>
    );
  }

  return (
    <div onKeyDown={onViewerKeyDown} className="flex flex-col min-h-0 h-full">
      {content}
    </div>
  );
}
