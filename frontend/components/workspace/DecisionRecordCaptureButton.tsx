"use client";

import { useState } from "react";
import DecisionRecordCaptureForm from "./DecisionRecordCaptureForm";
import StatusChip from "@/components/StatusChip";
import type { DecisionRecordDetail, ProjectRecord, SourceItem } from "@/lib/types";

// "Save as decision" -- the decision_records feature's own capture button,
// deliberately separate from DecisionCaptureButton.tsx (the older, unrelated
// project-scoped decision-capture feature that already lives beside this one
// in the same message row). Mirrors that component's three-state shape
// (collapsed button / expanded form / saved confirmation) for visual
// consistency, but is its own component calling a different backend feature
// entirely -- see lib/types.ts's DecisionRecord* header comment.
export default function DecisionRecordCaptureButton({
  project,
  userQuestion,
  answerText,
  sources,
  queryId,
  onSaved,
}: {
  project: ProjectRecord;
  userQuestion: string;
  answerText: string;
  sources: SourceItem[];
  queryId: string;
  // Fires in addition to this component's own internal "saved" confirmation
  // state -- for a parent list (DecisionRecordsList) that needs to refetch.
  onSaved?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [saved, setSaved] = useState<DecisionRecordDetail | null>(null);

  if (saved) {
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-muted">
        Saved as decision: &ldquo;{saved.question.length > 60 ? `${saved.question.slice(0, 60)}…` : saved.question}&rdquo;
        <StatusChip status={saved.status} />
      </span>
    );
  }

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="text-xs underline text-pine-800 hover:text-pine-700"
      >
        Save as decision
      </button>
    );
  }

  return (
    <DecisionRecordCaptureForm
      project={project}
      userQuestion={userQuestion}
      answerText={answerText}
      sources={sources}
      queryId={queryId}
      onCancel={() => setOpen(false)}
      onSaved={(record) => {
        setSaved(record);
        setOpen(false);
        onSaved?.();
      }}
    />
  );
}
