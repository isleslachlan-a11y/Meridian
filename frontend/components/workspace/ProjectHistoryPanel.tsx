"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { listProjectCalcChains, listProjectConversations } from "@/lib/api";
import type { CalcChain, ConversationSummary } from "@/lib/types";

// Workspace project reconciliation (Phase 3) -- the project page's "past
// conversations" + "calc snapshots" requirement. Reads public.conversations/
// public.calc_chains' project_id column via the two new /projects/{id}/
// conversations and /projects/{id}/calc-chains endpoints -- distinct from
// DecisionsList (the pre-existing project-scoped decision-capture feature)
// and from WorkspaceConversation's own live chat pane above it on this page.
//
// Renders honestly empty today: nothing writes project_id onto a
// conversation or calc chain yet (that's Phase 4's job, see CLAUDE.md) --
// this section will start populating the moment that lands, with no
// further UI change required.
export default function ProjectHistoryPanel({ projectId }: { projectId: string }) {
  const [conversations, setConversations] = useState<ConversationSummary[] | null>(null);
  const [chains, setChains] = useState<CalcChain[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    Promise.resolve().then(() => {
      if (!cancelled) {
        setConversations(null);
        setChains(null);
        setError("");
      }
    });
    Promise.all([listProjectConversations(projectId), listProjectCalcChains(projectId)])
      .then(([c, ch]) => {
        if (cancelled) return;
        setConversations(c);
        setChains(ch);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  if (error) {
    return (
      <p role="alert" className="text-error text-xs">
        Could not load project history: {error}
      </p>
    );
  }

  const loading = conversations === null || chains === null;

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h2 className="text-xs uppercase tracking-wide text-muted font-medium mb-2">
          Past Conversations
        </h2>
        {loading && <p className="text-sm text-muted">Loading…</p>}
        {!loading && conversations!.length === 0 && (
          <p className="text-sm text-muted">No prior conversations attached to this project yet.</p>
        )}
        {!loading && conversations!.length > 0 && (
          <ul className="flex flex-col gap-1">
            {conversations!.map((c) => (
              <li key={c.id}>
                {/* Every project-attached conversation is visibility='tenant'
                    by construction (persist_query()'s create-path rule), so
                    every conversation here is already readable by the whole
                    tenant -- this only ever needs an author badge, never a
                    lock icon (there is no private state to represent on this
                    list). Unowned rows show initials, never a fabricated
                    name, matching HistorySection.tsx's own convention. */}
                <Link
                  href={`/chat/${c.id}`}
                  className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-sm text-ink hover:bg-cream transition-colors"
                >
                  <span className="truncate">{c.title || "Untitled query"}</span>
                  {!c.is_owner && (
                    <span
                      className="shrink-0 text-xs text-muted"
                      title={c.author_display_name ?? "Unattributed"}
                    >
                      {c.author_initials ?? "—"}
                    </span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div>
        <h2 className="text-xs uppercase tracking-wide text-muted font-medium mb-2">
          Calc Snapshots
        </h2>
        {loading && <p className="text-sm text-muted">Loading…</p>}
        {!loading && chains!.length === 0 && (
          <p className="text-sm text-muted">No calculation chains attached to this project yet.</p>
        )}
        {!loading && chains!.length > 0 && (
          <ul className="flex flex-col gap-1">
            {chains!.map((c) => (
              <li key={c.id}>
                <Link
                  href={`/calculators/chains/${c.id}`}
                  className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-sm text-ink hover:bg-cream transition-colors"
                >
                  <span className="truncate">{c.title}</span>
                  <span className="shrink-0 text-xs text-muted uppercase">{c.status}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
