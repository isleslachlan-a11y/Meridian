// Deterministic, template-based follow-up suggestions (Prompt 29 Phase 2).
// Never invents standards content -- these are generic conversational
// nudges built from data already on the wire (detected_standards,
// is_calculation_request, the project's own jurisdiction), not claims about
// what the standard actually says.
export function buildFollowUps(
  detectedStandards: string[],
  jurisdiction: string,
  isCalculationRequest: boolean,
): string[] {
  const ups: string[] = [];
  if (detectedStandards.length > 0) {
    ups.push(`Are there any exceptions or special cases under ${detectedStandards[0]}?`);
  }
  if (jurisdiction) {
    ups.push(`Does this differ for a project in ${jurisdiction}?`);
  }
  if (!isCalculationRequest) {
    ups.push("Can you show the calculation behind this?");
  } else {
    ups.push("What are the assumptions behind this calculation?");
  }
  return ups.slice(0, 3);
}
