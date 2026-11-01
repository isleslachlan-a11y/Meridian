import type { SourceType } from "./types";

// Document intake source-type tagging -- UI-facing schema for the upload
// form's source-type selector. Mirrors the KEYS of backend/app/
// document_intake_store.py's SOURCE_TYPE_TIER_MAP (the single backend
// mapping -- this file never computes a tier itself, only labels/copy/which
// fields to show). If the two ever drift, the backend's CHECK constraint
// (0014_document_submissions_source_type.sql) and resolve_tier() are the
// real authority; this is presentation only.
//
// client_guideline is listed, not hidden -- a user should see the full
// closed set and understand it's a real category that's simply not usable
// yet, not silently missing from the world. `supported: false` disables its
// option and the form shows why.
export interface SourceTypeOption {
  value: SourceType;
  label: string;
  description: string;
  requiresProject: boolean;
  requiresDeclaredStandard: boolean;
  supported: boolean;
}

export const SOURCE_TYPE_OPTIONS: SourceTypeOption[] = [
  {
    value: "licensed_standard",
    label: "Licensed standard",
    description: "A purchased or licensed standard, reviewed and indexed into the corpus manually.",
    requiresProject: false,
    requiresDeclaredStandard: true,
    supported: true,
  },
  {
    value: "client_guideline",
    label: "Client guideline",
    description: "A client-issued design requirement document — not yet supported.",
    requiresProject: false,
    requiresDeclaredStandard: false,
    supported: false,
  },
  {
    value: "design_guide",
    label: "Design guide",
    description: "A firm-authored general design guidance document.",
    requiresProject: false,
    requiresDeclaredStandard: false,
    supported: true,
  },
  {
    value: "standard_detail",
    label: "Standard detail",
    description: "A firm-authored standard construction or installation detail.",
    requiresProject: false,
    requiresDeclaredStandard: false,
    supported: true,
  },
  {
    value: "project_report",
    label: "Project report",
    description: "A report produced for a specific project.",
    requiresProject: true,
    requiresDeclaredStandard: false,
    supported: true,
  },
  {
    value: "rfi_response",
    label: "RFI response",
    description: "A response to a request for information on a specific project.",
    requiresProject: true,
    requiresDeclaredStandard: false,
    supported: true,
  },
  {
    value: "correspondence",
    label: "Correspondence",
    description: "Project correspondence that records a firm decision.",
    requiresProject: true,
    requiresDeclaredStandard: false,
    supported: true,
  },
];

export function getSourceTypeOption(value: SourceType): SourceTypeOption {
  const option = SOURCE_TYPE_OPTIONS.find((o) => o.value === value);
  if (!option) {
    throw new Error(`getSourceTypeOption: unrecognised source_type ${JSON.stringify(value)}`);
  }
  return option;
}
