"use client";

import { useRef, useState } from "react";
import { createDocumentSubmission } from "@/lib/api";
import type { DocumentSubmission } from "@/lib/types";

// PDF-only, mirrors backend/app/routers/document_intake.py's
// _ALLOWED_CONTENT_TYPES exactly -- the only format the rest of this
// codebase's pipeline ever consumes. Checked client-side purely so a wrong
// file is rejected before an upload round trip, never as the real
// enforcement (that's the backend's job, unconditionally).
const ACCEPTED_TYPE = "application/pdf";

export default function SubmissionUploadForm({
  onCreated,
  onCancel,
}: {
  onCreated: (submission: DocumentSubmission) => void;
  onCancel: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [declaredStandard, setDeclaredStandard] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);

    if (!file) {
      setError("Choose a PDF file to upload.");
      return;
    }
    if (file.type !== ACCEPTED_TYPE) {
      setError(`Only PDF files are accepted (got "${file.type || "unknown type"}").`);
      return;
    }
    if (!declaredStandard.trim()) {
      setError("Declared standard / title is required.");
      return;
    }

    setSubmitting(true);
    try {
      const submission = await createDocumentSubmission(file, declaredStandard.trim());
      onCreated(submission);
      setFile(null);
      setDeclaredStandard("");
      if (fileInputRef.current) fileInputRef.current.value = "";
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  }

  const inputClass =
    "border border-border rounded-md px-3 py-2 bg-cream focus:outline-none focus:border-pine-700 focus:ring-2 focus:ring-pine-700/40 text-sm";

  return (
    <form
      onSubmit={handleSubmit}
      className="border border-border rounded-lg p-4 flex flex-col gap-3 bg-bone"
    >
      <h2 className="text-sm font-semibold text-pine-900">Submit a document</h2>
      <p className="text-xs text-muted -mt-2">
        Submitted PDFs are queued for review — indexing is not automatic. You&apos;ll see this
        submission&apos;s state update here once it&apos;s been reviewed.
      </p>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <label className="flex flex-col gap-1 text-xs text-muted sm:col-span-2">
          Document (PDF) *
          <input
            ref={fileInputRef}
            type="file"
            accept="application/pdf"
            className={inputClass}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted sm:col-span-2">
          Declared standard / title *
          <input
            className={inputClass}
            value={declaredStandard}
            onChange={(e) => setDeclaredStandard(e.target.value)}
            placeholder="e.g. AS 1668.2-2012"
          />
        </label>
      </div>

      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}

      <div className="flex gap-2 justify-end mt-1">
        <button
          type="button"
          onClick={onCancel}
          className="text-sm text-muted hover:text-ink transition-colors px-3 py-1.5"
        >
          Cancel
        </button>
        <button
          type="submit"
          disabled={submitting}
          className="text-sm bg-pine-900 text-cream rounded-md px-4 py-1.5 hover:bg-pine-800 disabled:opacity-50 transition-colors"
        >
          {submitting ? "Uploading…" : "Submit"}
        </button>
      </div>
    </form>
  );
}
