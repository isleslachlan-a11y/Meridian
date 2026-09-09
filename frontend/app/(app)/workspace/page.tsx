"use client";

// Empty/first-run state (Prompt 29 Phase 1 acceptance criteria) -- a clean
// prompt to create or pick a project, plus a few example engineering
// questions previewing what the conversation surface (Phase 2) will do.
const EXAMPLE_QUESTIONS = [
  "What ventilation rate does AS 1668.2 require for an open plan office?",
  "Is a TMV required on all hot water outlets under NCC?",
  "Size a copper pipe for 12 private WCs and 12 basins",
  "What is the simple-method carpark ventilation rate for 30 spaces?",
];

export default function WorkspaceIndexPage() {
  return (
    <div className="mx-auto max-w-xl px-6 py-20 text-center flex flex-col items-center gap-6">
      <h1 className="font-display font-semibold text-3xl text-pine-950">§ Workspace</h1>
      <p className="text-muted">
        Pick a project from the left, or create a new one, to start asking standards and
        calculation questions in a project-scoped conversation.
      </p>
      <div className="w-full text-left">
        <p className="text-xs uppercase tracking-wide text-pine-700 font-medium mb-3">
          Example questions
        </p>
        <ul className="flex flex-col gap-2">
          {EXAMPLE_QUESTIONS.map((q) => (
            <li
              key={q}
              className="text-sm border border-border rounded-lg px-4 py-3 bg-bone text-ink"
            >
              {q}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
