import ProjectRail from "@/components/workspace/ProjectRail";

// Workspace shell (Prompt 29 Phase 1) -- the project rail is shared between
// the no-project empty state (page.tsx) and the per-project view
// ([projectId]/page.tsx) so switching projects never re-mounts the rail.
export default function WorkspaceLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-col lg:flex-row">
      <ProjectRail />
      <div className="flex-1 min-w-0">{children}</div>
    </div>
  );
}
