"use client";

import { useEffect, useState } from "react";
import { getProfile, listDocumentSubmissions } from "@/lib/api";
import { getSourceTypeOption } from "@/lib/documentIntake";
import type { DocumentSubmission } from "@/lib/types";
import { SourceTypeTierBadge } from "@/components/documentIntake/SourceTypeTierBadge";
import { SubmissionStateBadge } from "@/components/documentIntake/SubmissionStateBadge";
import SubmissionUploadForm from "@/components/documentIntake/SubmissionUploadForm";

// Tenant Document Intake Queue -- the first surface of the eventual admin
// portal. Firm-admin only for uploads (POST /document-submissions is
// tenant-admin-gated server-side, see backend/app/routers/document_intake.py);
// any tenant member can view the list. No platform-staff UI here by
// design -- staff act through the API directly (see CLAUDE.md's "Tenant
// Document Intake Queue" section).
//
// Built self-contained, same convention as /precedents and /drawings --
// its own route, its own data fetching, no shared "admin portal" shell
// (there isn't one yet; this is its first surface).
export default function DocumentIntakePage() {
  const [submissions, setSubmissions] = useState<DocumentSubmission[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isAdmin, setIsAdmin] = useState(false);
  const [showForm, setShowForm] = useState(false);

  useEffect(() => {
    getProfile()
      .then((p) => setIsAdmin(p.role === "admin"))
      .catch(() => setIsAdmin(false));
  }, []);

  useEffect(() => {
    listDocumentSubmissions()
      .then(setSubmissions)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, []);

  function handleCreated(submission: DocumentSubmission) {
    setSubmissions((prev) => (prev ? [submission, ...prev] : [submission]));
    setShowForm(false);
  }

  return (
    <div className="mx-auto max-w-4xl w-full px-4 sm:px-6 py-8 flex flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-display text-2xl font-semibold text-pine-900">Document Submissions</h1>
          <p className="text-sm text-muted mt-1">
            Submit firm documents and track where each one sits. A document is only admissible if
            it can be anchored to a standard, a project, or a firm decision. Indexing is a manual
            review step, not automatic.
          </p>
        </div>
        {isAdmin && (
          <button
            type="button"
            onClick={() => setShowForm((prev) => !prev)}
            className="text-sm bg-pine-900 text-cream rounded-md px-4 py-2 hover:bg-pine-800 transition-colors shrink-0"
          >
            {showForm ? "Close" : "+ Submit document"}
          </button>
        )}
      </div>

      {showForm && (
        <SubmissionUploadForm onCreated={handleCreated} onCancel={() => setShowForm(false)} />
      )}

      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}

      {submissions === null && !error && <p className="text-sm text-muted">Loading…</p>}

      {submissions !== null && submissions.length === 0 && !error && (
        <p className="text-sm text-muted">
          No submissions yet.{" "}
          {isAdmin
            ? "Use “+ Submit document” above to submit your firm's first standards document."
            : "A tenant admin can submit a document from this page."}
        </p>
      )}

      {submissions !== null && submissions.length > 0 && (
        <div className="flex flex-col gap-3">
          {submissions.map((s) => (
            <div
              key={s.id}
              className="border border-border rounded-lg p-4 flex flex-col gap-2 bg-surface"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="text-sm font-medium text-text-primary">
                    {s.declared_standard || getSourceTypeOption(s.source_type).label}
                  </p>
                  <p className="text-xs text-text-muted mt-0.5">
                    {s.original_filename} · {getSourceTypeOption(s.source_type).label} · submitted{" "}
                    {new Date(s.submitted_at).toLocaleDateString()}
                  </p>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <SourceTypeTierBadge tier={s.resolved_trust_tier} />
                  <SubmissionStateBadge submission={s} />
                </div>
              </div>
              {s.state === "rejected" && s.rejection_reason && (
                <p className="flex items-start gap-1.5 text-xs text-error bg-error/10 border border-error/40 rounded px-2 py-1">
                  <span aria-hidden="true">&#9888;</span>
                  <span>{s.rejection_reason}</span>
                </p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
