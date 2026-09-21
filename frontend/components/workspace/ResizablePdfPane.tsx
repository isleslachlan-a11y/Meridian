"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Shared resizable pane host for the PDF/sources split view. Previously
 * Chat.tsx and RightPanelTabs.tsx each hardcoded their own identical
 * `w-full lg:w-[440px] lg:shrink-0 border-t lg:border-t-0 lg:border-l
 * border-border bg-surface-recessed flex flex-col min-h-0` <aside> -- one
 * drag/keyboard/persistence implementation here now backs both, so a
 * citation-click resize in the Standards Specialist and one in Workspace
 * behave identically and don't drift apart the way the two <aside> copies
 * already had a chance to.
 *
 * Only interactive at lg: and up -- below that breakpoint the pane stacks
 * below the answer column (no side-by-side boundary to drag), matching the
 * existing `w-full lg:w-[...]` responsive contract this replaces.
 */

const STORAGE_KEY = "meridian.pdfPane.width";
const DEFAULT_WIDTH_PX = 440;
const MIN_WIDTH_PX = 320;
const MAX_WIDTH_PX = 720;
// Whatever width the pane grows to, the sibling (answer) column must keep
// at least this much room -- "neither region can be dragged to
// uselessness" (Phase 1 spec) applies to both sides, not just this one.
// Matters in practice: at a 1024px (lg:) viewport with the rail expanded,
// MAX_WIDTH_PX alone would leave under 100px for the chat column.
const MIN_SIBLING_WIDTH_PX = 360;
const KEYBOARD_STEP_PX = 24;

function clampWidth(candidate: number, containerWidthPx: number | null): number {
  let max = MAX_WIDTH_PX;
  if (containerWidthPx !== null) {
    max = Math.min(max, containerWidthPx - MIN_SIBLING_WIDTH_PX);
  }
  // A container narrower than both floors combined only occurs below lg:,
  // where the handle isn't rendered/interactive anyway -- prefer the
  // pane's own minimum rather than producing a negative/degenerate max.
  max = Math.max(max, MIN_WIDTH_PX);
  return Math.min(max, Math.max(MIN_WIDTH_PX, candidate));
}

