"use client";

import { useEffect, useRef, useState } from "react";
import { createDocumentSubmission, listProjects } from "@/lib/api";
import { SOURCE_TYPE_OPTIONS, getSourceTypeOption } from "@/lib/documentIntake";
import type { DocumentSubmission, ProjectRecord, SourceType } from "@/lib/types";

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
  const [sourceType, setSourceType] = useState<SourceType | "">("");
  const [declaredStandard, setDeclaredStandard] = useState("");
  const [projectId, setProjectId] = useState("");
  const [projects, setProjects] = useState<ProjectRecord[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Fetched once, not gated on source_type -- the picker only RENDERS
  // conditionally, but the list is ready the instant a project-requiring
  // type is chosen rather than fetching per-selection.
  useEffect(() => {
    listProjects()
      .then(setProjects)
      .catch(() => setProjects(null));
  }, []);

  const option = sourceType ? getSourceTypeOption(sourceType) : null;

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
    if (!sourceType || !option) {
      setError("Choose a document type.");
      return;
    }
    if (!option.supported) {
      setError(`${option.label} is not yet supported.`);
      return;
    }
    if (option.requiresDeclaredStandard && !declaredStandard.trim()) {
      setError("Declared standard / title is required for this document type.");
      return;
    }
    if (option.requiresProject && !projectId) {
      setError("Choose the project this document belongs to.");
      return;
    }

    setSubmitting(true);
    try {
      const submission = await createDocumentSubmission(
        file,
        sourceType,
        option.requiresDeclaredStandard ? declaredStandard.trim() : undefined,
        option.requiresProject ? projectId : undefined,
      );
      onCreated(submission);
      setFile(null);
      setSourceType("");
      setDeclaredStandard("");
      setProjectId("");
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
        A document is only admissible if it can be anchored to a standard, a project, or a firm
        decision. Submitted PDFs are queued for review — indexing is not automatic. You&apos;ll see
        this submission&apos;s state update here once it&apos;s been reviewed.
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
          Document type *
          <select
            className={inputClass}
            value={sourceType}
            onChange={(e) => {
              setSourceType(e.target.value as SourceType | "");
              setDeclaredStandard("");
              setProjectId("");
            }}
          >
            <option value="" disabled>
              Choose a document type…
            </option>
            {SOURCE_TYPE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value} disabled={!o.supported}>
                {o.label}
                {!o.supported ? " (not yet supported)" : ""}
              </option>
            ))}
          </select>
          {option && <span className="text-text-muted mt-0.5">{option.description}</span>}
        </label>

        {option?.requiresDeclaredStandard && (
          <label className="flex flex-col gap-1 text-xs text-muted sm:col-span-2">
            Declared standard / title *
            <input
              className={inputClass}
              value={declaredStandard}
              onChange={(e) => setDeclaredStandard(e.target.value)}
              placeholder="e.g. AS 1668.2-2012"
            />
          </label>
        )}

        {option?.requiresProject && (
          <label className="flex flex-col gap-1 text-xs text-muted sm:col-span-2">
            Project *
            <select
              className={inputClass}
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
            >
              <option value="" disabled>
                Choose a project…
              </option>
              {(projects ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            {projects !== null && projects.length === 0 && (
              <span className="text-text-muted mt-0.5">
                No projects yet — create one in Workspace first.
              </span>
            )}
          </label>
        )}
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
