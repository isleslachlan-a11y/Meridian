import type { SourceItem } from "@/lib/types";
import ClauseDetail from "./ClauseDetail";

// The clause-level "sources" analog for the focused answer (Prompt 29 Phase
// 2). Renders verbatim from the SSE "sources" event payload; never
// fabricates or re-orders beyond what the server already sorted.
//
// Content-only (no outer width/border/padding of its own) since the
// Drawing Library tab shell (RightPanelTabs.tsx) owns that chrome and hosts
// this as one of its tabs.
export default function SourcesPanel({
  sources,
  loading,
}: {
  sources: SourceItem[] | null;
  loading: boolean;
}) {
  return (
    <div className="flex flex-col gap-3">
      <h2 className="text-xs uppercase tracking-wide text-muted font-medium">
        Sources{sources && sources.length > 0 ? ` (${sources.length})` : ""}
      </h2>

      {loading && <p className="text-sm text-muted">Retrieving…</p>}

      {!loading && sources === null && (
        <p className="text-sm text-muted">Ask a question to see the clauses behind the answer.</p>
      )}

      {!loading && sources !== null && sources.length === 0 && (
        <p className="text-sm text-muted">
          No standards content was retrieved for this answer -- treat it as general guidance only.
        </p>
      )}

      {!loading && sources && sources.length > 0 && (
        <div className="flex flex-col gap-2">
          {sources.map((s, i) => (
            <ClauseDetail key={s.chunk_id ?? i} source={s} />
          ))}
        </div>
      )}
    </div>
  );
}
