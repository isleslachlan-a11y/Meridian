import type { SourceItem } from "./types";

export type NormativityStatus = "normative" | "guidance" | "uncertain";

// Single source of truth for the normativity badge logic (Prompt 29 Phase 0
// spec). Absence of is_normative (generic-pipeline chunks never set it --
// see rag/parsers/base.py) is treated identically to an explicit
// normative_uncertain=true: never assert normative or guidance status
// without evidence (hard constraint #3).
export function normativityStatus(source: SourceItem): NormativityStatus {
  if (source.normative_uncertain === true) return "uncertain";
  if (source.is_normative === null || source.is_normative === undefined) return "uncertain";
  return source.is_normative ? "normative" : "guidance";
}

export const NORMATIVITY_LABEL: Record<NormativityStatus, string> = {
  normative: "Normative",
  guidance: "Guidance",
  uncertain: "Normativity unconfirmed",
};
