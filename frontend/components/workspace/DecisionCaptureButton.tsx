"use client";

import { useState } from "react";
import type { DecisionRecord } from "@/lib/types";
import DecisionCaptureForm from "./DecisionCaptureForm";

export default function DecisionCaptureButton({
  projectId,
  queryId,
  defaultTitle,
  availableCitations,
  onSaved,
}: {
  projectId: string;
  queryId?: string;
  defaultTitle: string;
  availableCitations: string[];
  onSaved?: (decision: DecisionRecord) => void;
}) {
  const [open, setOpen] = useState(false);
  const [saved, setSaved] = useState<DecisionRecord | null>(null);

  function handleSaved(decision: DecisionRecord) {
    setSaved(decision);
    onSaved?.(decision);
  }

  if (saved) {
    return <span className="text-xs text-muted">Saved as project decision: &ldquo;{saved.title}&rdquo;</span>;
  }

  if (open) {
    return (
      <DecisionCaptureForm
        projectId={projectId}
        queryId={queryId}
        defaultTitle={defaultTitle}
        availableCitations={availableCitations}
        onSaved={handleSaved}
        onCancel={() => setOpen(false)}
      />
    );
  }

  return (
    <button
      type="button"
      onClick={() => setOpen(true)}
      className="text-xs underline text-pine-800 hover:text-pine-700"
    >
      Tag as decision
    </button>
  );
}
