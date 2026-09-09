import type { DrawingRecord } from "@/lib/types";
import { AttributionLine, SupersededNotice, TrustBadge, VintageLine } from "./TrustBadge";

const DISCIPLINE_LABEL: Record<DrawingRecord["discipline"], string> = {
  hydraulic: "Hydraulic",
  mechanical: "Mechanical",
};

// Grid card for the standalone Drawing Library (Phase C) -- also reused by
// the workspace tab shell (Phase D). Border style itself carries the trust
// signal (solid = standard_detail, dashed = project_precedent) in addition
// to the TrustBadge, per the Phase C spec.
export default function DrawingCard({
  drawing,
  onSelect,
  selected = false,
}: {
  drawing: DrawingRecord;
  onSelect: (drawing: DrawingRecord) => void;
  selected?: boolean;
}) {
  const isStandard = drawing.tier === "standard_detail";
  return (
    <button
      type="button"
      onClick={() => onSelect(drawing)}
      className={`text-left flex flex-col gap-2 rounded-lg p-4 bg-cream transition-colors ${
        isStandard ? "border border-border" : "border border-dashed border-precedent"
      } ${selected ? "ring-2 ring-pine-700" : "hover:border-pine-700"}`}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="font-mono text-xs text-muted">{drawing.drawing_no}</span>
        <TrustBadge tier={drawing.tier} />
      </div>

      <h3 className="font-medium text-ink leading-snug">{drawing.title}</h3>

      {drawing.project && <p className="text-xs text-muted truncate">{drawing.project}</p>}

      <VintageLine drawing={drawing} />

      <SupersededNotice drawing={drawing} />

      {drawing.referenced_standards.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {drawing.referenced_standards.map((std) => (
            <span key={std} className="clause-ref">
              {std}
            </span>
          ))}
        </div>
      )}

      <div className="mt-1 flex items-center justify-between gap-2">
        <AttributionLine drawing={drawing} />
        <span className="text-xs text-muted shrink-0">{DISCIPLINE_LABEL[drawing.discipline]}</span>
      </div>
    </button>
  );
}
