"use client";

import PdfViewerPanel from "@/components/workspace/PdfViewerPanel";

// The "live link into the existing bbox clause viewer" (Calculation Chain
// Phase 4). Composes the EXISTING PdfViewerPanel.tsx verbatim -- no new
// viewer. That component owns no outer width/border of its own (see its
// own docstring: the parent supplies sizing) -- this is the sizing parent,
// a fixed-position overlay + backdrop, same interaction pattern as
// AppRail.tsx's mobile drawer elsewhere in this app (previously
// QueryHistoryPanel.tsx's mobile overlay, before the app shell
// consolidation folded that pattern into the single sidebar's own drawer).
//
// This is the SAME composition Phase 5's review-render clause click-through
// will use -- built once here, not duplicated there.
export default function CalcStepClauseViewer({
  documentId,
  clauseId,
  page,
  bbox,
  onClose,
}: {
  documentId: string;
  clauseId: string;
  page: number;
  bbox: [number, number, number, number] | null;
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 z-40 flex items-stretch justify-end">
      <div className="absolute inset-0 bg-scrim" onClick={onClose} aria-hidden="true" />
      <div className="relative w-full max-w-2xl h-full bg-cream shadow-xl overflow-y-auto">
        <PdfViewerPanel
          documentId={documentId}
          standard={documentId}
          clauseId={clauseId}
          page={page}
          bbox={bbox}
          onDismiss={onClose}
        />
      </div>
    </div>
  );
}
