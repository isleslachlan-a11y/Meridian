"use client";

import Link from "next/link";
import { CATEGORY_LABEL, type ApiErrorCategory } from "@/lib/apiErrors";
import type { ConversationSummary } from "@/lib/types";

// App shell consolidation -- region 3 of the single sidebar (AppRail.tsx).
// Rendering logic extracted from the deleted QueryHistoryPanel.tsx
// UNCHANGED -- skeleton shapes, error/retry copy, empty-state wording,
// Today/Earlier grouping are all verbatim. Only two things differ from the
// original: (1) it's now purely presentational (no fetch/state/effects of
// its own -- see below for why), (2) it renders as an in-flow section of
// one sidebar column rather than a standalone <aside>.
//
// DELIBERATELY presentational, not a self-fetching component: AppRail.tsx
// needs to render this section's content in TWO places at once -- the
// persistent desktop column and the mobile drawer -- and only one is ever
// visually relevant at a time (md breakpoint). Two separate stateful
// instances would each independently call listConversations(), doubling
// the fetch frequency for no reason (the desktop <aside> stays MOUNTED,
// just CSS-hidden, even on a narrow viewport) -- a real violation of "do
// not change the fetch" in spirit, even though each individual call is
// shaped identically to before. The OLD QueryHistoryPanel avoided this by
// being ONE component whose single `listBody` JSX variable was inserted
// into two conditional branches of its own return -- same state, two
// render locations. Lifting the fetch/state up into AppRail.tsx (which
// already owns other rail-wide state like `pinned`/`drawerOpen`) and
// passing it down here as props reproduces that exact property with a
// route-global rail instead of a Standards-only panel.
export function isToday(iso: string): boolean {
  const d = new Date(iso);
  const now = new Date();
  return (
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  );
}

export function HistoryIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="M4 5.5C4 4.67 4.67 4 5.5 4H11v16H5.5A1.5 1.5 0 0 1 4 18.5v-13Z" />
      <path d="M20 5.5c0-.83-.67-1.5-1.5-1.5H13v16h5.5c.83 0 1.5-.67 1.5-1.5v-13Z" />
    </svg>
  );
}

// Skeleton rows sized to match a real conversation row's footprint exactly
// (px-2.5 py-2 container, one full-width title line + one 60%-width
// subtitle line) -- swapping to real content must not shift layout.
function HistorySkeleton() {
  return (
    <div className="flex flex-col gap-0.5" aria-hidden="true">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="px-2.5 py-2">
          <div className="h-4 rounded bg-text-muted/15 animate-pulse" />
          <div className="h-3 w-3/5 rounded bg-text-muted/10 animate-pulse mt-1.5" />
        </div>
      ))}
    </div>
  );
}

const ERROR_HINT: Record<ApiErrorCategory, string> = {
  network: "Meridian couldn't reach the server. Check your connection and try again.",
  auth: "Your session may have expired. Try signing in again.",
  server: "The server had a problem loading this. Try again in a moment.",
  unknown: "Something went wrong loading this.",
};

export interface HistorySectionData {
  conversations: ConversationSummary[] | null;
  errorInfo: { category: ApiErrorCategory; message: string } | null;
  loading: boolean;
  onRetry: () => void;
}

export default function HistorySection({
  expanded,
  pathname,
  data,
  onNavigate,
}: {
  expanded: boolean;
  pathname: string | null;
  data: HistorySectionData;
  // Called after a row/"+ New query" link is activated -- AppRail.tsx uses
  // this to close the mobile drawer.
  onNavigate?: () => void;
}) {
  const { conversations, errorInfo, loading, onRetry } = data;

  if (!expanded) {
    // Collapsed rail state -- icon only, matching every other region's own
    // collapsed treatment (nav items, account/settings, pin). Not a button
    // -- hovering/pinning the rail (the same trigger every other region
    // already uses) is how a user gets back to the real list; this glyph
    // is purely a visual anchor so the region's presence is still legible
    // at 60px.
    return (
      <div
        role="region"
        aria-label="Conversation history"
        className="flex items-center justify-center py-3 text-text-muted border-t border-rule"
        title="Conversation history"
      >
        <HistoryIcon />
      </div>
    );
  }

  const today = conversations?.filter((c) => isToday(c.updated_at)) ?? [];
  const earlier = conversations?.filter((c) => !isToday(c.updated_at)) ?? [];

  return (
    <section
      aria-label="Conversation history"
      className="flex flex-col min-h-0 flex-1 border-t border-rule"
    >
      <div className="flex items-center justify-between px-3 pt-3 pb-1.5 shrink-0">
        <span className="text-xs font-semibold uppercase tracking-wide text-text-muted">History</span>
        <Link
          href="/"
          onClick={onNavigate}
          className="text-xs font-medium text-normative hover:underline rounded focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1"
        >
          + New
        </Link>
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto px-2 pb-2">
        {loading && <HistorySkeleton />}

        {!loading && errorInfo && (
          <div role="alert" className="px-2">
            <p className="text-xs font-medium text-error">
              Couldn&rsquo;t load query history — {CATEGORY_LABEL[errorInfo.category]}
            </p>
            <p className="text-xs text-text-muted mt-0.5">{ERROR_HINT[errorInfo.category]}</p>
            <button
              type="button"
              onClick={onRetry}
              className="mt-2 text-xs font-medium text-normative hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 rounded"
            >
              Retry
            </button>
          </div>
        )}

        {/* Empty and error are never the same branch -- distinct even when
            both would otherwise render "nothing here" to a user. */}
        {!loading && !errorInfo && conversations !== null && conversations.length === 0 && (
          <p className="text-xs text-text-muted px-2">No past queries yet.</p>
        )}

        {!loading && today.length > 0 && (
          <ConversationGroup label="Today" items={today} pathname={pathname} onNavigate={onNavigate} />
        )}
        {!loading && earlier.length > 0 && (
          <ConversationGroup label="Earlier" items={earlier} pathname={pathname} onNavigate={onNavigate} />
        )}
      </div>
    </section>
  );
}

function ConversationGroup({
  label,
  items,
  pathname,
  onNavigate,
}: {
  label: string;
  items: ConversationSummary[];
  pathname: string | null;
  onNavigate?: () => void;
}) {
  return (
    <div className="mb-4">
      <p className="text-xs font-semibold uppercase tracking-wide text-text-muted px-2 mb-1">
        {label}
      </p>
      <div className="flex flex-col gap-0.5">
        {items.map((c) => {
          const href = `/chat/${c.id}`;
          const active = pathname === href;
          return (
            <Link
              key={c.id}
              href={href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={`rounded-md px-2.5 py-2 text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 ${
                active ? "bg-normative text-on-normative" : "text-text-primary hover:bg-surface"
              }`}
            >
              <p className="truncate">{c.title || "Untitled query"}</p>
              {c.primary_standard && (
                <p className={`text-xs truncate ${active ? "text-on-normative/80" : "text-text-muted"}`}>
                  {c.primary_standard}
                </p>
              )}
            </Link>
          );
        })}
      </div>
    </div>
  );
}
