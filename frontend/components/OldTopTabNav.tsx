import Link from "next/link";

// RETAINED, UNMOUNTED (Prompt 32 Phase 1 side-rail cutover). This is the
// pre-rail top-tab nav, extracted verbatim out of app/(app)/layout.tsx so it
// keeps existing rather than being deleted -- per the prompt's explicit
// "unmount, don't remove" instruction. Nothing imports this file anymore;
// it is not wired into any route. Left here for a manual decision on
// whether to delete it once the side-rail (components/AppRail.tsx +
// components/ContextBar.tsx) has been signed off across all phases.
export default function OldTopTabNav() {
  return (
    <header className="border-b border-border bg-cream sticky top-0 z-10">
      <div className="mx-auto max-w-5xl px-4 sm:px-6 py-4 flex flex-wrap items-center justify-between gap-2">
        <Link href="/" className="flex items-baseline gap-2">
          <span className="font-display font-semibold text-2xl text-pine-900">
            §
          </span>
          <span className="font-display font-semibold text-2xl tracking-tight text-pine-900">
            Meridian
          </span>
        </Link>
        <nav className="flex flex-wrap gap-3 sm:gap-6 text-sm">
          <Link
            href="/"
            className="text-muted hover:text-pine-800 transition-colors"
          >
            Standards Specialist
          </Link>
          <Link
            href="/calculators"
            className="text-muted hover:text-pine-800 transition-colors"
          >
            Calculators
          </Link>
          <Link
            href="/workspace"
            className="text-muted hover:text-pine-800 transition-colors"
          >
            Workspace
          </Link>
          <Link
            href="/settings"
            className="text-muted hover:text-pine-800 transition-colors"
          >
            Settings
          </Link>
        </nav>
      </div>
    </header>
  );
}