export default function ResizablePdfPane({ children }: { children: React.ReactNode }) {
  const asideRef = useRef<HTMLElement>(null);
  const dragStateRef = useRef<{ startClientX: number; startWidth: number } | null>(null);
  const [width, setWidth] = useState(DEFAULT_WIDTH_PX);
  const [dragging, setDragging] = useState(false);

  // Hydrate from localStorage post-mount only -- same pattern as
  // AppRail.tsx's rail-pinned state: the server render never knows the
  // stored value, so reading it in an effect (not a lazy initializer)
  // avoids an SSR/client hydration mismatch.
  useEffect(() => {
    try {
      const stored = localStorage.getItem(STORAGE_KEY);
      if (stored !== null) {
        const parsed = Number(stored);
        if (Number.isFinite(parsed)) setWidth(clampWidth(parsed, null));
      }
    } catch {
      // localStorage unavailable (private browsing, blocked cookies/storage)
      // -- the session-scoped React state default still works fine.
    }
  }, []);

  const persist = useCallback((w: number) => {
    try {
      localStorage.setItem(STORAGE_KEY, String(Math.round(w)));
    } catch {
      // Best-effort only -- a failed write just means the width doesn't
      // survive a reload, never a broken viewer.
    }
  }, []);

  const measureContainerWidth = useCallback((): number | null => {
    const parent = asideRef.current?.parentElement;
    return parent ? parent.getBoundingClientRect().width : null;
  }, []);

  const onPointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      // Left-button / primary touch only.
      if (e.button !== 0 && e.pointerType === "mouse") return;
      dragStateRef.current = { startClientX: e.clientX, startWidth: width };
      setDragging(true);
      e.currentTarget.setPointerCapture(e.pointerId);
    },
    [width],
  );

  const onPointerMove = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      const drag = dragStateRef.current;
      if (!drag) return;
      // The pane sits to the right of the answer column with the handle on
      // its left edge, so dragging left (pointer moves to smaller clientX)
      // grows the pane; dragging right shrinks it.
      const delta = drag.startClientX - e.clientX;
      setWidth(clampWidth(drag.startWidth + delta, measureContainerWidth()));
    },
    [measureContainerWidth],
  );

  const endDrag = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (!dragStateRef.current) return;
      dragStateRef.current = null;
      setDragging(false);
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
      // Persist the settled value directly off state rather than re-reading
      // a stale closure -- setWidth's functional form guarantees the latest.
      setWidth((w) => {
        persist(w);
        return w;
      });
    },
    [persist],
  );

  const onKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      let next: number | null = null;
      if (e.key === "ArrowLeft") next = width + KEYBOARD_STEP_PX; // grow
      else if (e.key === "ArrowRight") next = width - KEYBOARD_STEP_PX; // shrink
      else if (e.key === "Home") next = MIN_WIDTH_PX;
      else if (e.key === "End") next = MAX_WIDTH_PX;
      if (next === null) return;
      e.preventDefault();
      const clamped = clampWidth(next, measureContainerWidth());
      setWidth(clamped);
      persist(clamped);
    },
    [width, measureContainerWidth, persist],
  );

  return (
    <>
      {/* Drag handle -- sits at the pane's boundary with the answer region.
          hidden below lg: (stacked layout has no horizontal boundary).
          w-2 (8px) grab target per spec; the visible 1px rule inside it is
          purely decorative (aria-hidden), the whole 8px strip is the
          hit/focus target. touch-none stops the browser's own touch-scroll
          gesture from fighting drag on touchscreens. */}
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize document viewer"
        aria-valuenow={Math.round(width)}
        aria-valuemin={MIN_WIDTH_PX}
        aria-valuemax={MAX_WIDTH_PX}
        aria-valuetext={`${Math.round(width)} pixels`}
        tabIndex={0}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onKeyDown={onKeyDown}
        className={`group hidden lg:flex w-2 shrink-0 cursor-col-resize touch-none select-none items-center justify-center border-l border-border transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 ${
          dragging ? "bg-normative/15" : "hover:bg-normative/10"
        }`}
      >
        {/* Grip affordance -- only visible on hover/focus/drag, on top of
            the always-present border-l line, so the boundary itself
            (border-l) is never absent, only the "you can grab this"
            reveal is conditional. */}
        <span
          aria-hidden="true"
          className={`w-1 h-8 rounded-full bg-normative transition-opacity ${
            dragging ? "opacity-100" : "opacity-0 group-hover:opacity-100 group-focus:opacity-100"
          }`}
        />
      </div>

      <aside
        ref={asideRef as React.RefObject<HTMLElement>}
        style={{ ["--pdf-pane-width" as string]: `${width}px` }}
        // lg:h-screen -- independent of whatever the row/page around this
        // pane does for its own height (deliberately NOT touched here --
        // see CLAUDE.md's height-chain contract for why that's scoped to a
        // separate prompt). A viewport-relative height, like AppRail's own
        // h-screen, doesn't need cooperation from any ancestor: it's what
        // makes PdfViewerPanel's "fit page" preset well-defined (fitting
        // against a real, measurable, stable bound) rather than circular
        // (a container whose height is derived FROM the image it's trying
        // to fit). See Chat.tsx's `lg:self-start` on its own chat column
        // for the other half of this -- keeping this pane's own height
        // independent, not stretching its sibling to match.
        className="w-full lg:w-[var(--pdf-pane-width)] lg:h-screen lg:shrink-0 border-t lg:border-t-0 border-border bg-surface-recessed flex flex-col min-h-0"
      >
        {children}
      </aside>
    </>
  );
}
