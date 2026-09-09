import type { SourceItem } from "@/lib/types";
import { normativityStatus, NORMATIVITY_LABEL } from "@/lib/normativity";

// "normative" is the trust-tier axis's normative state -- tokenised.
// "guidance"/"uncertain" were already plain neutral/muted, never amber or
// sky (confirmed during the theming prompt's recon) -- no new token needed,
// left on the existing border/muted utilities unchanged.
const BADGE_CLASSES: Record<string, string> = {
  normative: "bg-normative text-on-normative",
  guidance: "border border-border text-muted",
  uncertain: "border border-dashed border-muted text-muted",
};

// One inspectable clause in the sources panel (Prompt 29 Phase 2) -- document
// / part / clause, a normativity badge rendered strictly from backend flags
// (see lib/normativity.ts), and an expandable text snippet. The snippet and
// score are exactly what _record_context_nodes() captured server-side --
// never re-derived or paraphrased client-side.
export default function ClauseDetail({ source }: { source: SourceItem }) {
  const status = normativityStatus(source);
  const heading = source.clause_id
    ? `${source.document_id} ${source.clause_id}`
    : source.document_id || "Unknown source";

  return (
    <details className="border border-border rounded-lg bg-cream open:bg-bone">
      <summary className="cursor-pointer list-none px-3 py-2.5 flex items-center justify-between gap-3">
        <div className="flex flex-col gap-0.5 min-w-0">
          <span className="clause-ref truncate">{heading}</span>
          {(source.section_title || source.clause_title) && (
            <span className="text-xs text-muted truncate">
              {source.section_title}
              {source.section_title && source.clause_title ? " · " : ""}
              {source.clause_title}
            </span>
          )}
        </div>
        <span
          className={`text-xs rounded-full px-2.5 py-1 shrink-0 ${BADGE_CLASSES[status]}`}
          title={
            status === "uncertain"
              ? "Normativity could not be confirmed for this chunk -- never asserted without evidence."
              : undefined
          }
        >
          {NORMATIVITY_LABEL[status]}
        </span>
      </summary>
      <div className="px-3 pb-3 pt-1 flex flex-col gap-2">
        {source.is_table && (
          <span className="text-xs text-muted italic">Table reference</span>
        )}
        <p className="text-sm text-ink whitespace-pre-wrap font-mono">
          {source.text_snippet || "No text excerpt available for this chunk."}
        </p>
        <p className="text-xs text-muted">
          {source.page_number ? `Page ${source.page_number} · ` : ""}
          {source.score !== null ? `Relevance score ${source.score.toFixed(3)}` : "Score unavailable"}
        </p>
      </div>
    </details>
  );
}
