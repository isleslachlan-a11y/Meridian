"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { listConversations, listProjects } from "@/lib/api";
import { categorizeError, type ApiErrorCategory } from "@/lib/apiErrors";
import type { ConversationSummary, ProjectRecord } from "@/lib/types";
import MeridianMark from "./MeridianMark";
import AccountFooterPopover from "./AccountFooterPopover";
import SettingsFooterPopover from "./SettingsFooterPopover";
import HistorySection, { type HistorySectionData } from "./HistorySection";

// App shell consolidation: the single sidebar. Replaces the prior three-
// region chrome (this feature rail, the separate QueryHistoryPanel.tsx
// history sidebar, and ContextBar.tsx's top bar -- both now deleted) with
// one column, four regions, top to bottom:
//   1. Brand mark
//   2. Primary navigation (one list now -- the old RAIL_ITEMS/
//      PROVISIONAL_ITEMS split, with its own divider and muted styling for
//      the "provisional" tier, is gone; every entry reads the same way)
//   3. Conversation history (HistorySection.tsx) -- the ONLY scroller.
//      Takes the remaining flexible height (flex-1 min-h-0) between fixed
//      regions 2 and 4.
//   4. Pinned bottom region -- account/settings popovers + the pin control,
//      always visible regardless of how region 3 scrolls.
//
// The outer <aside> is h-screen (a hard viewport-height bound), not
// min-h-screen -- region 3's flex-1 + min-h-0 + overflow-y-auto only
// actually constrains and scrolls internally if the PARENT has a bounded
// height; min-h-screen would let the whole column grow past the viewport
// instead, which is exactly the "history pushes the bottom region
// off-screen" failure this prompt's Phase 1 explicitly rules out.
//
// History is now GLOBAL (every route), not Standards-only -- Phase 0's
// recon flagged this as the one real architectural fork the prompt's own
// spec resolves unambiguously ("one sidebar... conversation history
// directly below Precedents", not a route-conditional region).
//
// StandardsLayoutContext / the old historyCollapsed mechanism (Chat.tsx
// asking QueryHistoryPanel to hide itself to recover width for the PDF
// source viewer) is DELETED, not preserved -- the structural reason for it
// no longer exists. That mechanism existed because QueryHistoryPanel was a
// SEPARATE ~256px column competing with Chat's own content area for the
// same horizontal budget the PDF viewer also needed. Now that history
// lives inside this rail's own fixed 60-210px footprint (a vertical
// sub-region, not extra horizontal width), the content area's available
// width is [viewport - rail width] regardless of history's scroll state --
// there is nothing left to recover. See HistorySection.tsx / Chat.tsx for
// the removal on that side.
const PIN_STORAGE_KEY = "meridian.rail.pinned";

interface RailItem {
  key: string;
  label: string;
  href: string;
}

// One list now, ending with Precedents per this prompt's explicit spec --
// the old RAIL_ITEMS/PROVISIONAL_ITEMS split (a "Prompt 32 literal scope"
// vs. "provisional, added later" distinction) no longer has a UI
// consequence, only a historical one; kept as a single comment, not a
// second array.
const NAV_ITEMS: RailItem[] = [
  { key: "standards", label: "Standards Specialist", href: "/" },
  { key: "calculators", label: "Calculators", href: "/calculators" },
  { key: "knowledge-hub", label: "Knowledge Hub", href: "/knowledge" },
  { key: "drawings", label: "Drawing Library", href: "/drawings" },
  { key: "precedents", label: "Precedents", href: "/precedents" },
  // Tenant Document Intake Queue -- the first surface of the eventual admin
  // portal. Added following the exact same minimal-sidebar-addition pattern
  // Drawing Library/Precedents already established (one array entry + one
  // matching icon, no restructuring) -- see CLAUDE.md's "Firm Precedent
  // Register" section, which names this as the precedent to follow.
  { key: "document-intake", label: "Document Submissions", href: "/document-intake" },
  // Promotion gate (card_gate.py) -- same minimal-addition pattern again.
  // No client-side role/capability gate on this entry: GET /review-queue
  // itself already returns [] for a member with neither can_review nor
  // can_approve, which the page renders as an honest "nothing for you"
  // state, not an error -- an always-visible link with an empty result is
  // correct here, not a bug to hide behind a role check.
  { key: "review-queue", label: "Review Queue", href: "/review-queue" },
];

function PrecedentsIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <rect x="5" y="3" width="14" height="18" rx="1.5" />
      <path d="M9 3v3h6V3" />
      <path d="M8 12h8M8 15.5h5" strokeLinecap="round" />
      <path d="M8 8.5h2" strokeLinecap="round" />
    </svg>
  );
}

function DrawingsIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <rect x="3.5" y="4" width="17" height="13" rx="1.2" />
      <path d="M3.5 13.5 8 9l3 3 4-4.5 5.5 5.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M7 20h10" strokeLinecap="round" />
    </svg>
  );
}

function StandardsIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="M6 4h9l3 3v13a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1Z" />
      <path d="M14 4v3a1 1 0 0 0 1 1h3" />
      <path d="M8 12h8M8 15.5h8M8 8.5h3" strokeLinecap="round" />
    </svg>
  );
}

function CalculatorIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <rect x="5" y="3" width="14" height="18" rx="1.5" />
      <path d="M8 7h8" strokeLinecap="round" />
      <path
        d="M8 11h.01M12 11h.01M16 11h.01M8 14.5h.01M12 14.5h.01M16 14.5h.01M8 18h.01M12 18h.01M16 18h.01"
        strokeLinecap="round"
        strokeWidth="2.2"
      />
    </svg>
  );
}

function KnowledgeHubIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="M4 5.5C4 4.67 4.67 4 5.5 4H11v16H5.5A1.5 1.5 0 0 1 4 18.5v-13Z" />
      <path d="M20 5.5c0-.83-.67-1.5-1.5-1.5H13v16h5.5c.83 0 1.5-.67 1.5-1.5v-13Z" />
    </svg>
  );
}

function DocumentIntakeIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="M6 3h9l3 3v15a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Z" />
      <path d="M14 3v3a1 1 0 0 0 1 1h3" />
      <path d="M12 12v5M9.5 14.5 12 12l2.5 2.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function ReviewQueueIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="m9 12 2 2 4-4" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="12" cy="12" r="9" />
    </svg>
  );
}

const ICONS: Record<string, () => React.ReactElement> = {
  standards: StandardsIcon,
  calculators: CalculatorIcon,
  "knowledge-hub": KnowledgeHubIcon,
  precedents: PrecedentsIcon,
  drawings: DrawingsIcon,
  "document-intake": DocumentIntakeIcon,
  "review-queue": ReviewQueueIcon,
};

function PinIcon({ pinned }: { pinned: boolean }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="18"
      height="18"
      fill={pinned ? "currentColor" : "none"}
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
    >
      <path d="M9 4h6l-.8 6.2L18 13v2H6v-2l3.8-2.8L9 4Z" />
      <path d="M12 15v5" strokeLinecap="round" />
    </svg>
  );
}

function MenuIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
      <path d="M4 6h16M4 12h16M4 18h16" strokeLinecap="round" />
    </svg>
  );
}

function NavList({ expanded, pathname, onNavigate }: { expanded: boolean; pathname: string | null; onNavigate?: () => void }) {
  return (
    <nav aria-label="Main navigation" className="flex flex-col gap-0.5 px-2 mt-1">
      {NAV_ITEMS.map((item) => {
        const Icon = ICONS[item.key];
        const isActive = pathname === item.href;
        return (
          <Link
            key={item.key}
            href={item.href}
            onClick={onNavigate}
            aria-current={isActive ? "page" : undefined}
            title={!expanded ? item.label : undefined}
            className={`flex items-center gap-3 rounded-md px-2.5 py-2.5 text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 ${
              isActive ? "bg-normative text-on-normative" : "text-text-primary hover:bg-surface"
            }`}
          >
            <span className="shrink-0 flex items-center justify-center w-6 h-6">
              <Icon />
            </span>
            <span
              className={`whitespace-nowrap overflow-hidden transition-opacity duration-150 motion-reduce:transition-none ${
                expanded ? "opacity-100" : "opacity-0"
              }`}
            >
              {item.label}
            </span>
          </Link>
        );
      })}
    </nav>
  );
}

