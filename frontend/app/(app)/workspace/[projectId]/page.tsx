"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { getProject } from "@/lib/api";
import type { ProjectRecord } from "@/lib/types";
import ProjectContextForm from "@/components/workspace/ProjectContextForm";
import WorkspaceConversation from "@/components/workspace/WorkspaceConversation";
import DecisionsList from "@/components/workspace/DecisionsList";
import DecisionRecordsList from "@/components/workspace/DecisionRecordsList";
import ProjectHistoryPanel from "@/components/workspace/ProjectHistoryPanel";

// Per-project view. Project context editing landed in Phase 1; the
// conversation pane + sources panel (WorkspaceConversation) landed in
// Phase 2; inline calculator cards + decision capture/search landed in
// Phase 3 -- decisionsRefreshKey bumps whenever WorkspaceConversation's
// decision-capture affordance saves one, so the sidebar DecisionsList
// (a separate component subtree) refetches without prop-drilling decision
// state both ways.
//
// decisionRecordsRefreshKey is the SAME pattern, deliberately kept as its
// own separate piece of state -- for DecisionRecordsList (clause-anchored
// decision_records, a distinct feature from decisions.json-backed
// DecisionsList above; see lib/types.ts's DecisionRecord* header comment).
export default function WorkspaceProjectPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const [project, setProject] = useState<ProjectRecord | null>(null);
  const [error, setError] = useState("");
  const [decisionsRefreshKey, setDecisionsRefreshKey] = useState(0);
  const [decisionRecordsRefreshKey, setDecisionRecordsRefreshKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    // Reset is deferred to a microtask (not called synchronously in the
    // effect body) -- avoids react-hooks/set-state-in-effect's cascading
    // render warning while still resetting state the instant projectId changes.
    Promise.resolve().then(() => {
      if (!cancelled) {
        setProject(null);
        setError("");
      }
    });
    getProject(projectId)
      .then((p) => {
        if (!cancelled) setProject(p);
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
      <div className="mx-auto max-w-xl px-6 py-20">
        <p role="alert" className="text-error text-sm">
          Could not load this project: {error}
        </p>
      </div>
    );
  }

  if (!project) {
    return (
      <div className="mx-auto max-w-xl px-6 py-20">
        <p className="text-muted text-sm">Loading project…</p>
      </div>
    );
  }

  return (
    // lg:min-h-screen -- same reasoning as workspace/layout.tsx's own row:
    // this div is a block child of that layout's content column (itself
    // stretched to fill the row above), so it needs its own viewport-tied
    // floor to actually reach the bottom of the viewport rather than
    // sizing to its own (possibly short) content.
    <div className="flex flex-col lg:flex-row lg:min-h-screen">
      <div className="w-full lg:w-80 lg:shrink-0 border-b lg:border-b-0 lg:border-r border-border p-6 flex flex-col gap-8">
        <div>
          <h1 className="font-display font-semibold text-xl text-pine-950 mb-4">{project.name}</h1>
          <ProjectContextForm project={project} />
        </div>
        <DecisionsList projectId={project.id} refreshKey={decisionsRefreshKey} />
        <DecisionRecordsList projectId={project.id} refreshKey={decisionRecordsRefreshKey} />
        <ProjectHistoryPanel projectId={project.id} />
      </div>
      <WorkspaceConversation
        key={project.id}
        project={project}
        onDecisionSaved={() => setDecisionsRefreshKey((k) => k + 1)}
        onDecisionRecordSaved={() => setDecisionRecordsRefreshKey((k) => k + 1)}
      />
    </div>
  );
}
