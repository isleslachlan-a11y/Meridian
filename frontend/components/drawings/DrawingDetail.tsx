import type { DrawingRecord } from "@/lib/types";
import { AttributionLine, SupersededNotice, TrustBadge, VintageLine, tierLabel } from "./TrustBadge";

const DISCIPLINE_LABEL: Record<DrawingRecord["discipline"], string> = {
  hydraulic: "Hydraulic",
  mechanical: "Mechanical",
};

function Field({ label, value }: { label: string; value: string | null }) {
  if (!value) return null;
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs uppercase tracking-wide text-muted">{label}</dt>
      <dd className="text-sm text-ink">{value}</dd>
    </div>
  );
}

// Title-block detail view -- shared between the standalone Drawing Library
// (Phase C) and the workspace tab shell's Drawing tab (Phase D), per the
// prompt's "reusing the Phase C detail component" instruction. No headline
// asserts a person did the work (attribution restraint, same S4/S5-style
// discipline applied to citations) -- drawn_by/checked_by/approved_by are
// inspectable title-block fields, not a narrative.
export default function DrawingDetail({ drawing }: { drawing: DrawingRecord }) {
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <span className="font-mono text-xs text-muted block">{drawing.drawing_no}</span>
          <h2 className="font-display text-xl font-semibold text-ink leading-tight">
            {drawing.title}
          </h2>
        </div>
        <TrustBadge tier={drawing.tier} />
      </div>

      <VintageLine drawing={drawing} />
      <SupersededNotice drawing={drawing} />

      <dl className="grid grid-cols-2 gap-x-4 gap-y-3 border-t border-border pt-4">
        <Field label="Tier" value={tierLabel(drawing.tier)} />
        <Field label="Discipline" value={DISCIPLINE_LABEL[drawing.discipline]} />
        <Field label="Project" value={drawing.project} />
        <Field label="Revision" value={drawing.revision} />
        <Field label="Date" value={drawing.drawing_date} />
        <Field label="Drawn by" value={drawing.drawn_by} />
        <Field label="Checked by" value={drawing.checked_by} />
        <Field label="Approved by" value={drawing.approved_by} />
      </dl>

      <div className="border-t border-border pt-4">
        <AttributionLine drawing={drawing} />
      </div>

      {drawing.referenced_standards.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className="text-xs uppercase tracking-wide text-muted">Referenced standards</h3>
          <div className="flex flex-wrap gap-1.5">
            {drawing.referenced_standards.map((std) => (
              <span key={std} className="clause-ref">
                {std}
              </span>
            ))}
          </div>
        </div>
      )}

      {drawing.note && (
        <div className="flex flex-col gap-1">
          <h3 className="text-xs uppercase tracking-wide text-muted">Note</h3>
          {/* Precedent body text never uses the mono/clause-ref treatment
              reserved for normative clauses (Phase C spec) -- plain prose. */}
          <p className="text-sm text-ink whitespace-pre-wrap">{drawing.note}</p>
        </div>
      )}
    </div>
  );
}
