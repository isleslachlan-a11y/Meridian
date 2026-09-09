"use client";

import ThemeToggle from "./ThemeToggle";
import FooterPopoverButton from "./FooterPopoverButton";

// Sidebar footer's Settings control -- sibling to AccountFooterPopover,
// same open/close/button-not-link mechanics (FooterPopoverButton).
//
// App shell consolidation: the real, working ThemeToggle is back here,
// REPLACING the disabled placeholder Phase 5 of the Account & Settings
// Chrome Rework deliberately put in its place. That was a considered
// choice at the time ("dark mode will be specified separately") -- it's
// being reversed now not casually, but because this prompt deletes
// ContextBar.tsx outright, which was the only place the real control still
// lived. Leaving the placeholder disabled would have deleted the app's
// only working theme switcher as a side effect of a layout-only prompt
// that explicitly promises no behavioural changes -- confirmed as the
// right call before building it, not assumed. Nothing about lib/theme.ts
// or the light/dark token implementation changed; this is purely
// relocating the existing, already-functional control to its one
// remaining home.
//
// Deliberately just one section: no Usage/Billing stubs are added (none
// were asked for), but the section is its own self-contained block so a
// future section can be added as a sibling without reworking this
// component. The mode selector (concise/standard/detailed) does not live
// here -- see the Mode Control fix's own Phase 6.
export default function SettingsFooterPopover({ expanded }: { expanded: boolean }) {
  return (
    <FooterPopoverButton
      expanded={expanded}
      label="Settings"
      panelAriaLabel="Settings"
      panelWidthClassName="w-56"
      icon={<SettingsIcon />}
      renderPanel={() => (
        <div>
          <p className="text-xs font-semibold uppercase tracking-widest text-text-muted mb-2">
            Appearance
          </p>
          <ThemeToggle />
        </div>
      )}
    />
  );
}

function SettingsIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.6 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.6a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
    </svg>
  );
}
