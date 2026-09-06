"use client";

import FooterPopoverButton from "./FooterPopoverButton";

// Sidebar footer's Settings control -- sibling to AccountFooterPopover,
// same open/close/button-not-link mechanics (FooterPopoverButton).
//
// Phase 5: content is exactly one section -- Appearance -- with a
// light/dark toggle that is DELIBERATELY disabled and wired to nothing.
//
// This REVERSES Phase 3's own choice here: Phase 3 duplicated the real,
// working three-state ThemeToggle (./ThemeToggle.tsx) into this popover.
// Per this phase's explicit instruction, that real control is removed from
// THIS surface. Nothing about the underlying theme system is touched or
// deleted -- frontend/lib/theme.ts and the fully-built light/dark
// implementation Phase 0 found already live remain fully intact, and
// ThemeToggle.tsx itself still renders, still fully functional, at
// ContextBar.tsx's top-right corner (untouched by Phase 4, unaffected by
// this phase). Worth being explicit about: as of this phase, the same
// "theme" concept behaves differently in two different places in the app
// at once -- a real working control in ContextBar, an inert placeholder
// here -- by direct instruction ("dark mode will be specified
// separately"), not because the two were built inconsistently.
//
// No theme context, no lib/theme.ts import, no dark token variants added
// here. DisabledThemeTogglePlaceholder below has no state and no handler,
// and does not read next/lib/theme's stored preference -- it is a light/
// dark SWITCH shape (not a reuse of ThemeToggle's 3-way system/light/dark
// radiogroup shell), deliberately styled dimmed + disabled + captioned so
// it reads as a visible placeholder, not as a working control that
// silently does nothing when clicked.
//
// Deliberately just one section: no Usage/Billing stubs are added (none
// were asked for), but the section is its own self-contained block so a
// future section can be added as a sibling without reworking this
// component. The mode selector (concise/standard/detailed) does not live
// here -- see Phase 6.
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
          <DisabledThemeTogglePlaceholder />
          <p className="text-xs text-text-muted mt-1.5">Coming soon.</p>
        </div>
      )}
    />
  );
}

// Visual placeholder only -- no state, no handler, no theme awareness of
// any kind. A light/dark toggle shape, disabled, with neither side implied
// as "on" (there is no real selection to reflect).
function DisabledThemeTogglePlaceholder() {
  return (
    <div className="flex items-center gap-2 opacity-50">
      <span className="text-xs text-text-muted">Light</span>
      <button
        type="button"
        disabled
        role="switch"
        aria-checked={false}
        aria-label="Dark mode (not yet available)"
        className="relative inline-flex h-5 w-9 items-center rounded-full bg-text-muted/30 cursor-not-allowed"
      >
        <span className="inline-block h-3.5 w-3.5 translate-x-1 rounded-full bg-surface shadow" />
      </button>
      <span className="text-xs text-text-muted">Dark</span>
    </div>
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
