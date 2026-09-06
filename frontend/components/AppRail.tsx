"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import MeridianMark from "./MeridianMark";
import AccountFooterPopover from "./AccountFooterPopover";
import SettingsFooterPopover from "./SettingsFooterPopover";

// Prompt 32 Phase 1 -- collapsible left mode rail. Three surfaces only, per
// the prompt's literal scope (Standards Specialist / Calculators / Knowledge
// Hub) -- Workspace is deliberately NOT included here even though it's
// documented elsewhere as Meridian's primary product surface; omitted on
// explicit instruction rather than by oversight. Settings is not a rail
// item either -- it folds into ContextBar.tsx's account section instead.
//
// Knowledge Hub RETARGETED (Knowledge Hub migration Phase 4) from an
// external link to the Streamlit process to the internal /knowledge Next.js
// route -- retarget only, per that phase's explicit instruction not to
// restructure this rail. Streamlit's Manage mode (authoring) is still
// reachable -- from within the /knowledge page itself now, via
// lib/api.ts's KNOWLEDGE_HUB_URL, not from here.

interface RailItem {
  key: string;
  label: string;
  // Shorter label for the mobile bottom bar (Phase 3) -- "Knowledge Hub"
  // wraps awkwardly in a narrow bottom-bar cell, unlike the full labels
  // which have the full expanded rail width (210px) to work with.
  shortLabel: string;
  href: string;
  external?: boolean;
}

const RAIL_ITEMS: RailItem[] = [
  { key: "standards", label: "Standards Specialist", shortLabel: "Standards", href: "/" },
  { key: "calculators", label: "Calculators", shortLabel: "Calculators", href: "/calculators" },
  { key: "knowledge-hub", label: "Knowledge Hub", shortLabel: "Knowledge", href: "/knowledge" },
];