export default function AppRail() {
  const pathname = usePathname();
  const [pinned, setPinned] = useState(false);
  const [hovering, setHovering] = useState(false);
  // Hover-to-peek is gated behind (pointer: fine) -- desktop pointers only.
  // Defaults to false (collapsed) until the media query resolves client-side,
  // so touch devices never get a stuck "hover" state with no corresponding
  // pointer-leave event.
  const [finePointer, setFinePointer] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  // History fetch/state lives HERE, once, rather than inside HistorySection
  // itself -- see HistorySection.tsx's own module docstring for why: it's
  // rendered in two places (desktop column, mobile drawer) and only one is
  // ever visually relevant, but the desktop <aside> stays mounted (just
  // CSS-hidden) even on a narrow viewport, so two self-fetching instances
  // would double the request frequency for no reason. One fetch, two
  // render locations -- same property the old single-component
  // QueryHistoryPanel had via its shared `listBody` variable.
  const [conversations, setConversations] = useState<ConversationSummary[] | null>(null);
  const [errorInfo, setErrorInfo] = useState<{ category: ApiErrorCategory; message: string } | null>(null);
  const [historyLoading, setHistoryLoading] = useState(true);

  // Project-name resolution for history grouping (Workspace project
  // reconciliation, Phase 3) -- a non-critical enrichment lookup, not the
  // primary history fetch: on failure this just leaves `projects` null,
  // which HistorySection.tsx treats the same as "no project_id set on
  // anything yet" (today's actual state for every conversation, since
  // nothing writes project_id until Phase 4) -- never breaks history
  // itself. Fetched once on mount, not refetched per navigation like
  // conversations are, since the project list changes far less often.
  const [projects, setProjects] = useState<ProjectRecord[] | null>(null);
  useEffect(() => {
    listProjects()
      .then(setProjects)
      .catch(() => setProjects(null));
  }, []);

  function refetchHistory({ showLoading = conversations === null }: { showLoading?: boolean } = {}) {
    if (showLoading) {
      setHistoryLoading(true);
      setErrorInfo(null);
    }
    listConversations()
      .then((c) => {
        setConversations(c);
        setErrorInfo(null);
        setHistoryLoading(false);
      })
      .catch((err) => {
        setErrorInfo(categorizeError(err));
        setHistoryLoading(false);
      });
  }

  // Refetch on every navigation app-wide -- cheap, and picks up a
  // conversation created moments ago on the previous route. Unlike the old
  // QueryHistoryPanel (scoped to the Standards route group), this now
  // fires everywhere, matching history's new always-mounted status.
  useEffect(() => {
    Promise.resolve().then(() => refetchHistory());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname]);

  // A fresh "/" chat's first turn creates a conversation server-side
  // without any navigation happening (the URL stays at "/") -- Chat.tsx
  // fires this event the moment it learns the new conversation_id so
  // history picks it up without the user having to navigate or refresh.
  useEffect(() => {
    function onUpdate() {
      refetchHistory();
    }
    window.addEventListener("meridian:conversation-updated", onUpdate);
    return () => window.removeEventListener("meridian:conversation-updated", onUpdate);
  }, []);

  const historyData: HistorySectionData = {
    conversations,
    errorInfo,
    loading: historyLoading,
    onRetry: () => refetchHistory({ showLoading: true }),
    projects,
  };

  useEffect(() => {
    setPinned(localStorage.getItem(PIN_STORAGE_KEY) === "true");
  }, []);

  useEffect(() => {
    const mq = window.matchMedia("(pointer: fine)");
    setFinePointer(mq.matches);
    const onChange = (e: MediaQueryListEvent) => setFinePointer(e.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  // Close the drawer on every navigation -- a selected row/nav item means
  // the user is done with it. Deferred to a microtask, matching the
  // established pattern for setState-in-effect elsewhere in this codebase.
  useEffect(() => {
    Promise.resolve().then(() => setDrawerOpen(false));
  }, [pathname]);

  function togglePin() {
    setPinned((prev) => {
      const next = !prev;
      localStorage.setItem(PIN_STORAGE_KEY, String(next));
      return next;
    });
  }

  const expanded = pinned || (finePointer && hovering);

  return (
    <>
      {/* Desktop -- persistent column, h-screen so region 3 (history) is
          the only scroller; regions 1/2/4 stay fixed and the bottom region
          never gets pushed off-screen regardless of history length. */}
      <aside
        aria-label="Main navigation"
        onMouseEnter={() => setHovering(true)}
        onMouseLeave={() => setHovering(false)}
        className={`hidden md:flex flex-col h-screen shrink-0 border-r border-rule bg-surface-recessed transition-[width] duration-200 ease-out motion-reduce:transition-none ${
          expanded ? "w-[210px]" : "w-[60px]"
        }`}
      >
        <Link href="/" className="flex items-center gap-2.5 px-4 py-4 shrink-0 overflow-hidden">
          <span className="font-display font-semibold text-normative shrink-0">
            <MeridianMark size="xl" />
          </span>
          <span
            className={`font-display font-semibold text-lg text-normative whitespace-nowrap transition-opacity duration-150 motion-reduce:transition-none ${
              expanded ? "opacity-100" : "opacity-0"
            }`}
          >
            Meridian
          </span>
        </Link>

        <NavList expanded={expanded} pathname={pathname} />

        <HistorySection expanded={expanded} pathname={pathname} data={historyData} />

        <div className="shrink-0 px-2 pb-1 pt-1 flex flex-col gap-0.5">
          <AccountFooterPopover expanded={expanded} />
          <SettingsFooterPopover expanded={expanded} />
        </div>

        <div className="shrink-0 px-2 pb-3">
          <button
            type="button"
            onClick={togglePin}
            aria-pressed={pinned}
            title={pinned ? "Unpin sidebar" : "Pin sidebar open"}
            className="flex items-center gap-3 rounded-md px-2.5 py-2.5 text-sm text-text-muted hover:bg-surface hover:text-normative transition-colors w-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1"
          >
            <span className="shrink-0 flex items-center justify-center w-6 h-6">
              <PinIcon pinned={pinned} />
            </span>
            <span
              className={`whitespace-nowrap overflow-hidden transition-opacity duration-150 motion-reduce:transition-none ${
                expanded ? "opacity-100" : "opacity-0"
              }`}
            >
              {pinned ? "Unpin" : "Pin open"}
            </span>
          </button>
        </div>
      </aside>

      {/* Mobile -- no persistent chrome at all (no top bar, no bottom tab
          bar) -- a single small floating trigger opens the same four
          regions as a full drawer. Replaces BOTH of the old separate
          mobile patterns (AppRail's bottom tab bar, QueryHistoryPanel's own
          trigger-bar+overlay) with one. Fixed positioning, small footprint,
          top-left -- conventional "open menu" placement, and deliberately
          not overlapping the composer/content area at any width. */}
      <button
        type="button"
        onClick={() => setDrawerOpen(true)}
        aria-label="Open menu"
        aria-haspopup="dialog"
        aria-expanded={drawerOpen}
        className="md:hidden fixed top-3 left-3 z-40 flex items-center justify-center w-10 h-10 rounded-full bg-surface border border-rule text-text-primary shadow-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1"
      >
        <MenuIcon />
      </button>

      {drawerOpen && (
        <div className="md:hidden fixed inset-0 z-50 flex">
          <div
            className="absolute inset-0 bg-scrim"
            onClick={() => setDrawerOpen(false)}
            aria-hidden="true"
          />
          <aside
            aria-label="Main navigation"
            className="relative w-72 max-w-[85vw] h-full bg-surface-recessed flex flex-col shadow-xl"
          >
            <div className="flex items-center justify-between px-4 py-4 shrink-0">
              <Link href="/" onClick={() => setDrawerOpen(false)} className="flex items-center gap-2.5">
                <span className="font-display font-semibold text-normative">
                  <MeridianMark size="xl" />
                </span>
                <span className="font-display font-semibold text-lg text-normative">Meridian</span>
              </Link>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                aria-label="Close menu"
                className="text-text-muted hover:text-normative transition-colors p-1 rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1"
              >
                ✕
              </button>
            </div>

            <NavList expanded pathname={pathname} onNavigate={() => setDrawerOpen(false)} />

            <HistorySection
              expanded
              pathname={pathname}
              data={historyData}
              onNavigate={() => setDrawerOpen(false)}
            />

            {/* No pin control here -- "pin the rail open" is a hover-peek
                concept specific to the desktop rail; the drawer is already
                either fully open or fully closed, nothing to pin. */}
            <div className="shrink-0 px-2 pb-3 pt-1 flex flex-col gap-0.5">
              <AccountFooterPopover expanded />
              <SettingsFooterPopover expanded />
            </div>
          </aside>
        </div>
      )}
    </>
  );
}
