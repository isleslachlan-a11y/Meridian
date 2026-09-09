"use client";

import { useState } from "react";
import type { DrawingRecord, SourceItem } from "@/lib/types";
import SourcesPanel from "./SourcesPanel";
import PdfViewerPanel from "./PdfViewerPanel";
import type { PdfViewerPanelProps } from "./PdfViewerPanel";
import DrawingDetail from "../drawings/DrawingDetail";
import DrawingPicker from "./DrawingPicker";

type TabKey = "sources" | "clause" | "drawing";

export type ViewerState = Omit<PdfViewerPanelProps, "onDismiss">;

export interface RightPanelTabsProps {
  sources: SourceItem[] | null;
  sourcesLoading: boolean;
  viewerState: ViewerState | null;
  onDismissViewer: () => void;
  selectedDrawing: DrawingRecord | null;
  onSelectDrawing: (drawing: DrawingRecord | null) => void;
}

// Unified right-hand tab shell (Drawing Library Phase D) -- replaces the
// Phase 4/Phase 36 layout of SourcesPanel + PdfViewerPanel as separate
// always-visible siblings with one panel hosting three tabs: Sources
// (always available, same content SourcesPanel has always shown), Clause
// (the existing bbox PDF viewer, populated by citation clicks -- unchanged
// internals, see PdfViewerPanel.tsx), and Drawing (new -- populated via
// DrawingPicker's manual "attach a drawing" affordance, or reused from the
// standalone Drawing Library later).
//
// "A tab is shown only when it has content" (spec) -- Sources always
// qualifies (it has its own loading/empty states); Clause and Drawing only
// appear once populated. Both may be populated simultaneously without
// evicting each other -- opening a clause does not clear an open drawing
// and vice versa; only that tab's own dismiss (✕) clears it.
export default function RightPanelTabs({
  sources,
  sourcesLoading,
  viewerState,
  onDismissViewer,
  selectedDrawing,
  onSelectDrawing,
}: RightPanelTabsProps) {
  const [active, setActive] = useState<TabKey>("sources");

  // Auto-activate a tab the instant it's newly populated -- "opening a
  // clause citation populates + activates Clause; opening a drawing
  // populates + activates Drawing" (spec). Adjusted during render (React's
  // documented pattern for "state that depends on a prop change") rather
  // than in an effect, which would need an extra render pass and a
  // setState-in-effect lint violation for no benefit here.
  const [prevViewerState, setPrevViewerState] = useState(viewerState);
  if (viewerState !== prevViewerState) {
    setPrevViewerState(viewerState);
    if (viewerState) setActive("clause");
  }
  const [prevSelectedDrawing, setPrevSelectedDrawing] = useState(selectedDrawing);
  if (selectedDrawing !== prevSelectedDrawing) {
    setPrevSelectedDrawing(selectedDrawing);
    if (selectedDrawing) setActive("drawing");
  }

  const tabs: { key: TabKey; label: string; visible: boolean }[] = [
    { key: "sources", label: "Sources", visible: true },
    { key: "clause", label: "Clause", visible: viewerState !== null },
    { key: "drawing", label: "Drawing", visible: selectedDrawing !== null },
  ];
  const visibleTabs = tabs.filter((t) => t.visible);
  // If the currently-active tab was just dismissed (no longer visible),
  // fall back to Sources rather than rendering a blank pane.
  const effectiveActive = visibleTabs.some((t) => t.key === active) ? active : "sources";

  return (
    <aside className="w-full lg:w-[440px] lg:shrink-0 border-t lg:border-t-0 lg:border-l border-border bg-surface-recessed flex flex-col min-h-0">
      <div className="flex border-b border-border shrink-0" role="tablist">
        {visibleTabs.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={effectiveActive === t.key}
            onClick={() => setActive(t.key)}
            className={`px-4 py-2.5 text-sm font-medium border-b-2 -mb-px transition-colors ${
              effectiveActive === t.key
                ? "border-pine-900 text-pine-900"
                : "border-transparent text-muted hover:text-ink"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto min-h-0">
        {effectiveActive === "sources" && (
          <div className="p-4 flex flex-col gap-4">
            <SourcesPanel sources={sources} loading={sourcesLoading} />
            <div className="pt-3 border-t border-border">
              <DrawingPicker onSelect={onSelectDrawing} />
            </div>
          </div>
        )}

        {effectiveActive === "clause" && viewerState && (
          <PdfViewerPanel {...viewerState} onDismiss={onDismissViewer} />
        )}

        {effectiveActive === "drawing" && selectedDrawing && (
          <div className="p-4 flex flex-col gap-3">
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => onSelectDrawing(null)}
                aria-label="Close drawing"
                className="text-muted hover:text-pine-950 text-lg leading-none"
              >
                ✕
              </button>
            </div>
            <DrawingDetail drawing={selectedDrawing} />
          </div>
        )}
      </div>
    </aside>
  );
}
