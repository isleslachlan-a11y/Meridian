import AppRail from "@/components/AppRail";
import TermsGate from "@/components/TermsGate";

// App shell consolidation: single left sidebar, no top bar, no divider.
// AppRail.tsx now owns all four shell regions (brand, nav, history,
// account/settings) -- ContextBar.tsx is deleted, not hidden.
//
// Deliberately kept at min-h-screen here, NOT h-screen -- AppRail's own
// <aside> sets its own explicit h-screen internally (see AppRail.tsx),
// which is sufficient on its own: a flex child with an explicit height
// overrides the container's default align-items:stretch regardless of the
// container's own height, so the sidebar stays pinned to exactly the
// viewport height and independently scrolls its own history region
// without this outer wrapper needing to also become a fixed viewport-height
// box. Forcing that here would flip every OTHER page's (Calculators,
// Knowledge, Precedents, Drawings, Workspace) normal document-level scroll
// into an internal-scroll-container model -- a materially bigger change
// than this prompt's sidebar-region-scrolling scope, so left alone.
//
// <main> carries no padding of its own -- every page already supplies its
// own (px-4 sm:px-6 py-6/py-8, matching what ContextBar's own horizontal
// padding used to echo), confirmed by inspection before this change, so
// content already "starts at the top of the viewport with normal page
// padding" once the top bar's own rendered height is simply gone. No
// bottom padding for a mobile bottom bar either -- AppRail's mobile
// pattern is now a floating trigger + drawer, not a docked full-width bar,
// so nothing needs to make room for it.
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <TermsGate>
      <div className="flex min-h-screen">
        <AppRail />
        <main className="flex-1 min-w-0">{children}</main>
      </div>
    </TermsGate>
  );
}