// Provisional, self-contained sidebar entries -- MINIMAL additions that
// respect this rail (Prompt 32) rather than restructure it. Deliberately NOT
// merged into RAIL_ITEMS above (that 3-item set is Prompt 32's own literal
// scope, Workspace omitted on purpose -- adding more peers there would be
// exactly the "pre-empt/restructure the nav-rail layout" that prompt was
// told not to do) and deliberately NOT added to the mobile bottom bar below
// (same reason -- that 3-tab layout is also Prompt 32's design, unmodified
// here). Rendered in their own small block, below a divider, so adding,
// removing, or relocating any one of them (e.g. once Drawings/Precedents
// fold into the migrated Knowledge Hub) is a one-array, one-block change,
// not a rail-wide edit.
const PROVISIONAL_ITEMS: RailItem[] = [
  { key: "drawings", label: "Drawing Library", shortLabel: "Drawings", href: "/drawings" },
  { key: "precedents", label: "Precedents", shortLabel: "Precedents", href: "/precedents" },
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

const PIN_STORAGE_KEY = "meridian.rail.pinned";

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

const ICONS: Record<string, () => React.ReactElement> = {
  standards: StandardsIcon,
  calculators: CalculatorIcon,
  "knowledge-hub": KnowledgeHubIcon,
  precedents: PrecedentsIcon,
  drawings: DrawingsIcon,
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

export default function AppRail() {
  const pathname = usePathname();
  const [pinned, setPinned] = useState(false);
  const [hovering, setHovering] = useState(false);
  // Hover-to-peek is gated behind (pointer: fine) -- desktop pointers only.
  // Defaults to false (collapsed) until the media query resolves client-side,
  // so touch devices never get a stuck "hover" state with no corresponding
  // pointer-leave event.
  const [finePointer, setFinePointer] = useState(false);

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
    <aside
      aria-label="Main navigation"
      onMouseEnter={() => setHovering(true)}
      onMouseLeave={() => setHovering(false)}
      className={`hidden md:flex flex-col shrink-0 border-r border-rule bg-surface-recessed transition-[width] duration-200 ease-out motion-reduce:transition-none ${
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

      <nav className="flex flex-col gap-0.5 px-2 mt-1">
        {RAIL_ITEMS.map((item) => {
          const Icon = ICONS[item.key];
          const isActive = !item.external && pathname === item.href;
          const content = (
            <>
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
            </>
          );
          const className = `flex items-center gap-3 rounded-md px-2.5 py-2.5 text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 ${
            isActive ? "bg-normative text-on-normative" : "text-text-primary hover:bg-surface"
          }`;

          return item.external ? (
            <a
              key={item.key}
              href={item.href}
              target="_blank"
              rel="noopener noreferrer"
              className={className}
              title={!expanded ? item.label : undefined}
            >
              {content}
            </a>
          ) : (
            <Link
              key={item.key}
              href={item.href}
              aria-current={isActive ? "page" : undefined}
              className={className}
              title={!expanded ? item.label : undefined}
            >
              {content}
            </Link>
          );
        })}
      </nav>

      {/* Provisional -- see PROVISIONAL_ITEMS comment above. */}
      <div className="mx-3 my-1 border-t border-rule" aria-hidden="true" />
      <nav className="flex flex-col gap-0.5 px-2">
        {PROVISIONAL_ITEMS.map((item) => {
          const Icon = ICONS[item.key];
          const isActive = pathname === item.href;
          const className = `flex items-center gap-3 rounded-md px-2.5 py-2.5 text-sm transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 ${
            isActive ? "bg-normative text-on-normative" : "text-text-muted hover:bg-surface hover:text-text-primary"
          }`;
          return (
            <Link
              key={item.key}
              href={item.href}
              aria-current={isActive ? "page" : undefined}
              className={className}
              title={!expanded ? item.label : undefined}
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

      {/* Account & Settings Chrome Rework, Phase 3 -- footer region, two
          controls in this order: Account, then Settings. Both open a
          popover, neither navigates. Collapsed state (60px, icon-only,
          title tooltip) follows the exact same pattern as the Pin control
          directly below and every nav item above -- FooterPopoverButton
          takes the same `expanded` prop RAIL_ITEMS' own rendering already
          threads through this component. Desktop-only, like the rest of
          this <aside> (hidden md:flex) -- the mobile bottom tab bar has no
          footer region at all (see Phase 0 recon) and is unchanged here;
          mobile's account entry point remains ContextBar.tsx's top-right
          link, itself untouched and still visible at every breakpoint. */}
      <div className="mt-auto px-2 pb-1 flex flex-col gap-0.5">
        <AccountFooterPopover expanded={expanded} />
        <SettingsFooterPopover expanded={expanded} />
      </div>

      <div className="px-2 pb-3">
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

    {/* Phase 3 -- below tablet, the persistent rail collapses to a fixed
        bottom tab bar. No hover/pin here -- a bottom bar is always fully
        labelled and always visible, so there's nothing to expand. */}
    <nav
      aria-label="Main navigation"
      className="md:hidden fixed bottom-0 inset-x-0 z-20 flex border-t border-rule bg-surface-recessed"
    >
      {RAIL_ITEMS.map((item) => {
        const Icon = ICONS[item.key];
        const isActive = !item.external && pathname === item.href;
        const className = `flex-1 flex flex-col items-center justify-center gap-0.5 py-2 text-xs transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1 ${
          isActive ? "text-normative font-medium" : "text-text-muted"
        }`;
        const content = (
          <>
            <Icon />
            <span>{item.shortLabel}</span>
          </>
        );
        return item.external ? (
          <a key={item.key} href={item.href} target="_blank" rel="noopener noreferrer" className={className}>
            {content}
          </a>
        ) : (
          <Link
            key={item.key}
            href={item.href}
            aria-current={isActive ? "page" : undefined}
            className={className}
          >
            {content}
          </Link>
        );
      })}
    </nav>
    </>
  );
}
