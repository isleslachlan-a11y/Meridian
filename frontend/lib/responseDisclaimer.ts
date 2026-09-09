// Answer surface chrome (Phase 2): single source of truth for the generic
// verification obligation text -- previously hardcoded identically in both
// Chat.tsx and WorkspaceConversation.tsx (confirmed via Phase 0 recon: byte-
// identical strings in both files, a real duplication this prompt's own
// "stop repeating" instruction is a natural place to fix, not scope creep).
//
// This is Signal B ONLY (see VerificationNoticeIcon.tsx) -- a generic T&C-
// style notice, unconditional, structurally unrelated to corpus trust
// (Signal A). It has never referenced corpus_watermark/binding_mode and
// still doesn't; Phase 0 confirmed the two were already independent before
// this change, this file just removes the duplication.
//
// Also mirrored (independently, not imported -- different runtime) in
// streamlit_app/pages/01_Standards_Specialist.py's own RESPONSE_DISCLAIMER,
// the legacy non-system-of-record Streamlit surface -- deliberately left
// untouched by this prompt, see CLAUDE.md's Answer Surface Chrome section.
export const RESPONSE_DISCLAIMER =
  "Preliminary reference only. All clause numbers, table references and calculated " +
  "values must be verified against the current adopted edition of the relevant standard " +
  "before use in design documentation. This output does not constitute professional " +
  "engineering advice.";
