"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { listProjects } from "@/lib/api";
import type { ProjectRecord } from "@/lib/types";
import ProjectCreateForm from "./ProjectCreateForm";

// Left rail -- project switcher (Prompt 29 Phase 1). Every conversation,
// calculation, and decision is project-scoped, so this is the persistent
// anchor for the whole Workspace surface, not just a nav widget.
export default function ProjectRail() {
  const [projects, setProjects] = useState<ProjectRecord[] | null>(null);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const pathname = usePathname();
  const router = useRouter();

  function refresh() {
    listProjects()
      .then(setProjects)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }

  useEffect(() => {
    refresh();
  }, []);

  function handleCreated(project: ProjectRecord) {
    setCreating(false);
    setProjects((prev) => [project, ...(prev ?? [])]);
    router.push(`/workspace/${project.id}`);
  }

  return (
    <aside className="w-full lg:w-72 lg:shrink-0 border-b lg:border-b-0 lg:border-r border-border bg-bone lg:min-h-[calc(100vh-65px)] flex flex-col gap-4 p-4">
      {/* Drawing Library entry point (Phase C) -- pinned above the project
          list since Drawings isn't a project. Only surfaces here, i.e. only
          on /workspace/* routes, since ProjectRail is the one nav mechanism
          this app has today with room for a non-chat-mode section link
          (see CLAUDE.md's Drawing Library note for why this isn't a
          site-wide sidebar). */}
      <Link
        href="/drawings"
        className={`rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
          pathname?.startsWith("/drawings")
            ? "bg-pine-900 text-cream"
            : "text-pine-800 hover:bg-cream"
        }`}
      >
        Drawing Library
      </Link>

      <div className="flex items-center justify-between">
        <h2 className="text-xs uppercase tracking-wide text-muted font-medium">Projects</h2>
        <button
          type="button"
          aria-expanded={creating}
          onClick={() => setCreating((c) => !c)}
          className="text-sm text-pine-800 hover:text-pine-700 font-medium"
        >
          {creating ? "Close" : "+ New"}
        </button>
      </div>

      {creating && (
        <div className="border border-border rounded-lg p-3 bg-cream">
          <ProjectCreateForm onCreated={handleCreated} onCancel={() => setCreating(false)} />
        </div>
      )}

      {error && (
        <p role="alert" className="text-error text-sm">
          {error}
        </p>
      )}

      {projects === null && !error && <p className="text-sm text-muted">Loading projects…</p>}

      {projects !== null && projects.length === 0 && !creating && (
        <p className="text-sm text-muted">No projects yet. Create one to get started.</p>
      )}

      <nav className="flex flex-col gap-1 max-h-60 overflow-y-auto lg:max-h-none lg:overflow-visible">
        {(projects ?? []).map((p) => {
          const href = `/workspace/${p.id}`;
          const active = pathname === href;
          return (
            <Link
              key={p.id}
              href={href}
              className={`rounded-lg px-3 py-2 text-sm transition-colors ${
                active ? "bg-pine-900 text-cream" : "text-ink hover:bg-cream"
              }`}
            >
              <span className="block font-medium truncate">{p.name}</span>
              {p.client && (
                <span className={`block text-xs truncate ${active ? "text-cream/70" : "text-muted"}`}>
                  {p.client}
                </span>
              )}
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}
