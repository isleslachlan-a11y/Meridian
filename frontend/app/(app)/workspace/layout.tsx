import ProjectRail from "@/components/workspace/ProjectRail";

// Workspace shell (Prompt 29 Phase 1) -- the project rail is shared between
// the no-project empty state (page.tsx) and the per-project view
// ([projectId]/page.tsx) so switching projects never re-mounts the rail.
//
// lg:min-h-screen here (not on ProjectRail itself -- see its own history)
// is the floor for this row: (app)/layout.tsx's <main> already reaches a
// real 100vh via flex stretch against AppRail's h-screen sidebar, but
// <main> is a plain block element, so a block child of it (this div) does
// NOT inherit that height automatically -- it sizes to its own content and
// leaves <main>'s surplus as plain background below. Tying the floor
// directly to the viewport here (rather than trying to thread a percentage
// height down from <main>) is robust regardless of what <main> or its
// other page children do. ProjectRail and the content column both then
// stretch to match via flex's default align-items:stretch -- no min-height
// needed on either child individually.
export default function WorkspaceLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-col lg:flex-row lg:min-h-screen">
      <ProjectRail />
      <div className="flex-1 min-w-0">{children}</div>
    </div>
  );
}
