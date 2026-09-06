"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

// Shared open/close/outside-click/Escape mechanics for the sidebar
// footer's two popover buttons (AccountFooterPopover, SettingsFooterPopover
// -- Account & Settings Chrome Rework, Phase 3). No positioning library, no
// new dependency -- the panel is a plain absolutely-positioned block
// anchored ABOVE the trigger (bottom-full, not top-full): the footer sits
// at the bottom of the viewport, so opening downward would run off-screen.
//
// Escape closes and returns focus to the trigger button (a real, if
// partial, accessibility treatment) -- this is not a full focus trap
// (Tab can still leave the panel while it's open). Flagged as a known gap
// rather than silently skipped; a fuller a11y pass is a separate, later
// concern.
export default function FooterPopoverButton({
  icon,
  label,
  expanded,
  panelWidthClassName = "w-64",
  panelAriaLabel,
  renderPanel,
}: {
  icon: ReactNode;
  label: string;
  expanded: boolean;
  panelWidthClassName?: string;
  panelAriaLabel: string;
  renderPanel: () => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    function onPointerDown(e: PointerEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="dialog"
        aria-expanded={open}
        title={!expanded ? label : undefined}
        className="flex items-center gap-3 rounded-md px-2.5 py-2.5 text-sm w-full text-text-primary hover:bg-surface transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-normative focus-visible:outline-offset-1"
      >
        <span className="shrink-0 flex items-center justify-center w-6 h-6">{icon}</span>
        <span
          className={`whitespace-nowrap overflow-hidden text-left transition-opacity duration-150 motion-reduce:transition-none ${
            expanded ? "opacity-100" : "opacity-0"
          }`}
        >
          {label}
        </span>
      </button>

      {open && (
        <div
          role="dialog"
          aria-label={panelAriaLabel}
          className={`absolute left-2 bottom-full mb-2 ${panelWidthClassName} rounded-lg border border-rule bg-surface shadow-lg p-4 text-sm z-30`}
        >
          {renderPanel()}
        </div>
      )}
    </div>
  );
}
